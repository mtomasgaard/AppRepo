using System.Globalization;
using System.IO.Compression;
using System.Text;
using System.Xml;

namespace DashAtlas.Import;

/// <summary>The first sheet of an Excel workbook (.xlsx, .xlsm): row 1 holds the names. Read from the zip directly,
/// so neither Excel nor a package is needed.</summary>
internal static class XlsxTable
{
    private const string RelNs = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";

    private readonly record struct Cell(string? Text, double Number, bool IsDate)
    {
        public bool Empty => Text is null && double.IsNaN(Number);
    }

    public static IReadOnlyList<Column> Read(string path)
    {
        using var zip = ZipFile.OpenRead(path);
        var (sheet, d1904) = FirstSheet(zip);
        var strings = Strings(zip);
        var dates = DateStyles(zip);
        var rows = Rows(zip, sheet, strings, dates, d1904);
        if (rows.Count == 0) throw new DashException("no columns to read");
        var head = rows[0];
        int n = head.Count;
        while (n > 0 && head[n - 1].Empty) n--;
        string[] names = TextColumn.Names(head.Take(n).Select(Show).ToArray());
        rows.RemoveAt(0);
        rows.RemoveAll(r => r.TrueForAll(c => c.Empty));
        var cols = new Column[n];
        for (int k = 0; k < n; k++) cols[k] = Typed(names[k], rows.Select(r => k < r.Count ? r[k] : new Cell(null, double.NaN, false)).ToArray());
        return cols;
    }

    private static string Show(Cell c) => c.Text ?? (double.IsNaN(c.Number) ? "" :
        c.IsDate ? DateTime.UnixEpoch.AddMilliseconds(c.Number).ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture)
                 : c.Number.ToString("R", CultureInfo.InvariantCulture));

    private static Column Typed(string name, Cell[] cells)
    {
        if (Array.TrueForAll(cells, c => c.Text is null))
        {
            var v = cells.Select(c => c.Number).ToArray();
            var full = cells.Where(c => !c.Empty).ToArray();
            if (full.Length > 0 && Array.TrueForAll(full, c => c.IsDate)) return Column.Date(name, v);
            if (Array.TrueForAll(full, c => !c.IsDate)) return Column.Num(name, v);
        }
        var numbers = new TextColumn(true, (byte)'.', cells.Length);
        foreach (var c in cells) numbers.Add(Encoding.UTF8.GetBytes(Show(c)));
        var texts = new TextColumn(false, (byte)'.', cells.Length);
        foreach (var c in cells) texts.Add(Encoding.UTF8.GetBytes(Show(c)));
        return texts.Finish(name) ?? numbers.Finish(name) ?? throw new DashException($"column '{name}' could not be read");
    }

    private static XmlReader Open(ZipArchive zip, string name) =>
        XmlReader.Create((zip.GetEntry(name) ?? throw new DashException($"not an Excel workbook ({name} is missing)")).Open(), new XmlReaderSettings { IgnoreWhitespace = false, DtdProcessing = DtdProcessing.Prohibit });

    private static (string Path, bool D1904) FirstSheet(ZipArchive zip)
    {
        string? id = null;
        bool d1904 = false;
        using (var x = Open(zip, "xl/workbook.xml"))
            while (x.Read())
            {
                if (x.NodeType != XmlNodeType.Element) continue;
                if (x.LocalName == "workbookPr") d1904 = x.GetAttribute("date1904") is "1" or "true";
                if (x.LocalName == "sheet") { id = x.GetAttribute("id", RelNs); break; }
            }
        using (var x = Open(zip, "xl/_rels/workbook.xml.rels"))
            while (x.Read())
                if (x.NodeType == XmlNodeType.Element && x.LocalName == "Relationship" && x.GetAttribute("Id") == id)
                {
                    string t = x.GetAttribute("Target") ?? "";
                    return (t.StartsWith('/') ? t[1..] : "xl/" + t, d1904);
                }
        throw new DashException("the workbook has no sheet");
    }

    private static List<string> Strings(ZipArchive zip)
    {
        var o = new List<string>();
        if (zip.GetEntry("xl/sharedStrings.xml") is null) return o;
        using var x = Open(zip, "xl/sharedStrings.xml");
        var b = new StringBuilder();
        bool phonetic = false;
        while (x.Read())
        {
            if (x.NodeType == XmlNodeType.Element && x.LocalName == "si") { b.Clear(); if (x.IsEmptyElement) o.Add(""); }
            else if (x.LocalName == "rPh") phonetic = x.NodeType == XmlNodeType.Element && !x.IsEmptyElement;
            else if (x.NodeType is XmlNodeType.Text or XmlNodeType.SignificantWhitespace or XmlNodeType.Whitespace && !phonetic) b.Append(x.Value);
            else if (x.NodeType == XmlNodeType.EndElement && x.LocalName == "si") o.Add(b.ToString());
        }
        return o;
    }

    /// <summary>Which cell styles show a number as a date.</summary>
    private static HashSet<int> DateStyles(ZipArchive zip)
    {
        var o = new HashSet<int>();
        if (zip.GetEntry("xl/styles.xml") is null) return o;
        var custom = new Dictionary<int, bool>();
        using var x = Open(zip, "xl/styles.xml");
        bool inXfs = false;
        int k = 0;
        while (x.Read())
        {
            if (x.LocalName == "cellXfs") inXfs = x.NodeType == XmlNodeType.Element;
            if (x.NodeType != XmlNodeType.Element) continue;
            if (x.LocalName == "numFmt") custom[Int(x.GetAttribute("numFmtId"))] = IsDateFormat(x.GetAttribute("formatCode") ?? "");
            else if (inXfs && x.LocalName == "xf")
            {
                int f = Int(x.GetAttribute("numFmtId"));
                if (custom.TryGetValue(f, out bool d) ? d : f is >= 14 and <= 22 or >= 45 and <= 47) o.Add(k);
                k++;
            }
        }
        return o;
    }

    private static bool IsDateFormat(string code)
    {
        bool quoted = false, bracket = false;
        for (int i = 0; i < code.Length; i++)
        {
            char c = code[i];
            if (c == '"') quoted = !quoted;
            else if (c == '\\') i++;
            else if (c == '[') bracket = true;
            else if (c == ']') bracket = false;
            else if (!quoted && !bracket && "yYdDmMhHsS".Contains(c)) return true;
        }
        return false;
    }

    private static int Int(string? s) => int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out int v) ? v : 0;

    private static List<List<Cell>> Rows(ZipArchive zip, string sheet, List<string> strings, HashSet<int> dates, bool d1904)
    {
        var rows = new List<List<Cell>>();
        using var x = Open(zip, sheet);
        List<Cell>? row = null;
        string type = "", text = "";
        int style = 0, at = 0;
        bool value = false;
        while (x.Read())
        {
            if (x.NodeType == XmlNodeType.Element)
                switch (x.LocalName)
                {
                    case "row":
                        rows.Add(row = []);
                        break;
                    case "c":
                        type = x.GetAttribute("t") ?? "n";
                        style = Int(x.GetAttribute("s"));
                        text = "";
                        at = x.GetAttribute("r") is { } r ? ColumnOf(r) : row!.Count;
                        break;
                    case "v" or "t":
                        value = !x.IsEmptyElement;
                        break;
                    case "sheetData" when x.IsEmptyElement:
                        return rows;
                }
            else if (x.NodeType is XmlNodeType.Text or XmlNodeType.SignificantWhitespace or XmlNodeType.Whitespace) { if (value) text += x.Value; }
            else if (x.NodeType == XmlNodeType.EndElement)
            {
                if (x.LocalName is "v" or "t") value = false;
                else if (x.LocalName == "sheetData") break;
                else if (x.LocalName == "c" && text.Length > 0)
                {
                    while (row!.Count < at) row.Add(new Cell(null, double.NaN, false));
                    row.Add(type switch
                    {
                        "s" => new Cell(strings[Int(text)], double.NaN, false),
                        "str" or "inlineStr" => new Cell(text, double.NaN, false),
                        "b" => new Cell(text == "1" ? "True" : "False", double.NaN, false),
                        "e" => new Cell(null, double.NaN, false),
                        "d" => new Cell(text, double.NaN, false),
                        _ => Number(text, dates.Contains(style), d1904),
                    });
                }
            }
        }
        return rows;
    }

    private static Cell Number(string s, bool date, bool d1904)
    {
        double v = double.Parse(s, NumberStyles.Float, CultureInfo.InvariantCulture);
        if (!date) return new Cell(null, v, false);
        double days = d1904 ? v + 1462 : v < 60 ? v + 1 : v; // Excel counts a 29 February 1900 that never was
        return new Cell(null, Math.Round((days - 25569) * 86400) * 1000, true);
    }

    private static int ColumnOf(string r)
    {
        int c = 0;
        foreach (char ch in r)
        {
            if (!char.IsAsciiLetter(ch)) break;
            c = c * 26 + (char.ToUpperInvariant(ch) - 'A' + 1);
        }
        return c - 1;
    }
}
