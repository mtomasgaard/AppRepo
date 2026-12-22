using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Copilot;
using Microsoft.Copilot.Rpc;
using Microsoft.Extensions.AI;
using CapiSessionOptions = Microsoft.Copilot.CapiSessionOptions;
using NamedProviderConfig = Microsoft.Copilot.NamedProviderConfig;

namespace DashAtlas.Copilot;

/// <summary>
/// The GitHub Copilot SDK behind the Assistant panel; the same set-up as dashatlas/ai/providers/copilot.py.
/// <list type="bullet">
/// <item>Client mode Empty: nothing of the coding agent is on. No telemetry, no download, its own folder.</item>
/// <item>The runtime is a child process over stdin and stdout. No port.</item>
/// <item>The model gets our instructions, the canvas operations and the runtime's "skill" tool: no shell, no files.</item>
/// <item>Operations run without a permission prompt: each is checked, and the whole turn is one undo step in the editor.</item>
/// </list>
/// </summary>
public sealed class CopilotAssistant(CopilotSettings settings, string home) : IAssistant
{
    private readonly SemaphoreSlim _gate = new(1, 1);
    private CopilotClient? _client;
    private CopilotSession? _session;
    private string _offered = "";
    private volatile AssistantTurn? _turn;

    /// <param name="options">The engine's options: its home folder holds the runtime's own folder.</param>
    /// <param name="settings">Null reads the environment.</param>
    public CopilotAssistant(DashOptions options, CopilotSettings? settings = null)
        : this(settings ?? CopilotSettings.FromEnvironment(), (settings?.Home) ?? Path.Combine(options.Home, "ai", "copilot-home")) { }

    public string Name => "copilot";
    public string? Model => settings.Model;
    public string Label
    {
        get
        {
            string model = settings.Model ?? "default model";
            return settings.ByokUrl is null ? $"GitHub Copilot ({model})" : $"Company model endpoint ({settings.ByokType}, {model})";
        }
    }

    public async Task<string> TurnAsync(AssistantTurn turn, CancellationToken ct)
    {
        await _gate.WaitAsync(ct).ConfigureAwait(false);
        try
        {
            using var limit = CancellationTokenSource.CreateLinkedTokenSource(ct);
            limit.CancelAfter(settings.Timeout);
            _turn = turn;
            try
            {
                var session = await SessionAsync(turn, limit.Token).ConfigureAwait(false);
                return await AskAsync(session, turn.Prompt, limit.Token).ConfigureAwait(false);
            }
            catch (OperationCanceledException) when (!ct.IsCancellationRequested)
            {
                throw new DashException($"the model did not finish within {settings.Timeout.TotalSeconds:0} seconds");
            }
            catch (Exception e) when (e is IOException or RemoteRpcException or ObjectDisposedException)
            {
                await CloseAsync().ConfigureAwait(false); // the runtime is gone or confused: the next request starts a new one
                throw new DashException($"the Copilot runtime stopped answering: {e.Message}", e);
            }
            finally { _turn = null; }
        }
        finally { _gate.Release(); }
    }

    private async Task<string> AskAsync(CopilotSession session, string prompt, CancellationToken ct)
    {
        var idle = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var failed = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        string reply = "";
        using var events = session.On<SessionEvent>(e =>
        {
            if (e.AgentId is { Length: > 0 }) return; // a helper of the model, not its answer
            switch (e)
            {
                case AssistantMessageEvent { Data.Content: { Length: > 0 } text }: reply = text; break;
                case SessionErrorEvent bad: failed.TrySetResult($"{bad.Data.ErrorType}: {bad.Data.Message}"); break;
                case SessionIdleEvent: idle.TrySetResult(); break;
            }
        });
        try
        {
            await session.SendAsync(new MessageOptions { Prompt = prompt }, ct).ConfigureAwait(false);
            await Task.WhenAny(idle.Task, failed.Task).WaitAsync(ct).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            // stop the model too: it must not go on calling tools for a turn that is over
            using var brief = new CancellationTokenSource(TimeSpan.FromSeconds(5));
            try { await session.AbortAsync(brief.Token).ConfigureAwait(false); } catch (Exception) { /* it has stopped already */ }
            await QuietAsync(idle.Task).ConfigureAwait(false);
            throw;
        }
        if (!failed.Task.IsCompleted) return reply;
        await QuietAsync(idle.Task).ConfigureAwait(false);
        return reply.Length > 0 ? reply : throw new DashException($"the model answered with an error: {await failed.Task.ConfigureAwait(false)}");
    }

    /// <summary>
    /// Wait until the session says it is idle after a turn that was stopped or failed. That word would otherwise reach the next
    /// request and end it before it has begun. A session that does not say so is given up, and the next request starts a new one.
    /// </summary>
    private async Task QuietAsync(Task idle)
    {
        try { await idle.WaitAsync(TimeSpan.FromSeconds(5)).ConfigureAwait(false); }
        catch (TimeoutException) { await EndSessionAsync().ConfigureAwait(false); }
    }

    private async Task<CopilotSession> SessionAsync(AssistantTurn turn, CancellationToken ct)
    {
        string offered = string.Join('|', turn.Tools.Select(t => t.Name)) + turn.System;
        if (_session is { } open && _offered == offered) return open;
        await EndSessionAsync().ConfigureAwait(false);
        _client ??= await StartAsync(ct).ConfigureAwait(false);
        var options = new CreateSessionOptions
        {
            ClientName = "DashAtlas",
            WorkingDirectory = home,
            SystemMessage = new SystemMessageConfig { Mode = SystemMessageMode.Replace, Content = turn.System },
            Tools = new SessionToolOptions
            {
                Definitions = [.. turn.Tools.Select(t => new CanvasTool(this, t))],
                AvailableTools = ["custom:*", "builtin:skill"],
            },
            Skills = new SessionSkillOptions { Enabled = true, Directories = [Path.Combine(Path.GetDirectoryName(typeof(CopilotAssistant).Assembly.Location) is { Length: > 0 } d ? d : AppContext.BaseDirectory, "DashAtlas", "skills")] },
            Permissions = new SessionPermissionOptions
            {
                OnRequest = (request, _) => Task.FromResult<PermissionDecision>(request is PermissionRequestCustomTool
                    ? PermissionDecision.ApproveOnce()
                    : PermissionDecision.Reject("Only the dashboard tools are available in DashAtlas.")),
            },
            Events = new SessionEventOptions { Streaming = false },
            GitHub = new SessionGitHubOptions { TelemetryEnabled = false },
        };
        if (settings.Model is { } model) options.Model = model;
        if (settings.ByokUrl is { } url)
        {
            var provider = new NamedProviderConfig { Name = "byok", Type = settings.ByokType == "ollama" ? "openai" : settings.ByokType, BaseUrl = url };
            if (settings.ByokKeyVariable is { } name)
                provider.ApiKey = Environment.GetEnvironmentVariable(name) is { Length: > 0 } key ? key : throw new DashException($"the environment variable {name}, which should hold the model key, is not set");
            if (settings.ByokType == "azure" && settings.AzureVersion is { } version) provider.Azure = new AzureOptions { ApiVersion = version };
            options.GitHub.Capi = new CapiSessionOptions { Enabled = false };
            options.Inference = new SessionInferenceOptions { DefaultProvider = "byok", Providers = [provider] };
        }
        _session = await _client.CreateSessionAsync(options, ct).ConfigureAwait(false);
        _offered = offered;
        return _session;
    }

    private async Task<CopilotClient> StartAsync(CancellationToken ct)
    {
        string runtime = settings.FindRuntime(out string looked)
            ?? throw new DashException($"the Copilot runtime is not on this machine (looked at {looked}); set DASHATLAS_COPILOT_CLI to its path");
        Directory.CreateDirectory(home);
        var env = new Dictionary<string, string>();
        foreach (System.Collections.DictionaryEntry e in Environment.GetEnvironmentVariables()) env[(string)e.Key] = (string?)e.Value ?? "";
        string? token = null;
        foreach (string name in new[] { "COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN" })
            if (env.Remove(name, out string? value) && value.Length > 0) token ??= value;
        env["COPILOT_TELEMETRY_DISABLED"] = "true";
        env["COPILOT_SKIP_CLI_DOWNLOAD"] = "1";
        var client = new CopilotClient(new CopilotClientOptions
        {
            Mode = CopilotClientMode.Empty,
            Runtime = RuntimeConnection.ForSpawnedStdio(path: runtime, environment: env, workingDirectory: home, baseDirectory: home),
            GitHub = settings.ByokUrl is not null ? new ClientGitHubOptions { UseLoggedInUser = false } : token is null ? new ClientGitHubOptions() : new ClientGitHubOptions { Token = token },
        });
        try
        {
            await client.StartAsync(ct).ConfigureAwait(false);
            return client;
        }
        catch (Exception e) when (e is not OperationCanceledException)
        {
            await client.DisposeAsync().ConfigureAwait(false);
            throw new DashException($"the Copilot runtime did not start: {e.Message}", e);
        }
    }

    /// <summary>One canvas operation as the SDK wants its tools.</summary>
    private sealed class CanvasTool(CopilotAssistant owner, AgentTool tool) : AIFunction
    {
        private readonly JsonElement _schema = JsonSerializer.SerializeToElement(tool.Parameters);

        public override string Name => tool.Name;
        public override string Description => tool.Description;
        public override JsonElement JsonSchema => _schema;
        public override IReadOnlyDictionary<string, object?> AdditionalProperties { get; } = new Dictionary<string, object?> { ["skip_permission"] = true };

        protected override async ValueTask<object?> InvokeCoreAsync(AIFunctionArguments arguments, CancellationToken ct)
        {
            if (owner._turn is not { } turn) return Result(false, """{"error": "no dashboard is open"}""");
            var args = new JsonObject();
            foreach (var (key, value) in arguments) args[key] = value is JsonNode n ? n.DeepClone() : JsonSerializer.SerializeToNode(value);
            var r = await turn.Execute(tool.Name, args, ct).ConfigureAwait(false);
            return Result(r.Ok, r.Json);
        }

        private ToolResultAIContent Result(bool ok, string text) =>
            new(new ToolResultObject { TextResultForLlm = text, ResultType = ok ? "success" : "failure", SessionLog = $"{tool.Name}: {(ok ? "ok" : "refused")}" });
    }

    public async Task ResetAsync(CancellationToken ct)
    {
        await _gate.WaitAsync(ct).ConfigureAwait(false);
        try { await EndSessionAsync().ConfigureAwait(false); }
        finally { _gate.Release(); }
    }

    private async Task EndSessionAsync()
    {
        var s = _session;
        _session = null;
        if (s is null) return;
        try { await s.DisposeAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(20)).ConfigureAwait(false); }
        catch (Exception) { /* a new session starts either way */ }
    }

    private async Task CloseAsync()
    {
        await EndSessionAsync().ConfigureAwait(false);
        var c = _client;
        _client = null;
        if (c is null) return;
        try { await c.DisposeAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(20)).ConfigureAwait(false); }
        catch (Exception) { /* the process is gone */ }
    }

    /// <summary>Ends the runtime process. On a pool thread, so that a window thread that waits here cannot lock itself out.</summary>
    public void Dispose() => Task.Run(CloseAsync).Wait(TimeSpan.FromSeconds(30));
}
