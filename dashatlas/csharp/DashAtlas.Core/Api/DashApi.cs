using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>Answers one method: gets the parameters, returns what writes the result.</summary>
public delegate Task<Action<PayloadWriter>> DashEndpoint(JsonObject args, CancellationToken ct);

/// <summary>What the page asks for when it wants a file or a folder.</summary>
/// <param name="Folder">A folder, not files.</param>
/// <param name="FileTypes">"Tables (*.csv;*.xlsx)", as the page writes them.</param>
public sealed record PickRequest(bool Folder, IReadOnlyList<string> FileTypes)
{
    /// <summary>The file types as a Windows dialog wants them: "Tables (*.csv;*.xlsx)|*.csv;*.xlsx|All files (*.*)|*.*".</summary>
    public string Filter => string.Join('|', FileTypes.Select(t =>
        t.LastIndexOf('(') is var a and >= 0 && t.LastIndexOf(')') is var b && b > a ? $"{t.Replace("|", " ")}|{t[(a + 1)..b]}" : null).Where(t => t is not null));
}

/// <summary>
/// The engine behind the dashboard page: the same methods, envelopes and files as the Python one
/// (dashatlas/api), so the same page runs on both.
/// </summary>
/// <remarks>
/// One entry point, <see cref="CallAsync"/>, for every channel. Any thread may call it and calls may overlap: datasets
/// do not change once made, and the catalogue swaps them whole.
/// </remarks>
public sealed partial class DashApi : IDisposable
{
    public const string Version = "0.1.0";

    private sealed record Endpoint(string[] Params, DashEndpoint Run, bool Mutates);

    private readonly Dictionary<string, Endpoint> _endpoints = [];

    public DashApi(DashOptions? options = null)
    {
        Options = options ?? new DashOptions();
        string samples = Path.Combine(Options.Assets, "samples");
        if (Options.Samples) Catalog.LoadFolder(Path.Combine(samples, "datasets"));
        foreach (var ds in Options.Datasets) Catalog.Put(ds);
        Dashboards = new Dashboards(Options.Samples ? Path.Combine(samples, "dashboards") : Options.ExamplesFolder, Path.Combine(Options.Home, "dashboards"));
        AddDataEndpoints();
        AddSourceEndpoints();
        _agentTools = new(() => new AgentTools(Options.Assets));
        AddAgentEndpoints();
    }

    public DashOptions Options { get; }
    public Catalog Catalog { get; } = new();
    public Dashboards Dashboards { get; }

    /// <summary>Shows a file or folder dialog and returns the chosen paths. Without it the page lets the user type a path.</summary>
    public Func<PickRequest, CancellationToken, Task<IReadOnlyList<string>>>? PickPaths { get; set; }

    /// <summary>A dashboard was written (its id). Raised on a worker thread.</summary>
    public event Action<string>? DashboardSaved;

    /// <summary>Datasets came, went or have new values (their ids). Raised on a worker thread.</summary>
    public event Action<IReadOnlyList<string>>? DatasetsChanged;

    /// <summary>The host changed datasets on its own account, so an open page has to read them again.</summary>
    internal event Action<IReadOnlyList<string>>? PageIsStale;

    /// <summary>Add or replace a dataset of the host's own while the dashboard is open. The page redraws what uses it.</summary>
    public void PutDataset(Dataset ds)
    {
        Catalog.Put(ds);
        DatasetsChanged?.Invoke([ds.Id]);
        PageIsStale?.Invoke([ds.Id]);
    }

    /// <summary>Add a method of the host's own. The page calls it like the built-in ones.</summary>
    /// <param name="method">Name the page uses.</param>
    /// <param name="args">Parameter names it accepts; others are refused.</param>
    /// <param name="run">The method.</param>
    /// <param name="mutates">It changes datasets or dashboards: a script that sends calls in a row waits for it.</param>
    public void Register(string method, string[] args, DashEndpoint run, bool mutates = false) => _endpoints[method] = new(args, run, mutates);

    public IReadOnlyCollection<string> Methods => _endpoints.Keys;

    public bool IsMutating(string method) => _endpoints.TryGetValue(method, out var e) && e.Mutates;

    /// <summary>Run a method. Never throws: a failure is an envelope too.</summary>
    /// <param name="method">The method's name.</param>
    /// <param name="paramsJson">A JSON object with the parameters, or nothing.</param>
    /// <param name="aside">Leave large arrays out of the JSON (<see cref="Reply.Blobs"/>), for a channel that carries bytes.</param>
    /// <param name="ct">Cancels the call.</param>
    public async Task<Reply> CallAsync(string method, string? paramsJson, bool aside = false, CancellationToken ct = default)
    {
        long t0 = Stopwatch.GetTimestamp();
        try
        {
            if (!_endpoints.TryGetValue(method, out var e)) throw new DashException($"Unknown API method '{method}'.");
            JsonObject args;
            try { args = string.IsNullOrEmpty(paramsJson) ? [] : JsonNode.Parse(paramsJson) as JsonObject ?? throw new DashException("params must be a JSON object"); }
            catch (JsonException x) { throw new DashException($"{method}: params are not valid JSON ({x.Message})", x); }
            var unknown = args.Select(a => a.Key).Where(k => !e.Params.Contains(k)).ToArray();
            if (unknown.Length > 0) throw new DashException($"{method}: unexpected parameter(s) {string.Join(", ", unknown)}; accepts {string.Join(", ", e.Params)}.");
            var body = await e.Run(args, ct).ConfigureAwait(false);
            return Reply.Success(w => body(w), Stopwatch.GetElapsedTime(t0).TotalMilliseconds, aside);
        }
        catch (DashException x) { return Reply.Failure("user", x.Message); }
        catch (OperationCanceledException) { return Reply.Failure("user", $"{method} was stopped"); }
        catch (Exception x) { return Reply.Failure("internal", $"{x.GetType().Name}: {x.Message}", x.ToString()); }
    }

    /// <summary>The same, for use from code: the result, or a <see cref="DashException"/>.</summary>
    public async Task<JsonNode?> InvokeAsync(string method, JsonObject? args = null, CancellationToken ct = default)
    {
        var r = await CallAsync(method, args?.ToJsonString(), false, ct).ConfigureAwait(false);
        var env = JsonNode.Parse(r.Json.Span)!.AsObject();
        if (!r.Ok) throw new DashException(env["error"]!["message"]!.ToString());
        var result = env["result"];
        env.Remove("result");
        return result;
    }

    // ---------------------------------------------------------------- helpers
    internal static string Need(JsonObject a, string key) => Text(a, key) ?? throw new DashException($"'{key}' is missing");

    internal static string? Text(JsonObject a, string key) => Dataset.Str(a, key) is { Length: > 0 } s ? s : null;

    internal static Task<Action<PayloadWriter>> Json(JsonNode? n) => Task.FromResult<Action<PayloadWriter>>(w => w.Node(n));

    private static JsonArray Strings(IEnumerable<string> s) => new(s.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());

    /// <summary>Run a call into a sub-app with the time limit, off the caller's thread, and say whose fault a failure is.</summary>
    private async Task<T> Limited<T>(string app, Func<CancellationToken, Task<T>> run, CancellationToken ct)
    {
        using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        cts.CancelAfter(Options.SourceTimeout);
        try
        {
            return await Task.Run(() => run(cts.Token), cts.Token).WaitAsync(cts.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            throw new DashException($"{app} did not answer within {Options.SourceTimeout.TotalSeconds:0} s");
        }
        catch (Exception e) when (e is not (DashException or OperationCanceledException))
        {
            throw new DashException($"{app}: {e.Message}", e);
        }
    }

    public void Dispose()
    {
        foreach (var s in Options.Sources) (s as IDisposable)?.Dispose();
        Options.Assistant?.Dispose();
    }
}
