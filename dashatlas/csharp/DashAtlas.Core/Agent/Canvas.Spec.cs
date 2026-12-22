using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>Custom plots: layers of marks from a spec (lib/plots/custom.ts draws them).</summary>
public sealed partial class Canvas
{
    [GeneratedRegex("^#[0-9a-fA-F]{6}$")]
    private static partial Regex Hex();

    private static bool Binned(JsonObject? e) => e?["bin"] is { } b && b.GetValueKind() != JsonValueKind.False;

    private static string? Unknown(JsonObject o, string[] keys) => o.Select(e => e.Key).Where(k => !keys.Contains(k)).ToArray() is { Length: > 0 } bad ? Js.Show(bad) : null;

    /// <summary>Check a spec against a dataset; gives the spec and the columns it reads.</summary>
    private (JsonObject Spec, List<string> Fields) CheckSpec(string? dataset, JsonNode? given)
    {
        var cols = ColumnsOf(dataset);
        if (given.IsText())
        {
            try { given = JsonNode.Parse(given!.GetValue<string>()); }
            catch (JsonException e) { throw new DashException($"spec is not JSON: {e.Message}"); }
        }
        if (given is not JsonObject spec) throw new DashException("spec must be an object: {mark, x, y, color, ...} or {layers: [...]}");
        string[] specKeys = _tools.List("spec_keys"), layerKeys = _tools.List("layer_keys"), encKeys = _tools.List("enc_keys"), channels = _tools.List("channels"),
            marks = _tools.List("marks"), aggs = _tools.List("spec_aggs"), hues = _tools.List("hues");
        if (Unknown(spec, specKeys) is { } bad) throw new DashException($"unknown spec key(s) {bad}; keys: {Js.Show(specKeys)}");
        if (spec["layers"] is { } ls && (ls is not JsonArray { Count: > 0 } la || !la.All(l => l is JsonObject))) throw new DashException("layers must be a non-empty list of objects");
        bool layered = spec["layers"] is not null;
        var shared = new JsonObject(spec.Where(e => channels.Contains(e.Key) || e.Key is "opacity" or "stack").Select(e => KeyValuePair.Create(e.Key, e.Value.Copy())));
        var layers = (layered ? spec.Objs("layers") : [[]]).Select(l =>
        {
            var o = Js.Merge(shared, l);
            o["mark"] = (l["mark"].IsBlank() ? spec["mark"] : l["mark"]).Copy();
            return o;
        }).ToArray();
        var fields = new List<string>();
        string? KindOf(JsonObject? e) => cols.Kind(e.Str("field"));

        for (int i = 0; i < layers.Length; i++)
        {
            var l = layers[i];
            string at = layered ? $"layer {i}" : "spec";
            if (Unknown(l, layerKeys) is { } badLayer) throw new DashException($"{at}: unknown key(s) {badLayer}; a layer has {Js.Show(layerKeys)}");
            string? mark = l.Str("mark");
            if (!marks.Contains(mark)) throw new DashException($"{at}: mark must be one of {Js.Show(marks)}");
            foreach (string ch in channels)
            {
                if (l[ch] is not { } node) continue;
                if (node is not JsonObject e) throw new DashException($"{at}.{ch} must be an object like {{\"field\": \"col\"}} or {{\"value\": ...}}");
                if (Unknown(e, encKeys) is { } badEnc) throw new DashException($"{at}.{ch}: unknown key(s) {badEnc}; an encoding has {Js.Show(encKeys)}");
                string? f = e["field"] is { } fn ? fn.IsText() ? fn.GetValue<string>() : fn.ToJsonString() : null;
                if (f is not null)
                {
                    if (!cols.Has(f)) throw new DashException($"{at}.{ch}: dataset {Js.Show(dataset)} has no column {Js.Show(e["field"])}; columns: {First(cols.Names, 60)}");
                    if (!fields.Contains(f)) fields.Add(f);
                }
                string? agg = e["agg"] is { } g ? Js.Plainly(g) : null;
                if (agg is not null)
                {
                    if (!aggs.Contains(agg)) throw new DashException($"{at}.{ch}.agg must be one of {Js.Show(aggs)}");
                    if (agg != "count" && string.IsNullOrEmpty(f)) throw new DashException($"{at}.{ch}: agg {Js.Show(agg)} needs a field");
                    if (agg is not ("count" or "first" or "last") && KindOf(e) == "cat") throw new DashException($"{at}.{ch}: {Js.Show(f)} is a category; agg {Js.Show(agg)} needs a number (use count)");
                }
                if (Binned(e)) CheckBin(e["bin"]!, $"{at}.{ch}", ch, f, cols);
                if (e["scale"] is { } sc && Js.Plainly(sc) is not ("linear" or "log")) throw new DashException($"{at}.{ch}.scale must be linear or log");
                if (e["sort"] is { } so && Js.Plainly(so) is not ("asc" or "desc")) throw new DashException($"{at}.{ch}.sort must be asc or desc");
                if (e.ContainsKey("value"))
                {
                    var v = e["value"];
                    if (ch == "color" && !(v.IsText() && (hues.Contains(v!.GetValue<string>()) || Hex().IsMatch(v.GetValue<string>()))))
                        throw new DashException($"{at}.color.value must be one of {Js.Show(hues)} or a #rrggbb hex");
                    if (ch == "size" && v.Num() is null) throw new DashException($"{at}.size.value must be a number (marker radius)");
                    if (ch is "x" or "y" or "text" or "series") throw new DashException($"{at}.{ch}: use a field, not a constant (rules draw constant lines)");
                }
                else if (f is null && agg != "count") throw new DashException($"{at}.{ch} needs a field (or agg count, or a value for color / size)");
            }

            bool Has(string ch) => l.Obj(ch) is { } e && (e.Text("field") is not null || e.Text("agg") is not null);
            bool Band(string ch) => l.Obj(ch) is { } e && ((KindOf(e) == "cat" && e.Text("agg") is null) || Binned(e));
            if (mark is "point" or "line" or "area" or "text" && !(Has("x") && Has("y"))) throw new DashException($"{at}: a {mark} mark needs x and y");
            if (mark == "text" && !Has("text")) throw new DashException($"{at}: a text mark needs a text encoding (a field)");
            if (mark == "bar")
            {
                if (!Band("x") && !Band("y")) throw new DashException($"{at}: a bar needs a category or binned axis (x or y), e.g. x: {{field: zone}} or x: {{field: PHIE, bin: 20}}");
                string other = Band("x") ? "y" : "x";
                if (l.Obj("x")?["bin"] is null && l.Obj("y")?["bin"] is null && l.Obj(other).Text("agg") is null)
                    throw new DashException($"{at}: bars per category need an aggregate on {other} (agg sum / mean / count ...), else rows overdraw");
            }
            if (mark == "rect")
            {
                if (!(Band("x") && Band("y"))) throw new DashException($"{at}: rect cells need x and y to be categories or binned");
                if (!Has("color")) throw new DashException($"{at}: rect cells need a color encoding (e.g. {{\"agg\": \"count\"}} or {{\"field\": \"PHIE\", \"agg\": \"mean\"}})");
            }
            if (mark == "rule" && !(Has("x") || Has("y"))) throw new DashException($"{at}: a rule needs x or y");
            if (mark is "line" or "area" && Band("y") && !Band("x")) throw new DashException($"{at}: lines run along x; put the category or bins on x");
        }
        // one kind of axis per channel across layers
        foreach (string ch in new[] { "x", "y" })
        {
            var kinds = new HashSet<string>();
            foreach (var e in layers.Select(l => l.Obj(ch)))
            {
                if (e.Text("field") is not null && e.Text("agg") is null && !Binned(e)) kinds.Add(KindOf(e) == "cat" ? "cat" : "num");
                else if (e.Text("agg") is not null) kinds.Add("num");
                else if (Binned(e)) kinds.Add("bin");
            }
            if (kinds.Contains("cat") && kinds.Count > 1) throw new DashException($"layers mix a category {ch} axis with a numeric one");
        }
        if (spec.ContainsKey("rules"))
        {
            if (spec["rules"] is not JsonArray rules || !rules.All(r => r is JsonObject o && (o.ContainsKey("x") || o.ContainsKey("y"))))
                throw new DashException("rules: a list of {x: number, label?} or {y: number, label?}");
            if (rules.OfType<JsonObject>().Any(r => (r.ContainsKey("x") && r.Num("x") is null) || (r.ContainsKey("y") && r.Num("y") is null))) throw new DashException("a rule's x / y is a number");
        }
        if (fields.Count == 0) throw new DashException("the spec reads no column: give x / y fields");
        return (spec.CopyObj(), fields);
    }

    private static void CheckBin(JsonNode bin, string at, string channel, string? field, ColumnSet cols)
    {
        if (channel is not ("x" or "y")) throw new DashException($"{at}: only x and y can bin");
        static bool Count(double? n) => n is >= 2 and <= 200 && n == Math.Floor(n.Value);
        bool ok = bin.GetValueKind() == JsonValueKind.True || Count(bin.Num());
        if (bin is JsonObject b)
        {
            double? step = b.Num("step");
            string keys = string.Join(",", b.Select(e => e.Key).Order(StringComparer.Ordinal));
            ok = keys is "step" or "anchor,step" ? step > 0 && (!b.ContainsKey("anchor") || b.Num("anchor") is not null) : keys == "count" && Count(b.Num("count"));
            var (lo, hi) = (cols[field].Num("min"), cols[field].Num("max"));
            if (ok && step is not null && (hi - lo) / step > 500) throw new DashException($"{at}.bin step {Js.Show(b["step"])} makes over 500 bins on {Js.Show(field)} ({Js.Show(cols[field]!["min"])}..{Js.Show(cols[field]!["max"])})");
        }
        if (!ok)
            throw new DashException(at + ".bin must be true, a bin count 2..200, {\"count\": n} or {\"step\": width} (bins of that width, edges on its multiples; \"anchor\": 1 moves the edges to 1 + k * width)");
        if (string.IsNullOrEmpty(field) || cols.Kind(field) == "cat") throw new DashException($"{at}: bin needs a numeric field");
    }

    private JsonNode AddCustomPlot(JsonObject a)
    {
        string dataset = a.Str("dataset")!;
        DatasetOf(dataset);
        var (spec, fields) = CheckSpec(dataset, a["spec"]);
        var options = a.Obj("options").CopyObj();
        options.Remove("spec");
        var opts = Js.Merge(new JsonObject { ["spec"] = spec }, Js.Drop(CheckOptions("plot", _plots.GetValueOrDefault("custom"), options)));
        var page = PageOf(a["page"]);
        var w = NewTile("plot", a);
        (w["plot"], w["title"], w["dataset"], w["bind"], w["opts"], w["origin"]) =
            ("custom", a.Text("title") ?? "Custom plot", dataset, new JsonObject { ["fields"] = Js.List(fields) }, opts, "custom");
        if (a.Is("limit")) w["limit"] = true;
        if (!a["where"].IsBlank()) w["where"] = CheckWhere(w, a["where"]);
        Looks(w, a);
        CheckColumnOptions(w);
        UseSource(dataset);
        Place(page, w, a.Int("x"), a.Int("y"));
        Note("add_custom_plot", $"added custom plot {w.Str("id")}");
        return Brief(w);
    }
}
