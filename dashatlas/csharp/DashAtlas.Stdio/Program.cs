// The C# engine over stdin / stdout, one JSON object per line. Two modes:
//
//   DashAtlas.Stdio            {"id", "method", "params"} in, {"id", "ok", "ms", "result"} out: the protocol of
//                              `python -m dashatlas --stdio`, so tests and scripts can talk to either engine.
//   DashAtlas.Stdio --page     the messages of the WPF host exactly as the page sees them: {"post": message}, or
//                              {"shared": message, "bin": base64} where WebView2 would hand over a shared buffer.
//
// DASHATLAS_PYTHON=<python> connects SimAtlas and LogAtlas through the Python packages.

using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using DashAtlas;

var options = new DashOptions();
using var python = Environment.GetEnvironmentVariable("DASHATLAS_PYTHON") is { Length: > 0 } exe ? ProcessSource.Python(exe) : null;
if (python is not null) foreach (var s in ProcessSource.PythonApps(python)) options.Sources.Add(s);
using var api = new DashApi(options);

using var input = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false), false, 1 << 16);
using var output = Console.OpenStandardOutput();
var gate = new object();

void Line(params ReadOnlyMemory<byte>[] parts)
{
    lock (gate)
    {
        foreach (var p in parts) output.Write(p.Span);
        output.WriteByte((byte)'\n');
        output.Flush();
    }
}

if (args.Contains("--page"))
{
    using var bridge = new PageBridge(api, new LineChannel(Line));
    while (input.ReadLine() is { } line)
    {
        if (line.Trim().Length == 0) continue;
        if (!bridge.Receive(line)) Host(line, bridge);
    }
    return 0;
}

// Reads run side by side. A call that changes something waits for those before it, and those after wait for it.
var running = new List<Task>();
while (input.ReadLine() is { } line)
{
    if (line.Trim().Length == 0) continue;
    string id = "null", method = "", args_ = "{}";
    try
    {
        using var doc = JsonDocument.Parse(line);
        if (doc.RootElement.TryGetProperty("id", out var i)) id = i.GetRawText();
        method = doc.RootElement.GetProperty("method").GetString() ?? "";
        if (doc.RootElement.TryGetProperty("params", out var p)) args_ = p.ValueKind == JsonValueKind.String ? p.GetString()! : p.GetRawText();
    }
    catch (Exception e) when (e is JsonException or KeyNotFoundException or InvalidOperationException)
    {
        var err = new JsonObject { ["ok"] = false, ["error"] = new JsonObject { ["kind"] = "protocol", ["message"] = e.Message, ["trace"] = null } };
        Line(Encoding.UTF8.GetBytes($"{{\"id\":{id},{err.ToJsonString()[1..]}"));
        continue;
    }
    async Task Run()
    {
        var r = await api.CallAsync(method, args_).ConfigureAwait(false);
        Line(Encoding.UTF8.GetBytes($"{{\"id\":{id},"), r.Json[1..]);
    }
    if (api.IsMutating(method))
    {
        await Task.WhenAll(running);
        running.Clear();
        await Run();
    }
    else
    {
        running.RemoveAll(t => t.IsCompleted);
        running.Add(Task.Run(Run));
    }
}
await Task.WhenAll(running);
return 0;

// Lines that are not from the page stand for things the host does: {"host": "send", "event", "data"} | {"host": "put", "id", "values"}
void Host(string line, PageBridge bridge)
{
    var o = JsonNode.Parse(line) as JsonObject;
    switch ((string?)o?["host"])
    {
        case "send":
            bridge.Send((string)o["event"]!, o["data"] as JsonObject);
            break;
        case "put":
            string ds = (string)o["id"]!;
            api.PutDataset(new Dataset(ds, ds, [Column.Num("value", ((JsonArray)o["values"]!).Select(v => (double)v!).ToArray())]) { Source = "host" });
            break;
    }
}

/// <summary>Stands in for the web view: what the WPF host would post goes out as lines.</summary>
internal sealed class LineChannel(Action<ReadOnlyMemory<byte>[]> line) : IPageChannel
{
    public bool CanPostBytes => Environment.GetEnvironmentVariable("DASHATLAS_NO_SHARED") is not "1";

    public void Post(string json) => line([Encoding.UTF8.GetBytes($"{{\"post\":{json}}}")]);

    public void PostBytes(string json, long size, FillBytes fill)
    {
        byte[] b = new byte[size];
        fill(b);
        line([Encoding.UTF8.GetBytes($"{{\"shared\":{json},\"bin\":\"{Convert.ToBase64String(b)}\"}}")]);
    }
}
