using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>Calls a method of a sub-app with JSON parameters and returns its envelope
/// ({"ok": true, "result"} or {"ok": false, "error"}).</summary>
public delegate Task<string> SubAppCall(string method, string paramsJson, CancellationToken ct);

/// <summary>
/// A sub-app that answers three calls over whatever channel the host already has to it:
/// <list type="bullet">
/// <item><c>dash_info()</c> returns {name, description, samples: [{id, name}]}</item>
/// <item><c>dash_manifest(sample?, path?)</c> returns {datasets: [meta], visuals: [spec]}</item>
/// <item><c>dash_columns(dataset, columns, sample?, path?)</c> returns {rows, columns: {name: $nd}}</item>
/// </list>
/// Values are asked for when a tile needs them and are not kept here.
/// </summary>
public sealed class CallSource(string id, string name, SubAppCall call) : IDashSource
{
    public string Id => id;
    public string Name => name;
    public string Description { get; init; } = "";
    /// <summary>Sent with every call, for a sub-app that answers for more than one project type.</summary>
    public JsonObject? Extra { get; init; }

    public async Task<IReadOnlyList<SourceSample>> SamplesAsync(CancellationToken ct = default)
    {
        var info = await Ask("dash_info", [], ct).ConfigureAwait(false);
        return (info["samples"] as JsonArray ?? []).OfType<JsonObject>()
            .Select(s => new SourceSample(Dataset.Str(s, "id") ?? "", Dataset.Str(s, "name") ?? Dataset.Str(s, "id") ?? "")).ToArray();
    }

    public async Task<SourceListing> OpenAsync(string? sample, string? path, CancellationToken ct = default)
    {
        JsonObject Where()
        {
            var w = new JsonObject();
            if (sample is not null) w["sample"] = sample;
            if (path is not null) w["path"] = path;
            return w;
        }

        var m = await Ask("dash_manifest", Where(), ct).ConfigureAwait(false);
        var sets = new List<Dataset>();
        foreach (var d in (m["datasets"] as JsonArray ?? []).OfType<JsonObject>())
        {
            string ds = Dataset.Str(d, "id") ?? throw new DashException($"{name}: a dataset has no id");
            sets.Add(Dataset.FromMeta(d, (names, c) =>
            {
                var p = Where();
                p["dataset"] = ds;
                p["columns"] = new JsonArray(names.Select(n => (JsonNode?)JsonValue.Create(n)).ToArray());
                return Columns(p, names, c);
            }, id));
        }
        return new SourceListing(sets, (m["visuals"] as JsonArray ?? []).OfType<JsonObject>().ToArray());
    }

    private string Params(JsonObject p)
    {
        foreach (var (k, v) in Extra ?? []) p[k] = v?.DeepClone();
        return p.ToJsonString();
    }

    private async Task<JsonObject> Ask(string method, JsonObject p, CancellationToken ct)
    {
        string text = await call(method, Params(p), ct).ConfigureAwait(false);
        JsonObject env;
        try { env = JsonNode.Parse(text) as JsonObject ?? throw new JsonException("not an object"); }
        catch (JsonException e) { throw new DashException($"{name}: {method} did not answer with JSON ({e.Message})", e); }
        if (env["ok"]?.GetValue<bool>() != true) throw new DashException($"{name}: {(env["error"] as JsonObject)?["message"]?.ToString() ?? "no answer"}");
        return env["result"] as JsonObject ?? throw new DashException($"{name}: {method} returned no object");
    }

    private async Task<IReadOnlyList<ColumnData>> Columns(JsonObject p, IReadOnlyList<string> names, CancellationToken ct)
    {
        string text = await call("dash_columns", Params(p), ct).ConfigureAwait(false);
        // read as a document: the base64 is decoded straight from the text, never made a string
        using var doc = JsonDocument.Parse(text);
        var env = doc.RootElement;
        if (!env.GetProperty("ok").GetBoolean()) throw new DashException($"{name}: {env.GetProperty("error").GetProperty("message").GetString()}");
        var cols = env.GetProperty("result").GetProperty("columns");
        var o = new ColumnData[names.Count];
        for (int i = 0; i < o.Length; i++)
        {
            if (!cols.TryGetProperty(names[i], out var c)) throw new DashException($"{name}: dash_columns left out '{names[i]}'");
            o[i] = Decode(c);
        }
        return o;
    }

    /// <summary>{"$nd"} as bytes; a plain JSON list of numbers works too (null = missing).</summary>
    private static ColumnData Decode(JsonElement c)
    {
        if (c.ValueKind == JsonValueKind.Array)
        {
            var v = new double[c.GetArrayLength()];
            int i = 0;
            foreach (var x in c.EnumerateArray()) v[i++] = x.ValueKind == JsonValueKind.Number ? x.GetDouble() : double.NaN;
            return ColumnData.Of(v);
        }
        var nd = c.GetProperty("$nd");
        return ColumnData.OfBytes(nd.GetProperty("dtype").GetString()!, nd.GetProperty("b64").GetBytesFromBase64());
    }
}
