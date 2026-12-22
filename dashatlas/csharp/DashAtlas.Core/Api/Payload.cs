using System.Buffers;
using System.Buffers.Text;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>Writes the result of one call: plain JSON, and column values either as base64 inside the JSON or
/// set aside as bytes that travel beside it (<see cref="Reply.Blobs"/>).</summary>
public sealed class PayloadWriter
{
    internal PayloadWriter(Utf8JsonWriter json, List<ColumnData>? blobs) { Json = json; _blobs = blobs; }

    /// <summary>Smaller arrays stay in the JSON: a block of bytes has a cost of its own.</summary>
    private const int AsideFrom = 16 * 1024;

    private readonly List<ColumnData>? _blobs;
    private int _at;

    public Utf8JsonWriter Json { get; }

    public void Node(JsonNode? n)
    {
        if (n is null) Json.WriteNullValue();
        else n.WriteTo(Json);
    }

    /// <summary>A binary array: {"$nd": {"dtype", "shape", "b64"}} or, set aside, {"$nd": {"dtype", "shape", "at"}}.</summary>
    public void Nd(ColumnData d)
    {
        Json.WriteStartObject();
        Json.WriteStartObject("$nd");
        Json.WriteString("dtype", d.Dtype);
        Json.WriteStartArray("shape");
        Json.WriteNumberValue(d.Length);
        Json.WriteEndArray();
        if (_blobs is not null && d.ByteLength >= AsideFrom)
        {
            Json.WriteNumber("at", _at);
            _blobs.Add(d);
            _at = checked(_at + Aligned(d.ByteLength));
        }
        else
        {
            // written as a raw value: the writer's own base64 method stops at 125 MB
            byte[] text = ArrayPool<byte>.Shared.Rent(Base64.GetMaxEncodedToUtf8Length(d.ByteLength) + 2);
            text[0] = (byte)'"';
            Base64.EncodeToUtf8(d.Bytes, text.AsSpan(1), out _, out int n);
            text[n + 1] = (byte)'"';
            Json.WritePropertyName("b64");
            Json.WriteRawValue(text.AsSpan(0, n + 2), skipInputValidation: true);
            ArrayPool<byte>.Shared.Return(text);
        }
        Json.WriteEndObject();
        Json.WriteEndObject();
    }

    /// <summary>Each array starts on a multiple of 8 bytes, so the page can view it in place.</summary>
    internal static int Aligned(int bytes) => checked(bytes + 7) & ~7;
}

/// <summary>What a call returned: the envelope {"ok": true, "ms", "result"} or {"ok": false, "error"}, as UTF-8 JSON.</summary>
public sealed class Reply
{
    private static readonly JsonWriterOptions Options = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping, SkipValidation = true };

    private Reply(ReadOnlyMemory<byte> json, IReadOnlyList<ColumnData> blobs, bool ok)
    {
        Json = json;
        Blobs = blobs;
        Ok = ok;
        foreach (var b in blobs) BlobBytes += PayloadWriter.Aligned(b.ByteLength);
    }

    public bool Ok { get; }
    public ReadOnlyMemory<byte> Json { get; }
    /// <summary>Arrays the JSON refers to by position ("at"); empty when they are inside it as base64.</summary>
    public IReadOnlyList<ColumnData> Blobs { get; }
    public long BlobBytes { get; }
    public override string ToString() => Encoding.UTF8.GetString(Json.Span);

    /// <summary>Copy the arrays to where the JSON says they are.</summary>
    public void CopyBlobs(Span<byte> to)
    {
        int at = 0;
        foreach (var b in Blobs)
        {
            b.Bytes.CopyTo(to[at..]);
            at += PayloadWriter.Aligned(b.ByteLength);
        }
    }

    internal static Reply Success(Action<PayloadWriter> body, double ms, bool aside)
    {
        var buf = new ArrayBufferWriter<byte>(1024);
        var blobs = aside ? new List<ColumnData>() : null;
        using (var j = new Utf8JsonWriter(buf, Options))
        {
            j.WriteStartObject();
            j.WriteBoolean("ok", true);
            j.WriteNumber("ms", Math.Round(ms, 1));
            j.WritePropertyName("result");
            body(new PayloadWriter(j, blobs));
            j.WriteEndObject();
        }
        return new Reply(buf.WrittenMemory, blobs ?? [], true);
    }

    internal static Reply Failure(string kind, string message, string? trace = null)
    {
        var o = new JsonObject { ["ok"] = false, ["error"] = new JsonObject { ["kind"] = kind, ["message"] = message, ["trace"] = trace } };
        return new Reply(Encoding.UTF8.GetBytes(o.ToJsonString(new JsonSerializerOptions { Encoder = Options.Encoder })), [], false);
    }
}
