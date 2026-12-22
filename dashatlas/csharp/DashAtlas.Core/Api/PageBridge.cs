using System.Collections.Concurrent;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>What a web view must be able to do for the page: send it a JSON message, and hand it a block of bytes.
/// Both may be called from any thread.</summary>
public interface IPageChannel
{
    /// <summary>Whether <see cref="PostBytes"/> works here. Without it arrays travel as base64 text.</summary>
    bool CanPostBytes { get; }
    void Post(string json);
    /// <summary>Send a JSON message together with <paramref name="size"/> bytes, which <paramref name="fill"/> writes.</summary>
    void PostBytes(string json, long size, FillBytes fill);
}

/// <summary>Writes into memory the page will see.</summary>
public delegate void FillBytes(Span<byte> target);

/// <summary>
/// The conversation between the page and the engine. The page posts {id, method, params}; the answer is {id, body} with the
/// envelope as text, and large arrays beside it as bytes. The host sends {event, ...} on its own account.
/// </summary>
/// <remarks>Knows nothing of WebView2, so it is tested without a window. frontend/src/lib/api/client.ts is the other end.</remarks>
public sealed class PageBridge : IDisposable
{
    private static readonly JsonSerializerOptions Relaxed = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };
    private readonly DashApi _api;
    private readonly IPageChannel _page;
    private readonly CancellationTokenSource _closed = new();

    public PageBridge(DashApi api, IPageChannel page)
    {
        _api = api;
        _page = page;
        _api.PageIsStale += OnDatasets;
    }

    /// <summary>A message from the page. False when it is not one of ours (a host may use the same web view for its own).</summary>
    public bool Receive(string message)
    {
        int id;
        string method;
        string? args;
        try
        {
            using var doc = JsonDocument.Parse(message);
            var m = doc.RootElement;
            if (m.ValueKind != JsonValueKind.Object || !m.TryGetProperty("id", out var i) || !i.TryGetInt32(out id) || !m.TryGetProperty("method", out var n) || n.GetString() is not { } name) return false;
            method = name;
            args = m.TryGetProperty("params", out var p) ? p.ValueKind == JsonValueKind.String ? p.GetString() : p.GetRawText() : null;
        }
        catch (Exception e) when (e is JsonException or InvalidOperationException) { return false; }
        _ = Task.Run(() => Answer(id, method, args));
        return true;
    }

    private async Task Answer(int id, string method, string? args)
    {
        var reply = await _api.CallAsync(method, args, _page.CanPostBytes, _closed.Token).ConfigureAwait(false);
        if (_closed.IsCancellationRequested) return;
        string json = Message(id, reply);
        if (reply.Blobs.Count == 0) _page.Post(json);
        else _page.PostBytes(json, reply.BlobBytes, reply.CopyBlobs);
    }

    private static string Message(int id, Reply reply) => $"{{\"id\":{id},\"body\":{JsonSerializer.Serialize(reply.ToString(), Relaxed)}}}";

    /// <summary>Tell the page something: "dashboard" {id}, "theme" {value}, "view" {id}, "datasets" {ids}.</summary>
    public void Send(string name, JsonObject? data = null)
    {
        var o = data is null ? [] : (JsonObject)data.DeepClone();
        o["event"] = name;
        if (!_closed.IsCancellationRequested) _page.Post(o.ToJsonString(Relaxed));
    }

    private void OnDatasets(IReadOnlyList<string> ids) => Send("datasets", new JsonObject { ["ids"] = new JsonArray(ids.Select(i => (JsonNode?)JsonValue.Create(i)).ToArray()) });

    public void Dispose()
    {
        _api.PageIsStale -= OnDatasets;
        _closed.Cancel();
    }
}
