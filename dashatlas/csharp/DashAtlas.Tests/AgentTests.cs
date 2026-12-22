using System.Text.Json.Nodes;
using Xunit;

namespace DashAtlas.Tests;

/// <summary>The canvas operations from C#. What they answer is compared with the Python engine in tests/test_csharp_parity.py.</summary>
public class AgentTests : EngineTest
{
    private DashApi Api(IAssistant? assistant = null) => Engine(o =>
    {
        o.Sources.Add(new ReservoirApp().Source);
        o.Assistant = assistant;
    });

    private static JsonObject Obj(string json) => JsonNode.Parse(json)!.AsObject();

    [Fact]
    public async Task EveryToolHasACase()
    {
        using var api = Api();
        var canvas = await api.CanvasForAsync(null);
        foreach (var t in canvas.Tools)
        {
            var r = await canvas.CallAsync(t.Name, new JsonObject());
            Assert.DoesNotContain("not in this version", r.Json);
        }
    }

    [Fact]
    public async Task AVisualOfAnAppIsFoundAddedAndRecorded()
    {
        using var api = Api();
        var canvas = await api.CanvasForAsync(null);
        var found = (await canvas.RunAsync("find", Obj("""{"need": "oil rate per well", "app": "reservoir"}""")))!.AsObject();
        var first = found["1_reuse"]![0]!;
        Assert.Equal("Oil rate per well", first["name"]!.ToString());
        Assert.Null(api.Catalog.Find("reservoir_rates")); // looking does not open the project
        await canvas.RunAsync(first["call"]!["op"]!.ToString(), first["call"]!["args"]);
        Assert.Equal("reservoir", canvas.Doc["sources"]![0]!["app"]!.ToString());
        var peek = (await canvas.RunAsync("peek", Obj("""{"dataset": "reservoir_rates", "value": "oil_rate", "x": "date"}""")))!;
        Assert.Equal(6, (int)peek["rows"]!); // six wells at the last date
        Assert.True((bool)(await canvas.RunAsync("validate", null))!["ok"]!);
    }

    [Fact]
    public async Task ARefusalSaysWhatIsValidAndChangesNothing()
    {
        using var api = Api();
        var canvas = await api.CanvasForAsync(null);
        var tile = (await canvas.RunAsync("add_widget", Obj("""{"kind": "kpi", "dataset": "wells", "bind": {"value": "cum_oil"}}""")))!;
        string before = canvas.Doc.ToJsonString();
        var r = await canvas.CallAsync("update_widget", new JsonObject { ["id"] = tile["id"]!.DeepClone(), ["title"] = "X", ["bind"] = Obj("""{"value": "well"}""") });
        Assert.False(r.Ok);
        Assert.Contains("count or distinct", r.Json);
        Assert.Equal(before, canvas.Doc.ToJsonString());
    }

    [Fact]
    public async Task TheAssistantChangesTheDashboard()
    {
        using var api = Api(new ScriptedAssistant());
        Assert.True((bool)(await api.InvokeAsync("ai_status"))!["enabled"]!);
        var r = (await api.InvokeAsync("ai_ask", new JsonObject { ["prompt"] = "heading Field review; oil rate per well; theme jewel", ["doc"] = new JsonObject(), ["page"] = 0 }))!;
        Assert.Equal(2, r["doc"]!["pages"]![0]!["widgets"]!.AsArray().Count);
        Assert.Equal("jewel", r["doc"]!["palette"]!.ToString());
        Assert.Contains("Done", r["reply"]!.ToString());
        Assert.Equal(3, r["ops"]!.AsArray().Count);
    }

    /// <summary>Calls three tools at once and then fails, as a model behind a poor connection does.</summary>
    private sealed class Hasty : IAssistant
    {
        public string Name => "hasty";
        public string Label => "Hasty";
        public string? Model => null;
        public async Task<string> TurnAsync(AssistantTurn turn, CancellationToken ct)
        {
            var all = await Task.WhenAll(Enumerable.Range(0, 20).Select(_ => turn.Execute("add_widget", Obj("""{"kind": "text", "text": "a"}"""), ct)));
            Assert.All(all, r => Assert.True(r.Ok));
            return turn.Prompt.Contains("fail") ? throw new InvalidOperationException("the line dropped") : "ok";
        }
        public Task ResetAsync(CancellationToken ct) => Task.CompletedTask;
        public void Dispose() { }
    }

    [Fact]
    public async Task CallsThatComeAtOnceAreAllKept()
    {
        using var api = Api(new Hasty());
        var r = (await api.InvokeAsync("ai_ask", Obj("""{"prompt": "go", "doc": {}}""")))!;
        Assert.Equal(20, r["doc"]!["pages"]![0]!["widgets"]!.AsArray().Select(w => w!["id"]!.ToString()).Distinct().Count());
        var e = await Assert.ThrowsAsync<DashException>(() => api.InvokeAsync("ai_ask", Obj("""{"prompt": "fail", "doc": {}}""")));
        Assert.Contains("the line dropped", e.Message);
    }
}
