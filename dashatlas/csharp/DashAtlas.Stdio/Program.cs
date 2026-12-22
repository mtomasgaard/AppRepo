// The C# engine over stdin / stdout, one JSON object per line. Modes:
//
//   DashAtlas.Stdio            {"id", "method", "params"} in, {"id", "ok", "ms", "result"} out: the protocol of
//                              `python -m dashatlas --stdio`, so tests and scripts can talk to either engine.
//   DashAtlas.Stdio --page     the messages of the WPF host exactly as the page sees them: {"post": message}, or
//                              {"shared": message, "bin": base64} where WebView2 would hand over a shared buffer.
//
//   DashAtlas.Stdio canvas FILE OP [JSON]   one canvas operation on a dashboard file: what an agent with a shell uses
//                              (dashatlas/ai/skills/dashatlas-canvas/SKILL.md; the same as `python -m dashatlas canvas`)
//
// DASHATLAS_AI=scripted turns the assistant on with the offline stand-in for a model.
// DASHATLAS_PYTHON=<python> connects SimAtlas and LogAtlas through the Python packages.
// DASHATLAS_EXAMPLE_APP=1 connects the example sub-app written in C# (ReservoirApp).

using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using DashAtlas;

if (args is ["canvas", ..]) return await CanvasCommand.Run(args[1..]);

if (Environment.GetEnvironmentVariable("DASHATLAS_TEST_IDS") == "1") // the parity test compares ids too
{
    int n = 0;
    Canvas.NewId = prefix => $"{prefix}{++n:000000}";
}
var options = new DashOptions();
if (Environment.GetEnvironmentVariable("DASHATLAS_AI") == "scripted") options.Assistant = new ScriptedAssistant();
using var python = Environment.GetEnvironmentVariable("DASHATLAS_PYTHON") is { Length: > 0 } exe ? ProcessSource.Python(exe) : null;
if (python is not null) foreach (var s in ProcessSource.PythonApps(python)) options.Sources.Add(s);
var example = new ReservoirApp();
if (Environment.GetEnvironmentVariable("DASHATLAS_EXAMPLE_APP") == "1")
{
    options.Sources.Add(example.Source);
    options.Sources.Add(new CallSource("page", "Page app", PageApp.Call)); // a sub-app whose data is in a web page
}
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
    PageApp.Out = Line;
    using var bridge = new PageBridge(api, new LineChannel(Line));
    while (input.ReadLine() is { } line)
    {
        if (line.Trim().Length == 0) continue;
        if (!bridge.Receive(line)) await Host(line, bridge);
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

// Lines that are not from the page stand for things the host does:
//   {"host": "send", "event", "data"}    a message to the page (DashHost.Open, SetTheme, Show)
//   {"host": "put", "id", "values"}      a table of the host itself (DashApi.PutDataset)
//   {"host": "demo"}                     the demo window's first button: save the example dashboard and open it
//   {"host": "refresh"}                  the example sub-app has new values (DashApi.RefreshSourceAsync)
//   {"host": "evaluated", "id", "json"}  what the sub-app's web view answered to {"evaluate"} (WebViewSource)
async Task Host(string line, PageBridge bridge)
{
    var o = JsonNode.Parse(line) as JsonObject;
    switch ((string?)o?["host"])
    {
        case "send":
            bridge.Send((string)o["event"]!, o["data"] as JsonObject);
            break;
        case "demo":
            api.Dashboards.Save(ReservoirApp.Dashboard(), "reservoir-demo");
            bridge.Send("dashboard", new JsonObject { ["id"] = "reservoir-demo" });
            break;
        case "refresh":
            example.Seed++;
            await api.RefreshSourceAsync("reservoir");
            break;
        case "evaluated":
            PageApp.Answer((int)o["id"]!, (string)o["json"]!);
            break;
        case "put":
            string ds = (string)o["id"]!;
            api.PutDataset(new Dataset(ds, ds, [Column.Num("value", ((JsonArray)o["values"]!).Select(v => (double)v!).ToArray())]) { Source = "host" });
            break;
    }
}

/// <summary>Stands in for the web view of a sub-app: the test evaluates the expression in a page and sends the answer back.</summary>
internal static class PageApp
{
    private static readonly System.Collections.Concurrent.ConcurrentDictionary<int, TaskCompletionSource<string>> Waiting = new();
    private static int _next;

    public static async Task<string> Call(string method, string args, CancellationToken ct)
    {
        int id = Interlocked.Increment(ref _next);
        var done = Waiting[id] = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        Out?.Invoke([Encoding.UTF8.GetBytes($"{{\"evaluate\":{id},\"request\":{PageSource.Request(method, args)}}}")]);
        return PageSource.Response(await done.Task.WaitAsync(ct));
    }

    public static Action<ReadOnlyMemory<byte>[]>? Out { get; set; }

    public static void Answer(int id, string json)
    {
        if (Waiting.TryRemove(id, out var w)) w.TrySetResult(json);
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
