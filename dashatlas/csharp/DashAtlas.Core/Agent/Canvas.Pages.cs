using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>What the dashboard holds besides tiles: pages, filters, calculated columns, colours. And reading it.</summary>
public sealed partial class Canvas
{
    // ================================================================ reading
    private JsonNode ListDatasets() => Js.List(_ids.Select(id =>
    {
        var m = _datasets[id];
        var cols = ColumnsOf(id);
        return (JsonNode?)new JsonObject
        {
            ["id"] = id, ["name"] = m["name"].Copy(), ["rows"] = m["rows"].Copy(), ["kind"] = m["kind"].Copy(), ["description"] = Cut(m.Str("description") ?? "", 160),
            ["columns"] = Js.List(cols.Names.Select(n => $"{n} ({cols.Kind(n)}{(cols[n].Text("unit") is { } u ? $", {u}" : "")})")),
        };
    }));

    private JsonNode DescribeDataset(JsonObject a)
    {
        string id = a.Str("dataset")!;
        var m = DatasetOf(id);
        var cols = ColumnsOf(id);
        var about = new JsonObject
        {
            ["id"] = id, ["name"] = m["name"].Copy(), ["rows"] = m["rows"].Copy(), ["kind"] = m["kind"].Copy(), ["grid"] = m["grid"].Copy(), ["description"] = m["description"].Copy(),
            ["columns"] = Js.List(cols.Names.Select(n =>
            {
                var o = new JsonObject { ["name"] = n, ["kind"] = cols.Kind(n) };
                foreach (string k in new[] { "title", "unit", "min", "max", "expr" }) if (cols[n]![k] is { } v) o[k] = v.DeepClone();
                string[] labels = cols.Labels(n);
                if (labels.Length > 0) o["labels"] = Js.List(labels.Length > 30 ? [.. labels.Take(30), "…"] : labels);
                return (JsonNode?)o;
            })),
        };
        if (m.Str("case") is { } c && cols.Labels(c) is { Length: > 1 } cases)
            about["case"] = $"every label of {Js.Show(c)} holds a full set of rows: a tile that does not use it shows {Js.Show(cases[0])} only";
        return about;
    }

    private JsonNode ListPlots(JsonObject a)
    {
        static string Say(IEnumerable<JsonObject> roles) => string.Join(", ", roles.Select(r => $"{r.Str("key")}:{r.Str("kind")}{(r.Is("required") ? "*" : "")}{(r.Is("multi") ? "[]" : "")}"));
        return Js.List(_tools.Plots.Where(p => a.Text("group") is not { } g || p.Str("group") == g).Select(p =>
        {
            var o = new JsonObject { ["id"] = p.Str("id"), ["name"] = p.Str("name"), ["group"] = p.Str("group"), ["blurb"] = p.Str("blurb"), ["roles"] = Say(p.Objs("roles")) };
            if (p.Obj("second") is { } s) o["second"] = $"{s.Str("label")}: {Say(s.Objs("roles"))}";
            return (JsonNode?)o;
        }));
    }

    /// <summary>A library plot, or a kind of tile, with its roles and options.</summary>
    private JsonNode DescribePlot(string plot)
    {
        if (_plots.TryGetValue(plot, out var p))
        {
            var o = p.CopyObj();
            if (p.Objs("options").Any(x => x.Str("key") is "highlight" or "refs")) o["help"] = Help("look");
            return o;
        }
        string[] kinds = [.. _tools.List("kinds").Where(k => k != "plot")];
        if (!kinds.Contains(plot)) throw new DashException($"no plot {Js.Show(plot)}; plots: {Js.Show(_plots.Keys.Order(StringComparer.Ordinal))}; tile kinds: {Js.Show(kinds)}");
        var t = new JsonObject
        {
            ["kind"] = plot, ["roles"] = Js.List(Roles(plot, null, false)), ["options"] = Js.List(OptionsOf(plot, null)), ["size"] = _tools.Tables.Obj("grid").Obj("size")![plot].Copy(),
        };
        if (plot is "kpi" or "table" or "text") t["help"] = Help(plot);
        return t;
    }

    private JsonNode DescribeWidget(JsonObject a)
    {
        var (page, w) = FindWidget(a.Str("id"));
        var o = Js.Merge(new JsonObject { ["page"] = Pages.IndexOf(page) }, w);
        if (w.Text("image") is { } image && image.StartsWith("data:", StringComparison.Ordinal)) o["image"] = Cut(image, 40) + "…";
        if (w.Str("kind") == "plot")
        {
            if (PlotOf(w) is not { } p) return o;
            (o["plot_roles"], o["plot_options"]) = (p["roles"].Copy(), Js.List(p.Objs("options")));
            return o;
        }
        var k = (JsonObject)DescribePlot(w.Str("kind")!);
        (o["kind_roles"], o["kind_options"]) = (k["roles"].Copy(), k["options"].Copy());
        return o;
    }

    private JsonNode GetDashboard() => new JsonObject
    {
        ["name"] = Doc["name"].Copy(), ["description"] = Doc.Str("description") ?? "", ["palette"] = Doc.Str("palette") ?? "basin", ["domain_colors"] = Doc.Bool("semantic") != false,
        ["colors"] = Doc.Obj("colors").CopyObj(), ["current_page"] = Page,
        ["pages"] = Js.List(Pages.OfType<JsonObject>().Select((p, i) => (JsonNode?)new JsonObject
        {
            ["index"] = i, ["name"] = p.Str("name"), ["layout"] = p.Str("layout") ?? "free", ["fit"] = p.Is("fit"),
            ["rows"] = Boxes(p).Select(b => b.Y + b.H).DefaultIfEmpty(0).Max(), ["widgets"] = Js.List(Widgets(p).OfType<JsonObject>().Select(w => (JsonNode?)Brief(w))),
        })),
        ["sources"] = Doc.Arr("sources")?.DeepClone() ?? new JsonArray(), ["calc"] = Calc.DeepClone(), ["filters"] = Filters.DeepClone(),
    };

    /// <summary>The dashboard in a few lines of text: what an assistant is told before each request.</summary>
    public string Summary()
    {
        var lines = new List<string>
        {
            $"Dashboard {Js.Show(Doc.Str("name"))}, theme {Doc.Str("palette") ?? "basin"}, page {Page} of {Pages.Count}: " +
                string.Join(", ", Pages.OfType<JsonObject>().Select((p, i) => $"[{i}] {p.Str("name")}")),
        };
        lines.AddRange(Boxes(PageOf(null)).Select(b => $"- {b.Id} {b.Tile.Text("plot") ?? b.Tile.Str("kind")} {Js.Show(b.Tile.Str("title") ?? "")} on {b.Tile.Text("dataset") ?? "-"} at x{b.X} y{b.Y} {b.W}x{b.H}"));
        if (Filters.Count > 0) lines.Add("filters: " + Js.Json(Filters));
        return string.Join("\n", lines);
    }

    // ================================================================ pages
    private JsonNode AddPage(JsonObject a)
    {
        string name = a.Str("name")!;
        var page = NewPage(name.Length > 0 ? name : $"Page {Pages.Count + 1}");
        Pages.Add((JsonNode)page);
        Page = Pages.Count - 1;
        Note("add_page", $"added page {Js.Show(name)}");
        return new JsonObject { ["index"] = Page, ["name"] = page.Str("name") };
    }

    private JsonNode RenamePage(JsonObject a)
    {
        string name = a.Str("name")!;
        PageOf(a["page"])["name"] = name;
        Note("rename_page", $"renamed page to {Js.Show(name)}");
        return new JsonObject { ["name"] = name };
    }

    private JsonNode RemovePage(JsonObject a)
    {
        if (Pages.Count < 2) throw new DashException("a dashboard keeps at least one page");
        var p = PageOf(a["page"]);
        Pages.Remove(p);
        Page = Math.Min(Page, Pages.Count - 1);
        Note("remove_page", $"removed page {Js.Show(p.Str("name"))}");
        return new JsonObject { ["removed"] = p.Str("name") };
    }

    private JsonNode ShowPage(JsonObject a)
    {
        var p = PageOf(a["page"]);
        Page = Pages.IndexOf(p);
        Note("show_page", $"showing {Js.Show(p.Str("name"))}");
        return new JsonObject { ["index"] = Page, ["name"] = p.Str("name") };
    }

    // ================================================================ data
    private JsonObject AnyColumn(string column) =>
        _ids.Select(id => ColumnsOf(id)[column]).FirstOrDefault(c => c is not null) ?? throw new DashException($"no dataset has a column {Js.Show(column)}");

    private JsonNode SetFilter(JsonObject a)
    {
        string column = a.Str("column")!;
        var c = AnyColumn(column);
        string? kind = c.Str("kind");
        JsonObject f;
        if (kind == "cat")
        {
            string[] values = a["values"].Names();
            if (values.Length == 0) throw new DashException($"{Js.Show(column)} is a category: give `values` from {First(c["labels"].Names(), 30)}");
            var labels = _ids.SelectMany(id => ColumnsOf(id).Labels(column)).ToHashSet();
            string[] bad = [.. values.Where(v => labels.Count > 0 && !labels.Contains(v))];
            if (bad.Length > 0) throw new DashException($"{Js.Show(column)} has no label(s) {Js.Show(bad)}; labels: {First(labels.OrderBy(x => x, NaturalOrder.Instance))}");
            f = new JsonObject { ["col"] = column, ["kind"] = "set", ["values"] = Js.List(values) };
        }
        else
        {
            if (a["min"] is null && a["max"] is null) throw new DashException($"{Js.Show(column)} is {kind}: give `min` and / or `max`");
            f = new JsonObject { ["col"] = column, ["kind"] = "range", ["min"] = a.Num("min") ?? c.Num("min") ?? -1e300, ["max"] = a.Num("max") ?? c.Num("max") ?? 1e300 };
        }
        Doc["filters"] = Js.List(Filters.Where(x => (x as JsonObject).Str("col") != column).Append(f));
        Note("set_filter", $"filter on {column}");
        return f.DeepClone();
    }

    private JsonNode ClearFilters(JsonObject a)
    {
        int before = Filters.Count;
        Doc["filters"] = Js.List(Filters.Where(f => a.Text("column") is { } c && (f as JsonObject).Str("col") != c));
        Note("clear_filters", $"cleared {before - Filters.Count} filter(s)");
        return new JsonObject { ["filters"] = Filters.DeepClone() };
    }

    [GeneratedRegex("^[A-Za-z_][A-Za-z0-9_]*$")]
    private static partial Regex Identifier();

    private static bool SameCalc(JsonNode? c, string ds, string name) => c is JsonObject o && o.Str("dataset") == ds && o.Str("name") == name;

    private JsonNode AddCalculatedColumn(JsonObject a)
    {
        string ds = a.Str("dataset")!, name = a.Str("name")!, expr = a.Str("expression")!;
        var cols = ColumnsOf(ds);
        if (!Identifier().IsMatch(name)) throw new DashException("name must be an identifier (letters, digits, underscore)");
        string[] missing = [.. Expression.Columns(expr, _tools.List("expr_words")).Where(r => !cols.Has(r) || r == name).Order(StringComparer.Ordinal)];
        if (missing.Length > 0) throw new DashException($"unknown column(s) {Js.Show(missing)} in {Js.Show(ds)}; columns: {First(cols.Names)}");
        var c = new JsonObject { ["dataset"] = ds, ["name"] = name, ["expr"] = expr };
        Doc["calc"] = Js.List(Calc.Where(x => !SameCalc(x, ds, name)).Append(c));
        _columns.Remove(ds);
        Note("add_calculated_column", $"calculated {ds}.{name}");
        return c.DeepClone();
    }

    private JsonNode RemoveCalculatedColumn(JsonObject a)
    {
        string ds = a.Str("dataset")!, name = a.Str("name")!;
        int before = Calc.Count;
        Doc["calc"] = Js.List(Calc.Where(x => !SameCalc(x, ds, name)));
        _columns.Remove(ds);
        if (Calc.Count == before) throw new DashException($"no calculated column {ds}.{name}");
        Note("remove_calculated_column", $"removed {ds}.{name}");
        return new JsonObject { ["removed"] = $"{ds}.{name}" };
    }

    // ================================================================ looks
    private JsonNode SetTheme(JsonObject a)
    {
        string? palette = a.Str("palette");
        bool? domain = a.Bool("domain_colors");
        if (palette is null && domain is null) throw new DashException("give palette and/or domain_colors");
        if (palette is not null)
        {
            if (!_tools.List("palettes").Contains(palette)) throw new DashException($"palette must be one of {Js.Show(_tools.List("palettes"))}");
            Doc.Put("palette", palette, palette != "basin");
        }
        if (domain is { } on) Doc.Put("semantic", false, !on);
        var now = new JsonObject { ["palette"] = Doc.Str("palette") ?? "basin", ["domain_colors"] = Doc.Bool("semantic") != false };
        Note("set_theme", $"theme {now.Str("palette")}, domain colours {(now.Is("domain_colors") ? "on" : "off")}");
        return now;
    }

    private JsonNode SetCategoryColor(JsonObject a)
    {
        string column = a.Str("column")!, label = a.Str("label")!;
        string? color = a.Str("color");
        if (AnyColumn(column).Str("kind") != "cat") throw new DashException($"{Js.Show(column)} is not a category column");
        if (color is not null && !_tools.List("hues").Contains(color) && !Hex().IsMatch(color))
            throw new DashException($"color must be one of {Js.Show(_tools.List("hues"))}, a #rrggbb hex, or null for automatic");
        var all = Doc.Obj("colors").CopyObj();
        var of = all.Obj(column).CopyObj();
        of.Put(label, color, color is not null);
        all.Put(column, of, of.Count > 0);
        Doc.Put("colors", all, all.Count > 0);
        Note("set_category_color", $"{column}={label} -> {color ?? "auto"}");
        return new JsonObject { ["column"] = column, ["label"] = label, ["color"] = color };
    }

    private JsonNode SetDashboardInfo(JsonObject a)
    {
        if (a.Text("name") is { } name) Doc["name"] = name;
        if (a.Str("description") is { } d) Doc["description"] = d;
        Note("set_dashboard_info", a.Text("name") is not null ? "renamed" : "described");
        return new JsonObject { ["name"] = Doc["name"].Copy(), ["description"] = Doc.Str("description") ?? "" };
    }

    // ================================================================ checks
    /// <summary>Problems the page would show, and notes on things that may be intended.</summary>
    private JsonNode Validate()
    {
        List<string> issues = [], notes = [];
        int i = 0;
        foreach (var page in Pages.OfType<JsonObject>())
        {
            var boxes = Boxes(page);
            foreach (var b in boxes)
            {
                string at = $"page {i} {b.Id} ({Label(b.Tile)})";
                try { ValidateTile(b.Tile.CopyObj()); }
                catch (DashException e) { issues.Add($"{at}: {e.Message}"); }
                if (b.X < 0 || b.X + b.W > _cols) issues.Add($"{at}: outside the {_cols} columns");
            }
            string[] mixed = [.. boxes.SelectMany(b => new[] { b.Tile.Text("dataset"), b.Tile.Text("dataset2") }).OfType<string>().Select(FieldOf).Distinct().Order(StringComparer.Ordinal)];
            if (mixed.Length > 1) notes.Add($"page {i} shows data from {mixed.Length} sources ({string.Join(", ", mixed)}): one field per page, unless the comparison is the point");
            if (page.Str("layout") != "layered")
            {
                var solid = boxes.Where(b => !b.IsSection).ToArray();
                for (int m = 0; m < solid.Length; m++)
                    for (int n = m + 1; n < solid.Length; n++)
                        if (solid[m].Hits(solid[n])) issues.Add($"page {i}: {solid[m].Id} and {solid[n].Id} overlap");
            }
            i++;
        }
        var o = new JsonObject { ["ok"] = issues.Count == 0, ["issues"] = Js.List(issues) };
        if (notes.Count > 0) o["notes"] = Js.List(notes);
        return o;
    }

    private void ValidateTile(JsonObject w)
    {
        string kind = w.Str("kind") ?? "", ds = w.Str("dataset") ?? "";
        if (kind == "plot" && w.Str("plot") == "custom") CheckSpec(ds, w.Obj("opts")?["spec"]);
        else if (kind == "plot") CheckBind(kind, _plots.GetValueOrDefault(w.Str("plot") ?? "") ?? throw NoPlot(w.Str("plot") ?? ""), ds, w.Obj("bind"));
        else if (kind is "kpi" or "table" or "filter" or "crosstab") CheckBind(kind, null, ds, w.Obj("bind"), partial: kind != "crosstab");
        else if (kind == "text") CheckLive(w);
        if (!w["where"].IsBlank()) CheckWhere(w, w["where"]);
        if (kind == "kpi") CheckKpi(w);
        if (kind == "table") CheckTable(w);
    }

    private DashException NoPlot(string plot) => new($"no plot {Js.Show(plot)}; plots: {Js.Show(_plots.Keys.Order(StringComparer.Ordinal))}");
}
