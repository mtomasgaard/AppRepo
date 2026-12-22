using System.Collections.Concurrent;
using DashAtlas.Import;

namespace DashAtlas;

/// <summary>Table files as datasets: CSV / TSV / TXT and Excel. A host adds other formats with <see cref="Register"/>.</summary>
public static class TableFile
{
    private static readonly ConcurrentDictionary<string, Func<string, IReadOnlyList<Column>>> Readers = new(StringComparer.OrdinalIgnoreCase)
    {
        [".csv"] = CsvTable.Read, [".tsv"] = CsvTable.Read, [".tab"] = CsvTable.Read, [".txt"] = CsvTable.Read,
        [".xlsx"] = XlsxTable.Read, [".xlsm"] = XlsxTable.Read,
    };

    /// <summary>Read files with this extension (".parquet") with a function of the host. Called from a worker thread.</summary>
    public static void Register(string extension, Func<string, IReadOnlyList<Column>> reader) => Readers[extension] = reader;

    public static IEnumerable<string> Extensions => Readers.Keys.Order();

    /// <summary>Numbers stay numbers, texts that read as dates in a column named like one become dates, the rest categories.</summary>
    public static Dataset Read(string path, string id, string name)
    {
        string full = Path.GetFullPath(path), file = Path.GetFileName(path), ext = Path.GetExtension(path);
        if (!File.Exists(full)) throw new DashException($"{path}: file not found");
        if (!Readers.TryGetValue(ext, out var read))
        {
            if (ext is ".parquet" or ".pq" or ".feather" or ".arrow" or ".ipc" or ".xls")
                throw new DashException($"{file}: this host reads {string.Join(", ", Extensions)}; export the table as CSV or Excel (.xlsx)");
            read = CsvTable.Read;
        }
        IReadOnlyList<Column> cols;
        try
        {
            cols = read(full);
        }
        catch (DashException e)
        {
            throw new DashException($"{file}: could not read ({e.Message})", e);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidDataException or System.Xml.XmlException or FormatException)
        {
            throw new DashException($"{file}: could not read ({e.Message})", e);
        }
        if (cols.Count == 0 || cols[0].Data!.Length == 0) throw new DashException($"{file}: no rows");
        return new Dataset(id, name, cols) { Description = $"Imported from {path}", Source = "import", Path = full };
    }
}
