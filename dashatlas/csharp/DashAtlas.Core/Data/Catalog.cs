using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>The datasets the dashboard knows, by id, in the order they were added. Safe from any thread.</summary>
public sealed partial class Catalog
{
    private readonly object _gate = new();
    private readonly List<Dataset> _sets = [];

    public IReadOnlyList<Dataset> All { get { lock (_gate) return _sets.ToArray(); } }

    public Dataset? Find(string id) { lock (_gate) return _sets.Find(d => d.Id == id); }

    public Dataset Get(string id) => Find(id) ?? throw new DashException($"no dataset '{id}'");

    /// <summary>Add a dataset, in place of the one with its id if there is one.</summary>
    public Dataset Put(Dataset ds)
    {
        lock (_gate)
        {
            int i = _sets.FindIndex(d => d.Id == ds.Id);
            if (i >= 0) _sets[i] = ds;
            else _sets.Add(ds);
            return ds;
        }
    }

    /// <summary>Add a dataset under a free id: the one it has, or that with _2, _3 …</summary>
    public Dataset Add(Dataset ds)
    {
        lock (_gate)
        {
            string id = ds.Id;
            for (int k = 2; _sets.Exists(d => d.Id == id); k++) id = $"{ds.Id}_{k}";
            if (id != ds.Id) ds = ds.With(id: id);
            _sets.Add(ds);
            return ds;
        }
    }

    public void Remove(string id) { lock (_gate) _sets.RemoveAll(d => d.Id == id); }

    /// <summary>Every dataset folder inside <paramref name="folder"/>, by name.</summary>
    public void LoadFolder(string folder)
    {
        if (!Directory.Exists(folder)) return;
        foreach (string d in Directory.EnumerateDirectories(folder).Order(StringComparer.Ordinal))
            if (File.Exists(Path.Combine(d, "dataset.json"))) Put(Dataset.ReadFolder(d));
    }

    [GeneratedRegex("[^a-z0-9]+")]
    private static partial Regex NotId();

    internal static string Slug(string text, string or = "dataset", char sep = '_')
    {
        string s = NotId().Replace(text.ToLowerInvariant(), sep.ToString()).Trim(sep);
        return s.Length == 0 ? or : s;
    }
}
