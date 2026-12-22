using System.Text.Json.Nodes;

namespace DashAtlas.Tests;

public class SourceTests : EngineTest
{
    private static JsonObject Forecast => Args(("app", "reservoir"), ("sample", "forecast"));

    [Fact]
    public async Task ASubAppInCode()
    {
        var app = new ReservoirApp();
        using var api = Engine(o => { o.Samples = false; o.Sources.Add(app.Source); });
        var apps = await api.InvokeAsync("source_apps");
        Assert.Equal("forecast", (string?)apps![0]!["samples"]![0]!["id"]);
        var r = (await api.InvokeAsync("source_visuals", Forecast))!;
        Assert.Equal(["reservoir_wells", "reservoir_rates"], ((JsonArray)r["datasets"]!).Select(x => (string)x!));
        foreach (var v in (JsonArray)r["visuals"]!) // every binding exists
            foreach (var (_, cols) in (JsonObject)v!["bind"]!)
                foreach (var c in cols as JsonArray ?? [cols!.DeepClone()]) api.Catalog.Get((string)v["dataset"]!).Column((string)c!);

        // new values in the sub-app reach the dashboard, and the page hears of it
        double before = (double)api.Catalog.Get("reservoir_wells").Column("cum_oil").Max!;
        var page = new FakePage();
        using var bridge = new PageBridge(api, page);
        app.Seed++;
        await api.RefreshSourceAsync("reservoir");
        Assert.NotEqual(before, api.Catalog.Get("reservoir_wells").Column("cum_oil").Max);
        Assert.Contains(page.Posted, p => (string?)p["event"] == "datasets" && ((JsonArray)p["ids"]!).Count == 2);
    }

    [Fact]
    public async Task OpenedOnceForManyCallers()
    {
        int opened = 0;
        var src = new InProcessSource("slow", "Slow", async (_, _, ct) =>
        {
            Interlocked.Increment(ref opened);
            await Task.Delay(80, ct);
            return new SourceListing([new Dataset("slow_t", "T", [Column.Num("a", [1.0])])], []);
        });
        using var api = Engine(o => { o.Samples = false; o.Sources.Add(src); });
        await Task.WhenAll(Enumerable.Range(0, 8).Select(_ => api.InvokeAsync("source_open", Args(("app", "slow"), ("sample", "default")))));
        Assert.Equal(1, opened);
        Assert.Equal("slow", api.Catalog.Get("slow_t").Source);
        await api.InvokeAsync("dataset_remove", Args(("id", "slow_t"))); // taken away: the next use opens it again
        await api.InvokeAsync("source_open", Args(("app", "slow"), ("sample", "default")));
        Assert.Equal(2, opened);
    }

    [Fact]
    public async Task TroubleInASubAppStaysInItsTiles()
    {
        int tries = 0;
        using var api = Engine(o =>
        {
            o.Samples = false;
            o.SourceTimeout = TimeSpan.FromMilliseconds(150);
            o.Sources.Add(new InProcessSource("hangs", "Hangs", async (_, _, _) => { await Task.Delay(5000); return new SourceListing([], []); }));
            o.Sources.Add(new InProcessSource("fails", "Fails", (_, _, _) => tries++ == 0 ? throw new InvalidOperationException("licence expired") : Task.FromResult(new SourceListing([], []))));
            o.Sources.Add(new InProcessSource("clash", "Clash", (_, _, _) => Task.FromResult(new SourceListing([new Dataset("mine", "x", [Column.Num("a", [1.0])])], []))));
            o.Datasets.Add(new Dataset("mine", "Mine", [Column.Num("a", [1.0])]));
        });
        var doc = Doc("Trouble");
        doc["sources"] = new JsonArray([.. new[] { "hangs", "fails", "clash", "gone" }.Select(a => new JsonObject { ["app"] = a, ["sample"] = "default" })]);
        await api.InvokeAsync("dashboard_save", Args(("doc", doc)));
        var missing = (JsonArray)(await api.InvokeAsync("dashboard_load", Args(("id", "trouble"))))!["missingSources"]!;
        string[] why = missing.Select(m => (string)m!["error"]!).ToArray();
        Assert.Contains("did not answer within", why[0]);
        Assert.Equal("Fails: licence expired", why[1]);
        Assert.Contains("already in use", why[2]);
        Assert.Contains("not connected here", why[3]);
        await api.InvokeAsync("source_open", Args(("app", "fails"), ("sample", "default"))); // a failure is not remembered
    }

    [Fact]
    public async Task ASubAppBehindCalls()
    {
        var asked = new List<string>();
        SubAppCall call = (method, args, _) =>
        {
            asked.Add($"{method} {args}");
            var p = JsonNode.Parse(args)!;
            Assert.Equal("A", (string?)p["project"]); // Extra goes along with every call
            object? result = method switch
            {
                "dash_info" => new { samples = new[] { new { id = "s1", name = "Case 1" } } },
                "dash_manifest" => new
                {
                    datasets = new[] { new { id = "x_t", name = "T", rows = 2, columns = new object[] { new { name = "v", kind = "num" }, new { name = "w", kind = "cat", labels = new[] { "P", "Q" } } } } },
                    visuals = new[] { new { id = "a", name = "A", plot = "histogram", dataset = "x_t", bind = new { value = "v" } } },
                },
                "dash_columns" => new { rows = 2, columns = new Dictionary<string, object> { ["v"] = new object?[] { 1.5, null }, ["w"] = new Dictionary<string, object> { ["$nd"] = new { dtype = "u1", shape = new[] { 2 }, b64 = "AQA=" } } } },
                _ => null,
            };
            return Task.FromResult(System.Text.Json.JsonSerializer.Serialize(new { ok = true, ms = 1, result }));
        };
        using var api = Engine(o => { o.Samples = false; o.Sources.Add(new CallSource("x", "X", call) { Extra = new JsonObject { ["project"] = "A" } }); });
        await api.InvokeAsync("source_apps");
        await api.InvokeAsync("source_open", Args(("app", "x"), ("sample", "s1")));
        Assert.DoesNotContain(asked, a => a.StartsWith("dash_columns")); // values only when a tile needs them
        var v = await api.Catalog.Get("x_t").LoadAsync(["w", "v"]);
        Assert.Equal([1, 0], v[0].ToCodes());
        Assert.True(double.IsNaN(v[1].ToDoubles()[1]));
        Assert.Contains("\"sample\":\"s1\"", asked[^1]);
    }

    [Fact]
    public async Task ASubAppInFolders()
    {
        await new Dataset("f_wells", "Wells", [Column.Num("a", [1.0, 2.0])]).WriteFolderAsync(Path.Combine(Dir, "src", "case1", "wells"));
        Write("src/case1/visuals.json", """[{"id": "h", "name": "H", "plot": "histogram", "dataset": "f_wells", "bind": {"value": "a"}}]""");
        using var api = Engine(o => { o.Samples = false; o.Sources.Add(new FolderSource("files", "Files", Path.Combine(Dir, "src"))); });
        Assert.Equal("case1", (string?)(await api.InvokeAsync("source_apps"))![0]!["samples"]![0]!["id"]);
        var r = (await api.InvokeAsync("source_visuals", Args(("app", "files"), ("sample", "case1"))))!;
        Assert.Equal("h", (string?)r["visuals"]![0]!["id"]);
        Assert.Contains("not a sample", await Refused(api, "source_open", Args(("app", "files"), ("sample", "../src"))));
    }

    [Fact]
    public async Task AProcessThatCannotStartOrStops()
    {
        using var none = new ProcessChannel("no-such-program", []);
        Assert.Contains("could not start", (await Assert.ThrowsAsync<DashException>(() => none.CallAsync("x", "{}"))).Message);
        if (OperatingSystem.IsWindows()) return;
        using var dies = new ProcessChannel("/bin/sh", ["-c", "read line; echo 'ModuleNotFoundError: dashatlas' >&2; exit 1"]);
        Assert.Contains("ModuleNotFoundError: dashatlas", (await Assert.ThrowsAsync<DashException>(() => dies.CallAsync("x", "{}"))).Message);
        using var echo = new ProcessChannel("/bin/sh", ["-c", "read a; read b; echo '{\"id\":2,\"ok\":true}'; echo noise; echo '{\"id\":1,\"ok\":true}'"]);
        string[] r = await Task.WhenAll(echo.CallAsync("a", "{}"), echo.CallAsync("b", "{}")); // answers may come in any order
        Assert.StartsWith("{\"id\":1", r[0]);
        Assert.StartsWith("{\"id\":2", r[1]);
    }
}
