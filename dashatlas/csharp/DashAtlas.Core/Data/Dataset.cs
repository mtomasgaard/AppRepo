using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>Reads the values of some columns of a dataset, in the order asked.</summary>
public delegate Task<IReadOnlyList<ColumnData>> ColumnLoader(IReadOnlyList<string> names, CancellationToken ct);

/// <summary>
/// A table (or a regular grid) the dashboard can bind: metadata, and values column by column. The object
/// does not change once made, so any thread can read it.
/// </summary>
/// <remarks>
/// On disk a dataset is a folder with dataset.json and one raw little-endian file per column, the same
/// format the Python engine writes (dashatlas/store.py).
/// A <c>grid</c> is a regular lattice: row <c>j * nx + i</c> is node (i, j) at <c>x0 + i * dx, y0 + j * dy</c>.
/// </remarks>
public sealed class Dataset
{
    public const string Format = "dashatlas-dataset/1";
    internal static readonly JsonSerializerOptions Indented = new() { WriteIndented = true, Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    private readonly Dictionary<string, Column> _index;
    private readonly ColumnLoader? _load;

    public Dataset(string id, string name, IReadOnlyList<Column> columns, ColumnLoader? load = null, int? rows = null)
    {
        Id = id;
        Name = string.IsNullOrEmpty(name) ? id : name;
        Columns = columns;
        _load = load;
        _index = new(columns.Count);
        foreach (var c in columns)
            if (!_index.TryAdd(c.Name, c)) throw new DashException($"dataset '{id}': two columns are called '{c.Name}'");
        var sizes = columns.Where(c => c.Data is not null).Select(c => c.Data!.Length).Distinct().ToArray();
        if (sizes.Length > 1) throw new DashException($"dataset '{id}': columns of different lengths ({string.Join(", ", sizes)})");
        if (rows is { } r && sizes.Length == 1 && sizes[0] != r) throw new DashException($"dataset '{id}': {sizes[0]} values for {r} rows");
        Rows = rows ?? (sizes.Length == 1 ? sizes[0] : 0);
        if (load is null && columns.Any(c => c.Data is null)) throw new DashException($"dataset '{id}': a column has neither values nor a loader");
    }

    public string Id { get; }
    public string Name { get; }
    public string Description { get; init; } = "";
    public int Rows { get; }
    public IReadOnlyList<Column> Columns { get; }
    /// <summary>For a grid: {nx, ny, x0, y0, dx, dy}.</summary>
    public JsonObject? Grid { get; init; }
    public bool IsGrid => Grid is not null;
    /// <summary>sample, import, or the id of the app it came from.</summary>
    public string Source { get; init; } = "import";
    /// <summary>The file of an imported dataset: dashboards record it and read it again.</summary>
    public string? Path { get; init; }

    public Column? Find(string name) => _index.GetValueOrDefault(name);

    public Column Column(string name) => Find(name) ?? throw new DashException($"dataset '{Id}' has no column '{name}'");

    /// <summary>The values of the named columns, in that order.</summary>
    public async Task<IReadOnlyList<ColumnData>> LoadAsync(IReadOnlyList<string> names, CancellationToken ct = default)
    {
        var cols = names.Select(Column).ToArray();
        var ask = cols.Where(c => c.Data is null).Select(c => c.Name).Distinct().ToArray();
        var got = new Dictionary<string, ColumnData>();
        if (ask.Length > 0)
        {
            var loaded = await _load!(ask, ct).ConfigureAwait(false);
            for (int i = 0; i < ask.Length; i++)
            {
                var c = _index[ask[i]];
                if (loaded[i].Length != Rows) throw new DashException($"dataset '{Id}': column '{c.Name}' has {loaded[i].Length} values, expected {Rows}");
                got[c.Name] = loaded[i];
            }
        }
        return cols.Select(c => c.Data ?? got[c.Name]).ToArray();
    }

    /// <summary>The same dataset with other identity (a source gives its datasets an id prefix, an import a free id).</summary>
    public Dataset With(string? id = null, string? name = null, string? source = null, string? path = null) =>
        new(id ?? Id, name ?? Name, Columns, _load, Rows)
        {
            Description = Description, Grid = (JsonObject?)Grid?.DeepClone(), Source = source ?? Source, Path = path ?? Path, Case = Case,
        };

    /// <summary>
    /// The category column whose every label holds a full set of rows (a simulation run). A tile that does not use it shows one
    /// label, so that runs are never added together by accident.
    /// </summary>
    public string? Case { get; init; }

    // ------------------------------------------------------------------ meta
    /// <summary>What the page and the agent see: no values.</summary>
    public JsonObject Meta()
    {
        var o = new JsonObject
        {
            ["id"] = Id, ["name"] = Name, ["description"] = Description, ["kind"] = IsGrid ? "grid" : "table",
            ["rows"] = Rows, ["grid"] = Grid?.DeepClone(), ["source"] = Source,
        };
        if (Source == "import" && Path is not null) o["path"] = Path;
        if (Case is not null) o["case"] = Case;
        var cols = new JsonArray();
        foreach (var c in Columns)
        {
            var m = new JsonObject { ["name"] = c.Name, ["kind"] = DashAtlas.Column.KindName(c.Kind), ["dtype"] = c.Dtype, ["unit"] = c.Unit };
            if (!string.IsNullOrEmpty(c.Title)) m["title"] = c.Title;
            if (c.Kind == ColumnKind.Cat) m["labels"] = new JsonArray((c.Labels ?? []).Select(l => (JsonNode?)JsonValue.Create(l)).ToArray());
            else
            {
                m["min"] = c.Min;
                m["max"] = c.Max;
                m["missing"] = c.Missing;
            }
            cols.Add(m);
        }
        o["columns"] = cols;
        return o;
    }

    /// <summary>A dataset from the metadata a sub-app sends (the shape <see cref="Meta"/> writes; dtype may be left out).</summary>
    public static Dataset FromMeta(JsonObject m, ColumnLoader load, string source)
    {
        string id = Str(m, "id") ?? throw new DashException("a dataset has no id");
        var cols = new List<Column>();
        foreach (var n in m["columns"] as JsonArray ?? throw new DashException($"dataset '{id}' has no columns"))
        {
            var c = n as JsonObject ?? throw new DashException($"dataset '{id}': a column is not an object");
            var kind = DashAtlas.Column.ParseKind(Str(c, "kind"));
            var labels = (c["labels"] as JsonArray)?.Select(l => l?.ToString() ?? "").ToArray();
            cols.Add(new Column
            {
                Name = Str(c, "name") ?? throw new DashException($"dataset '{id}': a column has no name"),
                Kind = kind,
                Dtype = Str(c, "dtype") ?? kind switch { ColumnKind.Num => "f4", ColumnKind.Date => "f8", _ => labels is { Length: >= 255 } ? "i2" : "u1" },
                Unit = Str(c, "unit"), Title = Str(c, "title"), Labels = kind == ColumnKind.Cat ? labels ?? [] : null,
                Min = Num(c, "min"), Max = Num(c, "max"), Missing = (int?)Num(c, "missing"),
            });
        }
        return new Dataset(id, Str(m, "name") ?? id, cols, load, (int)(Num(m, "rows") ?? 0))
        {
            Description = Str(m, "description") ?? "", Grid = m["grid"]?.DeepClone() as JsonObject, Source = source, Case = CaseOf(m, cols),
        };
    }

    private static string? CaseOf(JsonObject m, List<Column> cols) =>
        Str(m, "case") is not { } name ? null
        : cols.Any(c => c.Name == name && c.Kind == ColumnKind.Cat) ? name : throw new DashException($"dataset '{Str(m, "id")}': case '{name}' is not one of its category columns");

    // ------------------------------------------------------------------ disk
    /// <summary>Open a dataset folder. Column files are read when their values are asked for.</summary>
    public static Dataset ReadFolder(string folder)
    {
        JsonObject doc;
        try
        {
            doc = JsonNode.Parse(File.ReadAllText(System.IO.Path.Combine(folder, "dataset.json"))) as JsonObject ?? throw new JsonException("not an object");
        }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException)
        {
            throw new DashException($"{folder}: not a dataset ({e.Message})", e);
        }
        if (Str(doc, "format") != Format) throw new DashException($"{folder}: format '{Str(doc, "format")}', expected '{Format}'");
        int rows = (int)(Num(doc, "rows") ?? 0);
        var files = new Dictionary<string, (string File, string Dtype)>();

        ColumnData Read(string name)
        {
            var (file, dtype) = files[name];
            var data = ColumnData.OfBytes(dtype, File.ReadAllBytes(System.IO.Path.Combine(folder, file)));
            return data.Length == rows ? data : throw new DashException($"{folder}: column '{name}' has {data.Length} values, expected {rows}");
        }

        var cols = new List<Column>();
        foreach (var n in doc["columns"] as JsonArray ?? [])
        {
            var c = (JsonObject)n!;
            string name = Str(c, "name")!, dtype = Str(c, "dtype")!;
            string file = Str(c, "file")!;
            if (System.IO.Path.GetFileName(file) != file) throw new DashException($"{folder}: column '{name}' points outside the folder");
            files[name] = (file, dtype);
            var kind = DashAtlas.Column.ParseKind(Str(c, "kind"));
            double? lo = Num(c, "min"), hi = Num(c, "max"), miss = Num(c, "missing");
            if (kind != ColumnKind.Cat && miss is null)
            {
                var (a, b, m) = Read(name).Range(); // older folders have no ranges: read once, keep the numbers only
                (lo, hi, miss) = (a, b, m);
            }
            cols.Add(new Column
            {
                Name = name, Kind = kind, Dtype = dtype, Unit = Str(c, "unit"), Title = Str(c, "title"),
                Labels = kind == ColumnKind.Cat ? (c["labels"] as JsonArray ?? []).Select(l => l?.ToString() ?? "").ToArray() : null,
                Min = lo, Max = hi, Missing = (int?)miss,
            });
        }
        string id = Str(doc, "id") ?? System.IO.Path.GetFileName(folder);
        return new Dataset(id, Str(doc, "name") ?? id, cols, (names, ct) => Task.Run<IReadOnlyList<ColumnData>>(() => names.Select(Read).ToArray(), ct), rows)
        {
            Description = Str(doc, "description") ?? "", Grid = doc["grid"]?.DeepClone() as JsonObject, Source = Str(doc, "source") ?? "sample", Path = folder,
        };
    }

    /// <summary>Write the dataset as a folder both engines read.</summary>
    public async Task WriteFolderAsync(string folder, CancellationToken ct = default)
    {
        Directory.CreateDirectory(folder);
        var values = await LoadAsync(Columns.Select(c => c.Name).ToArray(), ct).ConfigureAwait(false);
        foreach (string old in Directory.EnumerateFiles(folder, "c*.bin")) File.Delete(old);
        var doc = Meta();
        doc.Remove("path");
        var o = new JsonObject { ["format"] = Format };
        foreach (var (k, v) in doc) o[k] = v?.DeepClone();
        var cols = (JsonArray)o["columns"]!;
        for (int i = 0; i < Columns.Count; i++)
        {
            string file = $"c{i:000}.bin";
            using (var f = File.Create(System.IO.Path.Combine(folder, file))) f.Write(values[i].Bytes);
            ((JsonObject)cols[i]!)["file"] = file;
        }
        await File.WriteAllTextAsync(System.IO.Path.Combine(folder, "dataset.json"), o.ToJsonString(Indented), ct).ConfigureAwait(false);
    }

    internal static string? Str(JsonObject o, string key) => o[key] is JsonValue v && v.TryGetValue(out string? s) ? s : null;

    internal static double? Num(JsonObject o, string key) =>
        o[key] is JsonValue v ? v.TryGetValue(out double d) ? d : v.TryGetValue(out int i) ? i : null : null;
}
