using System.Globalization;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>Short forms for reading and writing dashboard documents. A node that has a parent is copied when it is put elsewhere.</summary>
internal static class Js
{
    private static readonly JsonSerializerOptions Plain = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    public static string? Str(this JsonObject? o, string key) => o?[key] is JsonValue v && v.GetValueKind() == JsonValueKind.String ? v.GetValue<string>() : null;

    /// <summary>The text of a key, null when it is absent or empty.</summary>
    public static string? Text(this JsonObject? o, string key) => o.Str(key) is { Length: > 0 } s ? s : null;

    public static double? Num(this JsonNode? n) =>
        n is JsonValue v && v.GetValueKind() == JsonValueKind.Number ? double.Parse(v.ToJsonString(), CultureInfo.InvariantCulture) : null;

    public static double? Num(this JsonObject? o, string key) => (o?[key]).Num();

    public static int? Int(this JsonObject? o, string key) => o.Num(key) is { } d ? (int)Math.Clamp(d, int.MinValue, int.MaxValue) : null;

    public static bool? Bool(this JsonObject? o, string key) => o?[key]?.GetValueKind() switch { JsonValueKind.True => true, JsonValueKind.False => false, _ => null };

    public static bool Is(this JsonObject? o, string key) => o.Bool(key) == true;

    public static JsonObject? Obj(this JsonObject? o, string key) => o?[key] as JsonObject;

    public static JsonArray? Arr(this JsonObject? o, string key) => o?[key] as JsonArray;

    public static IEnumerable<JsonObject> Objs(this JsonObject? o, string key) => (o.Arr(key) ?? []).OfType<JsonObject>();

    /// <summary>A name or a list of names, as names.</summary>
    public static string[] Names(this JsonNode? n) => n switch
    {
        JsonArray a => [.. a.Where(x => x is not null).Select(x => x!.IsText() ? x!.GetValue<string>() : Json(x))],
        JsonValue v when v.IsText() => v.GetValue<string>() is { Length: > 0 } s ? [s] : [],
        _ => [],
    };

    public static bool IsText(this JsonNode? n) => n?.GetValueKind() == JsonValueKind.String;

    /// <summary>null, "", [], {} : nothing was given.</summary>
    public static bool IsBlank(this JsonNode? n) => n switch
    {
        null => true,
        JsonArray a => a.Count == 0,
        JsonObject o => o.Count == 0,
        _ => n.IsText() && n.GetValue<string>().Length == 0,
    };

    public static JsonNode? Copy(this JsonNode? n) => n?.DeepClone();

    public static JsonObject CopyObj(this JsonObject? o) => (JsonObject?)o?.DeepClone() ?? [];

    public static JsonArray List(IEnumerable<string> s) => new([.. s.Select(x => (JsonNode?)JsonValue.Create(x))]);

    public static JsonArray List(IEnumerable<JsonNode?> s) => new([.. s.Select(x => x is { Parent: not null } ? x.DeepClone() : x)]);

    public static JsonNode Number(double d) => d == Math.Floor(d) && Math.Abs(d) < 1e15 ? JsonValue.Create((long)d) : JsonValue.Create(d);

    /// <summary>Set, or take away when the value says nothing.</summary>
    public static void Put(this JsonObject o, string key, JsonNode? value, bool keep)
    {
        if (keep) o[key] = value;
        else o.Remove(key);
    }

    /// <summary>The entries of <paramref name="over"/> on top of a copy of <paramref name="under"/>.</summary>
    public static JsonObject Merge(JsonObject? under, JsonObject? over)
    {
        var o = under.CopyObj();
        foreach (var (k, v) in over ?? []) o[k] = v.Copy();
        return o;
    }

    /// <summary>A copy without the entries that are null (or blank, when asked).</summary>
    public static JsonObject Drop(JsonObject o, bool blank = false)
    {
        var r = new JsonObject();
        foreach (var (k, v) in o) if (!(blank ? v.IsBlank() : v is null)) r[k] = v.Copy();
        return r;
    }

    public static string Json(JsonNode? n) => n?.ToJsonString(Plain) ?? "null";

    /// <summary>
    /// A value as it reads in messages: 'text', ['a', 'b'], None. The same form as the Python engine's, so a skill or a
    /// test written for one fits the other.
    /// </summary>
    public static string Show(JsonNode? n) => n switch
    {
        null => "None",
        JsonArray a => $"[{string.Join(", ", a.Select(Show))}]",
        JsonObject o => $"{{{string.Join(", ", o.Select(e => $"{Show(e.Key)}: {Show(e.Value)}"))}}}",
        _ => n.GetValueKind() switch { JsonValueKind.String => Show(n.GetValue<string>()), JsonValueKind.True => "True", JsonValueKind.False => "False", _ => n.ToJsonString() },
    };

    public static string Show(string? s)
    {
        if (s is null) return "None";
        char q = s.Contains('\'') && !s.Contains('"') ? '"' : '\'';
        return q + s.Replace("\\", "\\\\").Replace("\n", "\\n").Replace("\t", "\\t").Replace(q == '\'' ? "'" : "\0", q == '\'' ? "\\'" : "\0") + q;
    }

    public static string Show(IEnumerable<string?> s) => $"[{string.Join(", ", s.Select(Show))}]";

    /// <summary>A plain value as text: 5, abc, True.</summary>
    public static string Plainly(JsonNode? n) => n.IsText() ? n!.GetValue<string>() : Show(n);
}

/// <summary>Words of a need, a column or a plot, reduced so that "Oil rates" and "oil_rate" meet.</summary>
internal sealed partial class Words(JsonObject find)
{
    private readonly HashSet<string> _stop = [.. find["stop"].Names()];
    private readonly Dictionary<string, HashSet<string>> _synonyms = find.Obj("synonyms")!.ToDictionary(e => e.Key, e => e.Value.Names().Select(Stem).ToHashSet());

    [GeneratedRegex("[a-z0-9]+(?:_[a-z0-9]+)*")]
    private static partial Regex Token();

    private static string Stem(string t) =>
        t.Length > 4 && t.EndsWith("ies", StringComparison.Ordinal) ? t[..^3] + "y" :
        t.Length > 3 && t[^1] == 's' && t[^2] != 's' ? t[..^1] : t;

    public HashSet<string> Of(string? text)
    {
        var o = new HashSet<string>();
        foreach (Match m in Token().Matches((text ?? "").ToLowerInvariant()))
        {
            o.Add(Stem(m.Value));
            foreach (string part in m.Value.Split('_')) o.Add(Stem(part));
        }
        o.RemoveWhere(t => t.Length == 0 || _stop.Contains(t));
        return o;
    }

    /// <summary>How well a candidate (its name, then everything else about it) covers the wanted words.</summary>
    public double Score(IReadOnlySet<string> want, string name, string rest)
    {
        HashSet<string> n = Of(name), r = Of(rest);
        double s = 0;
        foreach (string t in want)
        {
            if (n.Contains(t)) s += 2;
            else if (r.Contains(t)) s += 1.2;
            else if (_synonyms.TryGetValue(t, out var syn)) s += syn.Overlaps(n) ? 1.2 : syn.Overlaps(r) ? 0.7 : 0;
        }
        return s;
    }
}
