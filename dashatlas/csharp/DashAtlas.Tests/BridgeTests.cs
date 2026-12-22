using System.Text.Json.Nodes;

namespace DashAtlas.Tests;

/// <summary>A web view that remembers what it was sent.</summary>
internal sealed class FakePage : IPageChannel
{
    private readonly List<JsonNode> _posted = [];
    private readonly SemaphoreSlim _new = new(0);
    public bool CanPostBytes { get; init; } = true;
    public byte[]? Bytes { get; private set; }
    public IReadOnlyList<JsonNode> Posted { get { lock (_posted) return _posted.ToArray(); } }

    public void Post(string json)
    {
        lock (_posted) _posted.Add(JsonNode.Parse(json)!);
        _new.Release();
    }

    public void PostBytes(string json, long size, FillBytes fill)
    {
        Bytes = new byte[size];
        fill(Bytes);
        Post(json);
    }

    public async Task<JsonNode> Next()
    {
        Assert.True(await _new.WaitAsync(5000));
        lock (_posted) return _posted[^1];
    }
}

public class BridgeTests : EngineTest
{
    [Fact]
    public async Task ACallIsAnsweredUnderItsId()
    {
        using var api = Engine();
        var page = new FakePage();
        using var bridge = new PageBridge(api, page);
        Assert.True(bridge.Receive("""{"id": 7, "method": "app_info", "params": "{}"}"""));
        var m = await page.Next();
        Assert.Equal(7, (int)m["id"]!);
        Assert.Equal("dotnet", (string?)JsonNode.Parse((string)m["body"]!)!["result"]!["backend"]);
        Assert.False(bridge.Receive("""{"type": "something of the host"}"""));
        Assert.False(bridge.Receive("not json"));
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task LargeColumnsUseSharedMemoryWhereThereIsSome(bool shared)
    {
        using var api = Engine();
        var page = new FakePage { CanPostBytes = shared };
        using var bridge = new PageBridge(api, page);
        bridge.Receive("""{"id": 1, "method": "dataset_columns", "params": {"id": "logs", "columns": ["GR", "well"]}}""");
        var nd = JsonNode.Parse((string)(await page.Next())["body"]!)!["result"]!["columns"]!["GR"]!["$nd"]!;
        var gr = (await api.Catalog.Get("logs").LoadAsync(["GR"]))[0];
        byte[] got = shared ? page.Bytes![(int)nd["at"]!..][..gr.ByteLength] : Convert.FromBase64String((string)nd["b64"]!);
        Assert.True(gr.Bytes.SequenceEqual(got));
        Assert.Equal(shared, page.Bytes is not null);
    }

    [Fact]
    public async Task NothingIsSentToAClosedPage()
    {
        using var api = Engine();
        var page = new FakePage();
        var bridge = new PageBridge(api, page);
        bridge.Dispose();
        bridge.Receive("""{"id": 1, "method": "app_info"}""");
        bridge.Send("theme", new JsonObject { ["value"] = "dark" });
        await Task.Delay(100);
        Assert.Empty(page.Posted);
    }

    [Fact]
    public void ACallIntoAPageIsReadable()
    {
        string js = (string)JsonNode.Parse(PageSource.Request("dash_info", "{\"a\":\"\u2028\"}"))!["expression"]!;
        Assert.Contains("\\u2028", js);
        Assert.Equal("{\"ok\":true}", PageSource.Response("""{"result": {"type": "string", "value": "{\"ok\":true}"}}"""));
        Assert.Equal("no project", Assert.Throws<DashException>(() => PageSource.Response("""{"result": {}, "exceptionDetails": {"text": "Uncaught", "exception": {"description": "Error: no project\n at f"}}}""")).Message);
    }

    [Fact]
    public void FileTypesForAWindowsDialog() =>
        Assert.Equal("Tables (*.csv;*.xlsx)|*.csv;*.xlsx|All files (*.*)|*.*", new PickRequest(false, ["Tables (*.csv;*.xlsx)", "All files (*.*)"]).Filter);
}
