using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>Adding and changing tiles, and the checks of their parts.</summary>
public sealed partial class Canvas
{
    private static readonly string[] BriefKeys = ["id", "kind", "title", "subtitle", "plot", "dataset", "bind", "dataset2", "bind2", "opts", "where", "limit",
        "x", "y", "w", "h", "frame", "hideTitle", "locked", "z", "origin"];

    /// <summary>A tile in short, as operations answer with it.</summary>
    private static JsonObject Brief(JsonObject w)
    {
        var o = new JsonObject();
        foreach (string k in BriefKeys)
            if (w.ContainsKey(k) && (k is "x" or "y" or "w" or "h" || !(w[k].IsBlank() || w.Bool(k) == false || w.Num(k) == 0))) o[k] = w[k].Copy();
        if (w.Str("kind") is "text" or "section" && w.Text("text") is { } text) o["text"] = Cut(text, 160);
        if (w.Text("image") is { } image) o["image"] = image.Length > 40 ? image[..40] + "…" : image;
        if (!o.Obj("opts")?["spec"].IsBlank() ?? false) o["opts"]!["spec"] = "(custom spec; describe_widget shows it)";
        return o;
    }

    private static string Cut(string s, int n) => s.Length > n ? s[..n] : s;

    private JsonObject NewTile(string kind, JsonObject a)
    {
        double?[] size = [.. _tools.Tables.Obj("grid").Obj("size").Arr(kind)!.Select(n => n.Num())];
        int Side(string k, int i, int most) => Math.Clamp(a.Int(k) is { } v and not 0 ? v : (int)size[i]!.Value, 2, most);
        return new JsonObject { ["id"] = NewId("w"), ["kind"] = kind, ["x"] = 0, ["y"] = 0, ["w"] = Side("w", 0, _cols), ["h"] = Side("h", 1, _maxH) };
    }

    private JsonNode AddWidget(JsonObject a, string? origin = null)
    {
        string kind = a.Str("kind")!;
        string? title = a.Text("title"), text = a.Text("text"), dataset = a.Text("dataset");
        JsonObject? bind = a.Obj("bind"), options = a.Obj("options");
        if (!_tools.List("kinds").Contains(kind)) throw new DashException($"kind must be one of {Js.Show(_tools.List("kinds"))}");
        if (kind == "plot" && a.Str("plot") == "custom")
        {
            if (options?["spec"] is not { } spec) throw new DashException("a custom plot needs options.spec (or use add_custom_plot)");
            var c = a.CopyObj();
            c["spec"] = spec.DeepClone();
            c.TryAdd("dataset", "");
            c.Remove("options");
            return AddCustomPlot(c);
        }
        var page = PageOf(a["page"]);
        var w = NewTile(kind, a);
        void Options()
        {
            var o = CheckOptions(kind, null, options);
            w.Put("opts", o, o.Count > 0);
        }
        switch (kind)
        {
            case "plot":
                string plot = a.Text("plot") ?? throw new DashException("a plot widget needs `plot` (see list_plots)");
                var p = _plots.GetValueOrDefault(plot) ?? throw NoPlot(plot);
                var sample = p.Obj("sample")!;
                string ds = dataset ?? sample.Str("dataset")!;
                DatasetOf(ds);
                bool own = ds == sample.Str("dataset");
                if (own && bind is not { Count: > 0 }) bind = sample.Obj("bind");
                else if (own)
                {
                    // a partial binding on the sample dataset takes the sample's required roles it lacks, never its optional
                    // ones (a colour, series or size nobody asked for)
                    var need = p.Objs("roles").Where(r => r.Is("required")).Select(r => r.Str("key")).ToHashSet();
                    bind = Js.Merge(new JsonObject(sample.Obj("bind")!.Where(e => need.Contains(e.Key)).Select(e => KeyValuePair.Create(e.Key, e.Value.Copy()))), bind);
                }
                w["plot"] = plot;
                w["dataset"] = ds;
                w["bind"] = Js.Drop(CheckBind(kind, p, ds, bind), blank: true);
                w["opts"] = Js.Drop(CheckOptions(kind, p, options ?? (own ? sample.Obj("opts") : null)));
                string? ds2 = a.Str("dataset2");
                if (p.Obj("second") is not null)
                {
                    ds2 ??= own ? sample.Str("dataset2") : null;
                    if (!string.IsNullOrEmpty(ds2))
                    {
                        DatasetOf(ds2);
                        var b2 = a.Obj("bind2") is { Count: > 0 } given ? given : ds2 == sample.Str("dataset2") ? sample.Obj("bind2") : null;
                        w["dataset2"] = ds2;
                        w["bind2"] = Js.Drop(CheckBind(kind, p, ds2, b2, second: true, partial: true), blank: true);
                    }
                }
                else if (!string.IsNullOrEmpty(ds2)) throw new DashException($"plot {Js.Show(plot)} takes no second dataset");
                w["title"] = title ?? p.Str("name");
                break;
            case "text":
                w["text"] = text ?? (title is not null ? $"## {title}" : "## Notes");
                if (title is not null && text is not null) w["title"] = title;
                if (dataset is not null)
                {
                    DatasetOf(dataset);
                    w["dataset"] = dataset;
                }
                CheckLive(w);
                Options();
                break;
            case "image":
                if (a.Text("image") is { } src) w["image"] = Image(src);
                if (title is not null) w["title"] = title;
                Options();
                w["hideTitle"] = true;
                w["frame"] = "none";
                break;
            case "section":
                w["title"] = title ?? "Section";
                if (text is not null) w["text"] = text;
                w["frame"] = "flat";
                break;
            default:
                if (dataset is null) throw new DashException($"a {kind} widget needs `dataset` (see list_datasets)");
                DatasetOf(dataset);
                w["dataset"] = dataset;
                w["bind"] = Js.Drop(CheckBind(kind, null, dataset, bind), blank: true);
                w["opts"] = Js.Drop(CheckOptions(kind, null, options));
                w["title"] = title ?? kind switch { "kpi" => "KPI", "table" => "Table", "crosstab" => "Cross table", _ => "Filters" };
                if (kind == "kpi") CheckKpi(w);
                if (kind == "table") CheckTable(w);
                break;
        }
        if (!a["where"].IsBlank())
        {
            if (kind is "image" or "section" or "filter") throw new DashException($"a {kind} tile takes no where");
            w["where"] = CheckWhere(w, a["where"]);
        }
        if (a.Is("limit")) w["limit"] = true;
        Looks(w, a);
        if (kind == "plot")
        {
            CheckColumnOptions(w);
            w["origin"] = origin ?? a.Text("origin") ?? "library";
        }
        UseSources(w);
        Place(page, w, a.Int("x"), a.Int("y"));
        Note("add_widget", $"added {w.Str("plot") ?? kind} {w.Str("id")}");
        return Noted(w);
    }

    private JsonObject Noted(JsonObject w)
    {
        var o = Brief(w);
        if (ScopeNote(w) is { } note) o["note"] = note;
        return o;
    }

    private JsonNode AddHeading(JsonObject a)
    {
        string? sub = a.Text("subtitle");
        var c = new JsonObject
        {
            ["kind"] = "text", ["text"] = $"# {a.Str("text")}" + (sub is null ? "" : $"\n{sub}"), ["options"] = new JsonObject { ["size"] = a.Str("size") ?? "l" },
            ["frame"] = "none", ["hide_title"] = true, ["w"] = a.Int("w") is { } w and not 0 ? w : 16, ["h"] = a.Int("h") is { } h and not 0 ? h : sub is null ? 2 : 3,
        };
        foreach (string k in new[] { "x", "y", "page" }) if (a[k] is { } v) c[k] = v.DeepClone();
        return AddWidget(c);
    }

    private JsonNode AddSection(JsonObject a)
    {
        var c = a.CopyObj();
        c["kind"] = "section";
        c.TryAdd("title", "Section");
        if (a["note"] is { } note) c["text"] = note.DeepClone();
        return AddWidget(c);
    }

    private JsonNode RemoveWidget(JsonObject a)
    {
        string id = a.Str("id")!;
        var (page, w) = FindWidget(id);
        Widgets(page).Remove(w);
        Settle(page);
        Note("remove_widget", $"removed {id}");
        return new JsonObject { ["removed"] = id };
    }

    /// <summary>
    /// Change a tile. The checks work on a copy that replaces the tile when all of them passed, so a refused change leaves
    /// the tile as it was.
    /// </summary>
    private JsonNode UpdateWidget(JsonObject a)
    {
        var (page, old) = FindWidget(a.Str("id"));
        var w = old.CopyObj();
        Change(w, a);
        if (a.Str("subtitle") is not null) Looks(w, new JsonObject { ["subtitle"] = a.Str("subtitle") });
        string kind = w.Str("kind")!;
        if (a["where"] is { } where)
        {
            if (where.IsBlank()) w.Remove("where");
            else if (kind is "image" or "section" or "filter") throw new DashException($"a {kind} tile takes no where");
            else w["where"] = CheckWhere(w, where);
        }
        if (kind == "kpi") CheckKpi(w);
        if (kind == "table") CheckTable(w);
        if (kind == "plot") CheckColumnOptions(w);
        UseSources(w);
        var list = Widgets(page);
        list[list.IndexOf(old)] = w;
        Note("update_widget", $"updated {w.Str("id")}");
        return Noted(w);
    }

    private void Change(JsonObject w, JsonObject a)
    {
        string kind = w.Str("kind")!;
        string? title = a.Str("title"), text = a.Str("text"), dataset = a.Str("dataset"), plot = a.Str("plot"), dataset2 = a.Str("dataset2"), image = a.Str("image");
        JsonObject? bind = a.Obj("bind"), options = a.Obj("options"), bind2 = a.Obj("bind2");
        var looks = a.CopyObj();
        looks.Remove("subtitle");
        Looks(w, looks);
        if (image is not null)
        {
            if (kind != "image") throw new DashException("only image widgets have an image");
            w.Put("image", image.Length > 0 ? Image(image) : null, image.Length > 0);
        }
        if (kind == "plot" && w.Str("plot") == "custom" && plot is null or "custom" && options?["spec"] is { } given)
        {
            var (spec, fields) = CheckSpec(dataset ?? w.Str("dataset"), given);
            options = options.CopyObj();
            options.Remove("spec");
            w["opts"] = Js.Merge(w.Obj("opts"), new JsonObject { ["spec"] = spec });
            w["bind"] = new JsonObject { ["fields"] = Js.List(fields) };
            if (!string.IsNullOrEmpty(dataset)) w["dataset"] = dataset;
            dataset = null;
        }
        void SetOptions(JsonObject? p)
        {
            if (options is not null) w["opts"] = Js.Drop(Js.Merge(w.Obj("opts"), CheckOptions(kind, p, options)));
        }
        if (kind is "text" or "section" or "image")
        {
            if (dataset is not null)
            {
                if (kind != "text") throw new DashException($"a {kind} widget has no dataset");
                if (dataset.Length > 0) DatasetOf(dataset);
                w.Put("dataset", dataset, dataset.Length > 0);
            }
            if (text is not null)
            {
                if (kind == "image") throw new DashException("image widgets have no text");
                w["text"] = text;
            }
            if (kind == "text") CheckLive(w);
            SetOptions(null);
            if (title is not null) w.Put("title", title, title.Length > 0);
            return;
        }
        if (plot is not null)
        {
            if (kind != "plot") throw new DashException("only plot widgets have a plot type");
            var q = _plots.GetValueOrDefault(plot) ?? throw NoPlot(plot);
            if (w.Text("title") is null || w.Str("title") == PlotOf(w).Str("name")) w["title"] = q.Str("name");
            w["plot"] = plot;
            string? ds = !string.IsNullOrEmpty(dataset) ? dataset : w.Str("dataset");
            var sample = q.Obj("sample")!;
            if (ds == sample.Str("dataset") && bind is null)
            {
                (w["bind"], w["opts"]) = (sample.Obj("bind").CopyObj(), sample.Obj("opts").CopyObj());
                if (q.Obj("second") is not null && sample.Text("dataset2") is { } d2) (w["dataset2"], w["bind2"]) = (d2, sample.Obj("bind2").CopyObj());
            }
            else
            {
                // keep what still fits the new roles
                var cols = ds is null ? new ColumnSet() : ColumnsOf(ds);
                var keep = new JsonObject();
                foreach (var (k, v) in w.Obj("bind") ?? [])
                    if (q.Objs("roles").FirstOrDefault(r => r.Str("key") == k) is { } r && v.Names().All(n => Fits(r.Str("kind")!, cols.Kind(n))))
                        keep[k] = r.Is("multi") || v is not JsonArray l ? v.Copy() : l[0].Copy();
                (w["bind"], w["opts"]) = (keep, new JsonObject());
                if (q.Obj("second") is null)
                {
                    w.Remove("dataset2");
                    w.Remove("bind2");
                }
            }
        }
        var p = kind == "plot" ? PlotOf(w) : null;
        if (dataset is not null)
        {
            DatasetOf(dataset);
            if (dataset != w.Str("dataset"))
            {
                var cols = ColumnsOf(dataset);
                w["bind"] = p is not null && dataset == p.Obj("sample").Str("dataset") && bind is null ? p.Obj("sample").Obj("bind").CopyObj()
                    : new JsonObject((w.Obj("bind") ?? []).Where(e => e.Value.Names().All(cols.Has)).Select(e => KeyValuePair.Create(e.Key, e.Value.Copy())));
            }
            w["dataset"] = dataset;
        }
        if (bind is not null)
        {
            if (w.Text("dataset") is null) throw new DashException("set a dataset first");
            w["bind"] = Js.Drop(Js.Merge(w.Obj("bind"), CheckBind(kind, p, w.Str("dataset"), bind, partial: true)), blank: true);
        }
        if (w.Text("dataset") is { } now) CheckBind(kind, p, now, w.Obj("bind"), partial: kind is "kpi" or "table" or "filter");
        if (dataset2 is not null)
        {
            if (p.Obj("second") is null) throw new DashException("this widget takes no second dataset");
            if (dataset2.Length > 0)
            {
                DatasetOf(dataset2);
                w["dataset2"] = dataset2;
                if (dataset2 == p.Obj("sample").Str("dataset2") && bind2 is null) w["bind2"] = p.Obj("sample").Obj("bind2").CopyObj();
            }
            else
            {
                w.Remove("dataset2");
                w.Remove("bind2");
            }
        }
        if (bind2 is not null)
        {
            if (w.Text("dataset2") is null) throw new DashException("set dataset2 first");
            w["bind2"] = Js.Drop(Js.Merge(w.Obj("bind2"), CheckBind(kind, p, w.Str("dataset2"), bind2, second: true, partial: true)), blank: true);
        }
        SetOptions(p);
        if (title is not null) w.Put("title", title, title.Length > 0);
        if (text is not null) throw new DashException("only text and section widgets have text");
        if (a.Bool("limit") is { } limit) w.Put("limit", true, limit);
    }

    private void Looks(JsonObject w, JsonObject a)
    {
        if (a.Str("subtitle") is { } sub)
        {
            if (w.Str("kind") == "image" && sub.Length > 0) throw new DashException("an image tile has no subtitle");
            w.Put("subtitle", Cut(sub, 120), sub.Length > 0);
        }
        if (a.Str("frame") is { } frame)
        {
            if (!_tools.List("frames").Contains(frame)) throw new DashException($"frame must be one of {Js.Show(_tools.List("frames"))}");
            w["frame"] = frame;
        }
        if (a.Bool("hide_title") is { } hide) w.Put("hideTitle", true, hide);
        if (a.Bool("locked") is { } locked) w.Put("locked", true, locked);
    }

    // ================================================================ checks
    /// <summary>
    /// A tile's own filters as the page stores them: [{col, kind set, values} | {col, kind range, min, max}]. Takes that list,
    /// or the short form {"run": "base", "zone": ["A", "B"], "PHIE": {"min": 0.1}}.
    /// </summary>
    private JsonArray CheckWhere(JsonObject w, JsonNode? where)
    {
        if (where.IsText())
        {
            try { where = JsonNode.Parse(where!.GetValue<string>()); }
            catch (JsonException e) { throw new DashException($"where takes JSON: {e.Message}"); }
        }
        var items = where switch
        {
            JsonObject o => o.Select(e => Js.Merge(new JsonObject { ["col"] = e.Key }, e.Value as JsonObject ?? new JsonObject { ["values"] = e.Value.Copy() })).ToArray(),
            JsonArray l when l.All(f => f is JsonObject) => l.OfType<JsonObject>().ToArray(),
            JsonArray => throw new DashException("where is a list of {col, values} / {col, min, max} or a dict column -> value(s)"),
            _ => throw new DashException("where is a dict like {\"run\": \"base\"} or {\"PHIE\": {\"min\": 0.1, \"max\": 0.3}}, or a list of filters"),
        };
        string[] dss = [.. new[] { w.Text("dataset"), w.Text("dataset2") }.OfType<string>()];
        if (dss.Length == 0) throw new DashException("where needs the tile's dataset");
        string[] names = ["values", "in", "value", "eq", "labels"]; // what agents reach for
        var result = new JsonArray();
        foreach (var f in items)
        {
            string? col = f.Text("col") ?? f.Text("column");
            var sets = dss.Select(ColumnsOf).Where(c => c.Has(col)).ToArray();
            if (sets.Length == 0) throw new DashException($"where: no column {Js.Show(col)} in {Js.Show(dss)}; columns: {First(ColumnsOf(dss[0]).Names)}");
            var vals = names.Select(k => f[k]).FirstOrDefault(v => !(v is null or JsonArray { Count: 0 } || v.IsText() && v.IsBlank()));
            string[] unknown = [.. f.Select(e => e.Key).Except(["col", "column", "kind", "min", "max", .. names]).Order(StringComparer.Ordinal)];
            if (unknown.Length > 0) throw new DashException($"where: unknown key(s) {Js.Show(unknown)} in the filter on {Js.Show(col)}; use values (labels to keep) or min / max");
            string? kind = sets[0].Kind(col);
            if (kind == "cat")
            {
                string[] keep = vals is JsonArray l ? [.. l.Select(Js.Plainly)] : vals is null ? [] : [Js.Plainly(vals)];
                if (keep.Length == 0) throw new DashException($"where: {Js.Show(col)} is a category: give the label(s) to keep from {First(sets[0].Labels(col), 30)}");
                var labels = sets.SelectMany(c => c.Labels(col)).ToHashSet();
                string[] bad = [.. keep.Where(v => labels.Count > 0 && !labels.Contains(v))];
                if (bad.Length > 0) throw new DashException($"where: {Js.Show(col)} has no label(s) {Js.Show(bad)}; labels: {First(labels.OrderBy(x => x, NaturalOrder.Instance))}");
                result.Add((JsonNode)new JsonObject { ["col"] = col, ["kind"] = "set", ["values"] = Js.List(keep) });
            }
            else
            {
                var (lo, hi) = (f["min"], f["max"]);
                if (vals is JsonArray { Count: 2 } pair && lo is null && hi is null) (lo, hi) = (pair[0], pair[1]);
                if (lo is null && hi is null) throw new DashException($"where: {Js.Show(col)} is {kind}: give min and / or max");
                double End(JsonNode? n, double open) => n is null ? open : n.Num() ?? (n.IsText() && double.TryParse(n.GetValue<string>(), CultureInfo.InvariantCulture, out double d) ? d :
                    throw new DashException($"where: min / max of {Js.Show(col)} must be numbers"));
                result.Add((JsonNode)new JsonObject { ["col"] = col, ["kind"] = "range", ["min"] = End(lo, -1e300), ["max"] = End(hi, 1e300) }); // an end left out stays open
            }
        }
        return result;
    }

    private void CheckTable(JsonObject w)
    {
        if (w.Text("dataset") is not { } ds) return;
        var cols = ColumnsOf(ds);
        string[] shown = (w.Obj("bind")?["columns"]).Names();
        if (w.Obj("opts")?["bars"] is { } bars && !bars.IsBlank())
        {
            if (bars is not JsonArray l || !l.All(b => b.IsText())) throw new DashException("bars takes a list of column names, e.g. [\"cum_oil\"]");
            string[] nums = [.. cols.OfKind("num")], bad = [.. bars.Names().Except(nums)], hidden = [.. bars.Names().Where(b => shown.Length > 0 && !shown.Contains(b))];
            if (bad.Length > 0) throw new DashException($"bars takes numeric columns of {ds}: {Js.Show(bad)} are not; numeric: {Js.Show(nums)}");
            if (hidden.Length > 0) throw new DashException($"bars {Js.Show(hidden)} are not among the table's columns {Js.Show(shown)}: add them to bind.columns");
        }
        if (w.Obj("opts")?["spark"] is { } sp && !sp.IsBlank())
        {
            var o = sp as JsonObject;
            if (o is null || new[] { "dataset", "key", "x", "y" }.Any(k => o.Text(k) is null)) throw new DashException($"spark takes {{dataset, key, x, y}}: {Help("table")}");
            string other = o.Str("dataset")!;
            if (!_datasets.ContainsKey(other)) throw new DashException($"spark: no dataset {Js.Show(other)}; datasets: {Js.Show(_ids.Order(StringComparer.Ordinal))}");
            var oc = ColumnsOf(other);
            string[] keys = [.. oc.OfKind("cat").Where(n => cols.Kind(n) == "cat")];
            if (!keys.Contains(o.Str("key"))) throw new DashException($"spark key must be a category column of both {ds} and {other}: {(keys.Length > 0 ? Js.Show(keys) : "none in common")}");
            if (oc.Kind(o.Str("x")) is not ("num" or "date")) throw new DashException($"spark x must be a date or number column of {other}");
            if (oc.Kind(o.Str("y")) != "num") throw new DashException($"spark y must be a numeric column of {other}");
            UseSource(other);
        }
    }

    private string Help(string key) => _tools.Tables.Obj("help").Str(key)!;

    private void CheckKpi(JsonObject w)
    {
        string? v = w.Obj("bind").Text("value");
        string agg = w.Obj("opts").Str("agg") ?? "sum";
        if (v is not null && ColumnsOf(w.Str("dataset")).Kind(v) == "cat" && agg is not ("count" or "distinct"))
            throw new DashException($"{Js.Show(v)} is a category column: a KPI on it counts (options.agg count or distinct), not {Js.Show(agg)}");
        if (agg == "distinct" && v is null) throw new DashException("agg distinct counts the different values of a column: bind value");
    }

    /// <summary>A one-well plot titled as the field or a total: say so (the agent meant the sum).</summary>
    private string? ScopeNote(JsonObject w)
    {
        if (!PlotOf(w).Objs("options").Any(o => o.Str("key") == "scope")) return null;
        var opts = w.Obj("opts");
        if (opts.Str("scope") == "all" || !_tools.Words.Of($"{w.Str("title")} {w.Str("subtitle")}").Overlaps(["field", "total", "all", "overall", "sum"])) return null;
        return $"this {w.Str("plot")} shows one well ({opts.Text("well") ?? "the marked or first"}): options {{\"scope\": \"all\"}} sums every well into the field";
    }

    /// <summary>Options that name columns or values: trellis (a category column), highlight (its labels), refs (values on the axes).</summary>
    private void CheckColumnOptions(JsonObject w)
    {
        var o = w.Obj("opts");
        var cols = ColumnsOf(w.Str("dataset"));
        if (o.Text("trellis") is { } t && cols.Kind(t) != "cat") throw new DashException($"trellis takes a category column of {w.Str("dataset")}: {Js.Show(cols.OfKind("cat"))}");
        if (o.Text("highlight") is { } hl)
        {
            string[] want = [.. hl.Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries)];
            string[] bound = [.. (w.Obj("bind") ?? []).SelectMany(e => e.Value.Names())], cats = [.. bound.Where(n => cols.Kind(n) == "cat")];
            var names = cats.SelectMany(cols.Labels).ToHashSet();
            if (w.Str("plot") == "line") names.UnionWith((w.Obj("bind")?["y"]).Names());
            string[] bad = [.. want.Where(x => !names.Contains(x, StringComparer.OrdinalIgnoreCase))];
            if (bad.Length > 0)
                throw new DashException($"highlight: {Js.Show(bad)} not found; it takes " + (cats.Length > 0 ? $"labels of {Js.Show(cats)}: {First(names.OrderBy(x => x, NaturalOrder.Instance), 30)}"
                    : "bind a category column (colour, series, label) to highlight its labels"));
            o!["highlight"] = string.Join(", ", want);
        }
        if (o?["refs"] is { } refs && !refs.IsBlank()) CheckRefs(o, refs);
    }

    private void CheckRefs(JsonObject opts, JsonNode refs)
    {
        if (refs is JsonObject one) opts["refs"] = refs = new JsonArray(one.DeepClone());
        if (refs is not JsonArray { Count: <= 12 } list) throw new DashException($"refs takes a list of up to 12 references: {Help("look")}");
        string[] stats = _tools.List("ref_stats");
        foreach (var n in list)
        {
            if (n is not JsonObject r || r.ContainsKey("x") == r.ContainsKey("y")) throw new DashException($"each ref has one of x or y: {Js.Show(n)}; {Help("look")}");
            string[] extra = [.. r.Select(e => e.Key).Except(["x", "y", "label", "color"]).Order(StringComparer.Ordinal)];
            if (extra.Length > 0) throw new DashException($"a ref takes x or y, label, color: not {Js.Show(extra)}");
            var v = r["x"] ?? r["y"];
            if (v is JsonArray band && band.Count != 2) throw new DashException($"a band takes [from, to]: {Js.Show(v)}");
            foreach (var x in v as JsonArray ?? new JsonArray(v.Copy()))
            {
                if (x.Num() is not null) continue;
                if (!x.IsText()) throw new DashException($"a ref value is a number, a date, or one of {Js.Show(stats)}: {Js.Show(x)}");
                string s = x!.GetValue<string>().Trim();
                if (!stats.Contains(s.ToLowerInvariant()) && !double.TryParse(s, CultureInfo.InvariantCulture, out _) &&
                    !DateOnly.TryParseExact(Cut(s, 10), "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out _))
                    throw new DashException($"a ref value is a number, a date (2030-01-01), or one of {Js.Show(stats)}: {Js.Show(x)}");
            }
            if (r.ContainsKey("label") && r.Str("label") is not { Length: <= 60 }) throw new DashException("a ref label is text of up to 60 characters");
            if (r.ContainsKey("color") && r.Str("color") is null) throw new DashException("a ref color is a CSS colour, e.g. \"#c0392b\"");
        }
    }

    [GeneratedRegex(@"\{\{\s*([a-zA-Z]+)\s*\(\s*([^)]*?)\s*\)\s*(?:\|\s*([a-zA-Z0-9]+)\s*)?\}\}")]
    private static partial Regex Live();

    /// <summary>Live values in text: {{fn(column) | format}} on the text's dataset.</summary>
    private void CheckLive(JsonObject w)
    {
        var found = Live().Matches(w.Str("text") ?? "");
        if (found.Count == 0) return;
        if (w.Text("dataset") is not { } ds)
            throw new DashException($"live values {Js.Show(found.Take(3).Select(m => $"{{{{{m.Groups[1].Value}({m.Groups[2].Value})}}}}"))} need the text's `dataset`");
        var cols = ColumnsOf(ds);
        string[] funcs = _tools.List("live_funcs"), formats = _tools.List("num_formats");
        foreach (Match m in found)
        {
            string fn = m.Groups[1].Value, col = m.Groups[2].Value, form = m.Groups[3].Value;
            if (form.Length > 0 && !formats.Contains(form.ToLowerInvariant()))
                throw new DashException($"live value format {Js.Show(form)} is not one of {Js.Show(formats)} (as the KPI format), e.g. {{{{mean(PHIE) | pct}}}}");
            if (!funcs.Contains(fn.ToLowerInvariant())) throw new DashException($"live value function {Js.Show(fn)} is not one of {Js.Show(funcs)}");
            if (col.Length > 0 && !cols.Has(col)) throw new DashException($"live value column {Js.Show(col)} is not in {Js.Show(ds)}; columns: {First(cols.Names)}");
            if (col.Length == 0 && !fn.Equals("count", StringComparison.OrdinalIgnoreCase)) throw new DashException($"{{{{{fn}()}}}} needs a column, e.g. {{{{{fn}({cols.Names[0]})}}}}");
        }
    }

    /// <summary>A data URI or web address as given; a file on disk becomes a data URI.</summary>
    private static string Image(string src)
    {
        if (src.StartsWith("data:image/", StringComparison.Ordinal) || src.StartsWith("http://", StringComparison.Ordinal) || src.StartsWith("https://", StringComparison.Ordinal)) return src;
        if (!File.Exists(src)) throw new DashException("image must be a data:image/... URI, an http(s) URL or a path to an image file");
        string mime = System.IO.Path.GetExtension(src).ToLowerInvariant() switch
        {
            ".png" => "image/png",
            ".jpg" or ".jpeg" => "image/jpeg",
            ".gif" => "image/gif",
            ".svg" => "image/svg+xml",
            ".webp" => "image/webp",
            _ => throw new DashException("image files: png, jpg, gif, svg or webp"),
        };
        if (new FileInfo(src).Length > 4 * 1024 * 1024) throw new DashException("image is over 4 MB");
        return $"data:{mime};base64,{Convert.ToBase64String(File.ReadAllBytes(src))}";
    }
}
