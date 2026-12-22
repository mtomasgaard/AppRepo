using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>What the canvas needs of the sub-apps: which there are, and what a project offers (without its values).</summary>
internal interface ICanvasSources
{
    /// <summary>[{id, name, description, available, samples: [{id, name}]}]</summary>
    Task<IReadOnlyList<JsonObject>> AppsAsync(CancellationToken ct);

    Task<AppListing> VisualsAsync(string app, string? sample, string? path, CancellationToken ct);

    /// <summary>A dataset with its values; a project that is not open yet is opened.</summary>
    Task<Dataset> DataAsync(string id, JsonObject? source, CancellationToken ct);
}

/// <summary>A project's datasets (as metadata) and ready-made visuals.</summary>
internal sealed record AppListing(JsonObject Source, IReadOnlyList<JsonObject> Metas, IReadOnlyList<JsonObject> Visuals);

/// <summary>
/// Validated operations on a dashboard document: the only way an assistant or a script changes a dashboard. Each one
/// checks its arguments against the plot catalogue and the datasets, so a wrong guess gets the valid choices back and the
/// document never holds a tile the page cannot draw. The same operations as dashatlas/ai/canvas.py.
/// </summary>
/// <remarks>
/// Made by <see cref="DashApi.CanvasForAsync"/>. Agents work in this order (see the op "find"): reuse a visual of an app,
/// else a library plot as a template, else a new plot from a spec. Not for use from several threads at once.
/// </remarks>
public sealed partial class Canvas
{
    private readonly AgentTools _tools;
    private readonly ICanvasSources _sources;
    private readonly Dictionary<string, JsonObject> _plots;
    private readonly List<string> _ids = [];
    private readonly Dictionary<string, JsonObject> _datasets = [];
    private readonly Dictionary<string, JsonObject> _origin = []; // dataset -> the source it comes from; a tile on it records the source
    private readonly int _cols, _maxH;

    internal Canvas(JsonObject? doc, AgentTools tools, IEnumerable<JsonObject> datasets, int page, ICanvasSources sources)
    {
        _tools = tools;
        _sources = sources;
        _plots = tools.Plots.ToDictionary(p => p.Str("id")!);
        foreach (var m in datasets) Know(m);
        (_cols, _maxH) = (tools.Tables.Obj("grid").Int("cols")!.Value, tools.Tables.Obj("grid").Int("max_h")!.Value);
        Doc = doc.CopyObj();
        Doc.TryAdd("format", "dashatlas/1");
        Doc.TryAdd("name", "Untitled dashboard");
        if (Doc.Arr("pages") is not { Count: > 0 }) Doc["pages"] = new JsonArray(NewPage("Page 1"));
        Doc.TryAdd("calc", new JsonArray());
        Doc.TryAdd("filters", new JsonArray());
        Page = Math.Clamp(page, 0, Pages.Count - 1);
    }

    /// <summary>The document as it is now.</summary>
    public JsonObject Doc { get; }

    /// <summary>The page operations act on when they name none.</summary>
    public int Page { get; private set; }

    /// <summary>What was done: {op, summary}, in order.</summary>
    public JsonArray Log { get; } = [];

    /// <summary>The operations, with their arguments.</summary>
    public IReadOnlyList<AgentTool> Tools => _tools.All;

    /// <summary>Makes ids of tiles and pages. Tests replace it.</summary>
    internal static Func<string, string> NewId { get; set; } = prefix =>
        prefix + string.Create(6, 0, (s, _) => { for (int i = 0; i < s.Length; i++) s[i] = "abcdefghijklmnopqrstuvwxyz0123456789"[Random.Shared.Next(36)]; });

    /// <summary>Run one operation. A refusal is a <see cref="DashException"/> that says what is valid.</summary>
    public async Task<JsonNode?> RunAsync(string op, JsonNode? args, CancellationToken ct = default)
    {
        _tools.Check(op, args, out var a);
        return op switch
        {
            "add_app_visual" => await AddAppVisual(a, ct).ConfigureAwait(false),
            "add_calculated_column" => AddCalculatedColumn(a),
            "add_custom_plot" => AddCustomPlot(a),
            "add_heading" => AddHeading(a),
            "add_page" => AddPage(a),
            "add_section" => AddSection(a),
            "add_widget" => AddWidget(a),
            "align_widgets" => AlignWidgets(a),
            "arrange" => Arrange(a),
            "clear_filters" => ClearFilters(a),
            "describe_dataset" => DescribeDataset(a),
            "describe_plot" => DescribePlot(a.Str("plot")!),
            "describe_widget" => DescribeWidget(a),
            "find" => await Find(a, ct).ConfigureAwait(false),
            "get_dashboard" => GetDashboard(),
            "list_app_sources" => await ListAppSources(ct).ConfigureAwait(false),
            "list_app_visuals" => await ListAppVisuals(a, ct).ConfigureAwait(false),
            "list_datasets" => ListDatasets(),
            "list_plots" => ListPlots(a),
            "move_widget" => MoveWidget(a),
            "order_widget" => OrderWidget(a),
            "peek" => await Peek(a, ct).ConfigureAwait(false),
            "remove_calculated_column" => RemoveCalculatedColumn(a),
            "remove_page" => RemovePage(a),
            "remove_widget" => RemoveWidget(a),
            "rename_page" => RenamePage(a),
            "resize_widget" => ResizeWidget(a),
            "set_category_color" => SetCategoryColor(a),
            "set_dashboard_info" => SetDashboardInfo(a),
            "set_filter" => SetFilter(a),
            "set_page_layout" => SetPageLayout(a),
            "set_theme" => SetTheme(a),
            "show_page" => ShowPage(a),
            "spec_help" => _tools.Tables.Obj("help")!["spec"].Copy(),
            "summary" => Summary(),
            "update_widget" => UpdateWidget(a),
            "validate" => Validate(),
            _ => throw new DashException($"{op} is not in this version of the Windows host"),
        };
    }

    /// <summary>Run one operation for a model: the result or the refusal, as JSON text.</summary>
    public async Task<AgentReply> CallAsync(string op, JsonNode? args, CancellationToken ct = default)
    {
        try
        {
            string s = Js.Json(await RunAsync(op, args, ct).ConfigureAwait(false));
            return new AgentReply(true, s.Length > 60_000 ? s[..60_000] : s);
        }
        catch (DashException e)
        {
            return new AgentReply(false, Js.Json(new JsonObject { ["error"] = e.Message }));
        }
    }

    // ================================================================ helpers
    private JsonArray Pages => (JsonArray)Doc["pages"]!;
    private JsonArray Filters => (JsonArray)Doc["filters"]!;
    private JsonArray Calc => (JsonArray)Doc["calc"]!;

    private static JsonArray Widgets(JsonObject page)
    {
        if (page.Arr("widgets") is { } w) return w;
        w = [];
        page["widgets"] = w;
        return w;
    }

    private static JsonObject NewPage(string name) => new() { ["id"] = NewId("p"), ["name"] = name, ["widgets"] = new JsonArray() };

    private void Note(string op, string summary) => Log.Add((JsonNode)new JsonObject { ["op"] = op, ["summary"] = summary });

    private JsonObject PageOf(JsonNode? page)
    {
        if (page is null) return (JsonObject)Pages[Page]!;
        string t = page.IsText() ? page.GetValue<string>() : page.ToJsonString();
        if (!int.TryParse(t, out int i))
            return Pages.OfType<JsonObject>().FirstOrDefault(p => string.Equals(p.Str("name"), t, StringComparison.OrdinalIgnoreCase) || p.Str("id") == t) ??
                throw new DashException($"no page {Js.Show(t)}; pages: {Js.Show(Pages.OfType<JsonObject>().Select(p => p.Str("name")))}");
        if (i < 0 || i >= Pages.Count) throw new DashException($"page index {i} out of range 0..{Pages.Count - 1}");
        return (JsonObject)Pages[i]!;
    }

    private (JsonObject Page, JsonObject Widget) FindWidget(string? id)
    {
        foreach (var p in Pages.OfType<JsonObject>())
            foreach (var w in Widgets(p).OfType<JsonObject>())
                if (w.Str("id") == id) return (p, w);
        throw new DashException($"no widget {Js.Show(id)}; on this page: {Js.Show(Widgets(PageOf(null)).OfType<JsonObject>().Select(w => $"{w.Str("id")} ({Label(w)})"))}");
    }

    private static string Label(JsonObject w) => w.Text("title") ?? w.Text("plot") ?? w.Str("kind") ?? "";

    private void Know(JsonObject meta)
    {
        string id = meta.Str("id")!;
        if (!_datasets.ContainsKey(id)) _ids.Add(id);
        _datasets[id] = meta;
        _columns.Remove(id);
    }

    /// <summary>Make a source's datasets bindable. A tile on one adds the source to the dashboard.</summary>
    internal void Know(AppListing listing)
    {
        foreach (var m in listing.Metas)
        {
            Know(m);
            _origin[m.Str("id")!] = listing.Source;
        }
    }

    private JsonObject DatasetOf(string? id) => id is not null && _datasets.TryGetValue(id, out var m) ? m :
        throw new DashException($"no dataset {Js.Show(id ?? "")}; datasets: {Js.Show(_ids.Order(StringComparer.Ordinal))}");

    /// <summary>The columns of a dataset by name, in order; calculated ones included.</summary>
    private sealed class ColumnSet
    {
        public List<string> Names { get; } = [];
        private readonly Dictionary<string, JsonObject> _by = [];
        public JsonObject? this[string? name] => name is not null && _by.TryGetValue(name, out var c) ? c : null;
        public bool Has(string? name) => this[name] is not null;
        public string? Kind(string? name) => this[name].Str("kind");
        public string[] Labels(string? name) => this[name]?["labels"].Names() ?? [];
        public IEnumerable<string> OfKind(string kind) => Names.Where(n => Fits(kind, Kind(n)));
        public bool Add(string name, JsonObject c)
        {
            if (!_by.TryAdd(name, c)) return false;
            Names.Add(name);
            return true;
        }
    }

    private readonly Dictionary<string, ColumnSet> _columns = []; // forgotten when the dataset or a calculated column changes

    private ColumnSet ColumnsOf(string? ds)
    {
        var meta = DatasetOf(ds);
        if (_columns.TryGetValue(ds!, out var known)) return known;
        var set = new ColumnSet();
        foreach (var c in meta.Objs("columns")) set.Add(c.Str("name")!, c);
        foreach (var c in Calc.OfType<JsonObject>().Where(c => c.Str("dataset") == ds && !set.Has(c.Str("name"))))
        {
            var (kind, labels) = Expression.Kind(c.Str("expr") ?? "", n => set[n]);
            var col = new JsonObject { ["name"] = c.Str("name"), ["kind"] = kind, ["expr"] = c.Str("expr") };
            if (labels.Count > 0) col["labels"] = Js.List(labels);
            col["calculated"] = true;
            set.Add(c.Str("name")!, col);
        }
        return _columns[ds!] = set;
    }

    internal static bool Fits(string role, string? column) => column is not null && (role == "any" || (role == "numdate" ? column is "num" or "date" : role == column));

    private static string First(IEnumerable<string?> s, int n = 40) => Js.Show(s.Take(n));

    private JsonObject? PlotOf(JsonObject w) => w.Str("plot") is { } p ? _plots.GetValueOrDefault(p) : null;

    /// <summary>Where a dataset comes from: an app source (app / project), else the engine's own data.</summary>
    private string FieldOf(string? ds) => ds is not null && _origin.TryGetValue(ds, out var s) ? $"{s.Str("app")}/{s.Text("sample") ?? s.Str("path")}" : "engine";

    private static (string?, string?, string?) Key(JsonObject s) => (s.Str("app"), s.Str("sample"), s.Str("path"));

    private void UseSource(string? ds)
    {
        if (ds is null || !_origin.TryGetValue(ds, out var src)) return;
        if (Doc.Arr("sources") is not { } list) Doc["sources"] = list = [];
        if (!list.OfType<JsonObject>().Any(s => Key(s) == Key(src))) list.Add(src.DeepClone());
    }

    private void UseSources(JsonObject w)
    {
        UseSource(w.Str("dataset"));
        UseSource(w.Str("dataset2"));
    }

    // ================================================================ checks of a tile
    private IReadOnlyList<JsonObject> Roles(string kind, JsonObject? plot, bool second) =>
        kind == "plot" ? [.. (second ? plot.Obj("second") : plot).Objs("roles")] : [.. _tools.Tables.Obj("widget_roles").Objs(kind)];

    private IReadOnlyList<JsonObject> OptionsOf(string kind, JsonObject? plot) =>
        kind == "plot" ? [.. plot.Objs("options")] : [.. _tools.Tables.Obj("widget_options").Objs(kind)];

    /// <summary>Column names per role, checked. A role set to nothing comes back as null: an update takes it away.</summary>
    private JsonObject CheckBind(string kind, JsonObject? plot, string? ds, JsonObject? bind, bool second = false, bool partial = false)
    {
        var roles = Roles(kind, plot, second);
        var cols = ColumnsOf(ds);
        var o = new JsonObject();
        foreach (var (key, val) in bind ?? [])
        {
            var r = roles.FirstOrDefault(x => x.Str("key") == key) ??
                throw new DashException($"{(second ? "second dataset " : "")}role {Js.Show(key)} is not one of {Js.Show(roles.Select(x => x.Str("key")))}");
            if (val.IsBlank())
            {
                o[key] = null;
                continue;
            }
            string need = r.Str("kind")!;
            var names = val as JsonArray ?? new JsonArray(val.Copy());
            foreach (var n in names)
            {
                if (!n.IsText() || !cols.Has(n!.GetValue<string>()))
                    throw new DashException($"dataset {Js.Show(ds)} has no column {Js.Show(n)} for role {Js.Show(key)}; {need} columns: {First(cols.OfKind(need), 30)}");
                string name = n!.GetValue<string>();
                if (!Fits(need, cols.Kind(name)))
                    throw new DashException($"column {Js.Show(name)} is {cols.Kind(name)}, role {Js.Show(key)} needs {need}; candidates: {First(cols.OfKind(need), 30)}");
            }
            if (r.Is("multi")) o[key] = names.Copy();
            else if (names.Count > 1) throw new DashException($"role {Js.Show(key)} takes one column, got {Js.Show(names)}");
            else o[key] = names[0].Copy();
        }
        if (!partial)
        {
            var missing = roles.Where(r => r.Is("required") && o[r.Str("key")!] is null).ToArray();
            if (missing.Length > 0)
                throw new DashException($"missing required role(s) {Js.Show(missing.Select(r => r.Str("key")))}; candidates: " +
                    $"{{{string.Join(", ", missing.Select(r => $"{Js.Show(r.Str("key"))}: {First(cols.OfKind(r.Str("kind")!), 12)}"))}}}");
        }
        return o;
    }

    /// <summary>Option values, checked. One set to null comes back as null: back to the default.</summary>
    private JsonObject CheckOptions(string kind, JsonObject? plot, JsonObject? options)
    {
        var defs = OptionsOf(kind, plot);
        var o = new JsonObject();
        foreach (var (k, v) in options ?? [])
        {
            var d = defs.FirstOrDefault(x => x.Str("key") == k) ??
                throw new DashException($"option {Js.Show(k)} is not one of {(defs.Count > 0 ? Js.Show(defs.Select(x => x.Str("key"))) : "none")}");
            if (v is null)
            {
                o[k] = null;
                continue;
            }
            switch (d.Str("type") ?? "select")
            {
                case "bool":
                    o[k] = (v.IsText() ? v.GetValue<string>() : v.ToJsonString()).ToLowerInvariant() is "1" or "true" or "yes" or "on";
                    break;
                case "number":
                    double n = v.Num() ?? (v.IsText() && double.TryParse(v.GetValue<string>(), System.Globalization.CultureInfo.InvariantCulture, out double p) ? p :
                        throw new DashException($"option {Js.Show(k)} takes a number"));
                    if (n < d.Num("min") || n > d.Num("max")) throw new DashException($"option {Js.Show(k)} must be in {Js.Show(d["min"])}..{Js.Show(d["max"])}");
                    o[k] = Js.Number(n);
                    break;
                case "json":
                    try { o[k] = v.IsText() ? JsonNode.Parse(v.GetValue<string>()) : v.DeepClone(); }
                    catch (System.Text.Json.JsonException e) { throw new DashException($"option {Js.Show(k)} takes JSON: {e.Message}"); }
                    break;
                case "select":
                    string[] choices = d["choices"].Names();
                    if (choices.Length > 0 && !choices.Contains(Js.Plainly(v))) throw new DashException($"option {Js.Show(k)} must be one of {Js.Show(choices)}");
                    o[k] = Js.Plainly(v);
                    break;
                default:
                    o[k] = v is JsonArray list ? string.Join(", ", list.Select(Js.Plainly)) : Js.Plainly(v); // highlight may come as a list
                    break;
            }
        }
        return o;
    }
}
