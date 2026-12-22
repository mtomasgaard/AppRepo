using System.Diagnostics;
using System.Text.Json.Nodes;
using DashAtlas.Copilot;

namespace DashAtlas.Tests;

/// <summary>A test that runs where the Copilot runtime is found: DASHATLAS_COPILOT_CLI, beside the tests, on PATH, or in the Python SDK's folder.</summary>
public sealed class RuntimeFactAttribute : FactAttribute
{
    internal static readonly string? Runtime = Find();

    public RuntimeFactAttribute()
    {
        if (Runtime is null) Skip = "the Copilot runtime is not on this machine (set DASHATLAS_COPILOT_CLI)";
    }

    private static string? Find()
    {
        if (CopilotSettings.FromEnvironment().FindRuntime(out _) is { } set) return set;
        string cache = OperatingSystem.IsWindows() ? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".cache");
        string dir = Path.Combine(cache, "copilot-sdk", "cli");
        return Directory.Exists(dir) ? Directory.EnumerateFiles(dir, OperatingSystem.IsWindows() ? "copilot-runtime.exe" : "copilot-runtime", SearchOption.AllDirectories).FirstOrDefault() : null;
    }
}

/// <summary>The real Copilot SDK and its real runtime, with a scripted stand-in for the language model.</summary>
public class CopilotTests : EngineTest
{
    private const string Key = "DASHATLAS_TEST_MODEL_KEY";
    private readonly ModelStandIn _model = new();

    public CopilotTests()
    {
        Environment.SetEnvironmentVariable("NO_PROXY", "localhost,127.0.0.1");
        Environment.SetEnvironmentVariable("no_proxy", "localhost,127.0.0.1");
        Environment.SetEnvironmentVariable(Key, "not-a-secret");
    }

    public override void Dispose()
    {
        _model.Dispose();
        base.Dispose();
    }

    private DashApi Api(CopilotSettings? set = null) => Engine(o =>
    {
        o.Sources.Add(new ReservoirApp().Source);
        o.Assistant = new CopilotAssistant(o, (set ?? new CopilotSettings()) with { Runtime = RuntimeFactAttribute.Runtime, Model = "stand-in", ByokUrl = _model.Url + "v1", ByokKeyVariable = set?.ByokKeyVariable ?? Key });
    });

    private static async Task<JsonNode> Ask(DashApi api, string prompt, JsonNode? doc = null) =>
        (await api.InvokeAsync("ai_ask", new JsonObject { ["prompt"] = prompt, ["doc"] = doc?.DeepClone() ?? new JsonObject(), ["page"] = 0 }))!;

    [RuntimeFact]
    public async Task ARequestThroughTheRealRuntime()
    {
        int runtime;
        using (var api = Api())
        {
            Assert.Contains("Company model endpoint", (await api.InvokeAsync("ai_status"))!["label"]!.ToString());
            var r = await Ask(api, "Review the field");
            Assert.Equal("Done after 6 calls; 1 refused.", r["reply"]!.ToString());
            Assert.Equal(2, r["doc"]!["pages"]![0]!["widgets"]!.AsArray().Count);
            Assert.Equal("jewel", r["doc"]!["palette"]!.ToString());
            var (body, key) = _model.Requests.First();
            Assert.Equal("Bearer not-a-secret", key);
            Assert.Equal(["system", "user"], body["messages"]!.AsArray().Select(m => m!["role"]!.ToString()));
            var offered = body["tools"]!.AsArray().Select(t => t!["function"]!["name"]!.ToString()).Order();
            Assert.Equal((await api.CanvasForAsync(null)).Tools.Select(t => t.Name).Append("skill").Order(), offered); // no shell, no files

            int n = _model.Requests.Count;
            await Ask(api, "Again", r["doc"]);
            Assert.Contains("Review the field", _model.Requests.ElementAt(n).Body["messages"]!.ToJsonString()); // the conversation goes on
            await api.InvokeAsync("ai_reset");
            n = _model.Requests.Count;
            await Ask(api, "Once more", r["doc"]);
            Assert.DoesNotContain("Review the field", _model.Requests.ElementAt(n).Body["messages"]!.ToJsonString());
            runtime = Process.GetProcessesByName("copilot-runtime").Length;
            Assert.True(runtime > 0);
        }
        for (int i = 0; i < 50 && Process.GetProcessesByName("copilot-runtime").Length >= runtime; i++) await Task.Delay(100);
        Assert.True(Process.GetProcessesByName("copilot-runtime").Length < runtime); // its process ends with the engine
    }

    [RuntimeFact]
    public async Task AModelThatFailsIsSaidAndTheNextRequestWorks()
    {
        using var api = Api();
        var e = await Assert.ThrowsAsync<DashException>(() => Ask(api, "#fail"));
        Assert.Contains("error", e.Message);
        Assert.DoesNotContain("not-a-secret", e.ToString());
        Assert.StartsWith("Done", (await Ask(api, "Review the field"))["reply"]!.ToString());
    }

    [RuntimeFact]
    public async Task AModelThatIsTooSlowIsStopped()
    {
        using var api = Api(new CopilotSettings { Timeout = TimeSpan.FromSeconds(4) });
        await Ask(api, "Review the field");
        var e = await Assert.ThrowsAsync<DashException>(() => Ask(api, "#slow"));
        Assert.Contains("within 4 seconds", e.Message);
        Assert.StartsWith("Done", (await Ask(api, "Review the field"))["reply"]!.ToString());
    }

    [RuntimeFact]
    public async Task ARuntimeThatDiesIsStartedAgain()
    {
        using var api = Api();
        await Ask(api, "Review the field");
        foreach (var p in Process.GetProcessesByName("copilot-runtime").Where(p => Parent(p.Id) == Environment.ProcessId)) p.Kill();
        await Task.Delay(300);
        try { await Ask(api, "Review the field"); }
        catch (DashException) { /* the first request may be the one that finds out */ }
        Assert.StartsWith("Done", (await Ask(api, "Review the field"))["reply"]!.ToString());
    }

    private static int Parent(int pid)
    {
        try { return OperatingSystem.IsLinux() ? int.Parse(File.ReadAllText($"/proc/{pid}/stat").Split(") ")[^1].Split(' ')[1]) : Environment.ProcessId; }
        catch (IOException) { return 0; }
    }

    [RuntimeFact]
    public async Task AMissingKeyIsNamed()
    {
        using var api = Api(new CopilotSettings { ByokKeyVariable = "DASHATLAS_NO_SUCH_KEY" });
        Assert.Contains("DASHATLAS_NO_SUCH_KEY", (await Assert.ThrowsAsync<DashException>(() => Ask(api, "Review"))).Message);
    }

    [Fact]
    public async Task AMissingRuntimeIsNamed()
    {
        using var api = Engine(o => o.Assistant = new CopilotAssistant(o, new CopilotSettings { Runtime = Path.Combine(Dir, "none.exe") }));
        Assert.Contains("DASHATLAS_COPILOT_CLI", (await Assert.ThrowsAsync<DashException>(() => Ask(api, "Review"))).Message);
    }
}
