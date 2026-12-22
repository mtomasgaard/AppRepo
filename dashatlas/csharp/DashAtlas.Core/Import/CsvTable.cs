using System.Text;

namespace DashAtlas.Import;

/// <summary>
/// Delimited text (CSV, TSV, TXT). Finds the separator (, ; tab |  or runs of spaces), the decimal mark and the
/// encoding (UTF-8, else Windows-1252), and types the columns while it reads, so a large file is read once.
/// </summary>
internal static class CsvTable
{
    private const int SampleRows = 2000;

    public static IReadOnlyList<Column> Read(string path)
    {
        byte[] raw = File.ReadAllBytes(path);
        int start = raw.AsSpan().StartsWith("\uFEFF"u8) ? 3 : 0;
        if (raw.Length >= 2 && raw[0] == 0xFF && raw[1] == 0xFE) (raw, start) = (Encoding.Convert(Encoding.Unicode, Encoding.UTF8, raw, 2, raw.Length - 2), 0);
        else if (!System.Text.Unicode.Utf8.IsValid(raw.AsSpan(start))) raw = Encoding.Convert(CodePagesEncodingProvider.Instance.GetEncoding(1252)!, Encoding.UTF8, raw);
        var body = raw.AsSpan(start);

        var sep = Separator(body);
        var head = new List<string>();
        var c = new Cursor(body, sep);
        if (!c.Record()) throw new DashException("no columns to read");
        do head.Add(Encoding.UTF8.GetString(c.Field())); while (c.More);
        string[] names = TextColumn.Names(head);
        int data = c.Position;
        byte dec = DecimalMark(body[data..], sep);

        // numbers or texts, judged on the first rows and corrected at the end
        var look = new TextColumn[names.Length];
        for (int i = 0; i < look.Length; i++) look[i] = new TextColumn(true, dec, 256);
        Fill(body[data..], sep, look, SampleRows);
        int guess = (int)Math.Min(body.Length / Math.Max(1, 6 * names.Length), 1 << 20);
        var cols = look.Select(l => new TextColumn(l.StaysNumeric, dec, guess)).ToArray();
        Fill(body[data..], sep, cols, int.MaxValue);
        var done = new Column?[cols.Length];
        for (int i = 0; i < cols.Length; i++) done[i] = cols[i].Finish(names[i]);
        if (Array.Exists(done, d => d is null))
        {
            var again = cols.Select((x, i) => done[i] is null ? new TextColumn(!x.Numeric, dec, guess) : null).ToArray();
            Fill(body[data..], sep, again, int.MaxValue);
            for (int i = 0; i < again.Length; i++)
                if (again[i] is { } a) done[i] = a.Finish(names[i]) ?? throw new DashException($"column '{names[i]}' could not be read");
        }
        return done!;
    }

    private static void Fill(ReadOnlySpan<byte> body, byte sep, TextColumn?[] cols, int maxRows)
    {
        var c = new Cursor(body, sep);
        for (int row = 0; row < maxRows && c.Record(); row++)
        {
            int k = 0;
            do
            {
                var f = c.Field();
                if (k < cols.Length) cols[k]?.Add(f);
                else if (f.Length > 0) throw new DashException($"row {row + 1} has more values than the header has names ({cols.Length})");
                k++;
            } while (c.More);
            for (; k < cols.Length; k++) cols[k]?.Add(default);
        }
    }

    /// <summary>The separator that the header has the most of; without any, spaces when the first row has as many parts.</summary>
    private static byte Separator(ReadOnlySpan<byte> body)
    {
        var lines = FirstLines(body, 2);
        if (lines.Count == 0) return (byte)',';
        byte best = 0;
        int most = 0;
        foreach (byte s in ",;\t|"u8)
        {
            int n = 0;
            bool quoted = false;
            foreach (byte b in Encoding.UTF8.GetBytes(lines[0]))
            {
                if (b == (byte)'"') quoted = !quoted;
                else if (b == s && !quoted) n++;
            }
            if (n > most) (best, most) = (s, n);
        }
        if (best != 0) return best;
        int Parts(string l) => l.Split(' ', StringSplitOptions.RemoveEmptyEntries).Length;
        return lines.Count > 1 && Parts(lines[0]) > 1 && Parts(lines[0]) == Parts(lines[1]) ? (byte)' ' : (byte)',';
    }

    /// <summary>A comma when the separator leaves it free, some cells read 12,5 and none 12.5.</summary>
    private static byte DecimalMark(ReadOnlySpan<byte> body, byte sep)
    {
        if (sep == (byte)',') return (byte)'.';
        bool comma = false;
        var c = new Cursor(body, sep);
        for (int row = 0; row < 200 && c.Record(); row++)
            do
            {
                var f = c.Field();
                if (f.IndexOf((byte)',') >= 0 && TextColumn.TryNumber(f, (byte)',', out _)) comma = true;
                else if (f.IndexOf((byte)'.') >= 0 && TextColumn.TryNumber(f, (byte)'.', out _)) return (byte)'.';
            } while (c.More);
        return comma ? (byte)',' : (byte)'.';
    }

    private static List<string> FirstLines(ReadOnlySpan<byte> body, int n)
    {
        var o = new List<string>();
        while (body.Length > 0 && o.Count < n)
        {
            int e = body.IndexOf((byte)'\n');
            var l = e < 0 ? body : body[..e];
            string s = Encoding.UTF8.GetString(l).TrimEnd('\r');
            if (s.Trim().Length > 0) o.Add(s);
            body = e < 0 ? default : body[(e + 1)..];
        }
        return o;
    }

    /// <summary>Walks records and fields without making strings. A quoted field with "" inside is the only copy.</summary>
    private ref struct Cursor
    {
        private readonly ReadOnlySpan<byte> _s;
        private readonly byte _sep;
        private int _p;
        /// <summary>The record has another field.</summary>
        public bool More;

        public Cursor(ReadOnlySpan<byte> s, byte sep) { _s = s; _sep = sep; _p = 0; More = false; }

        public readonly int Position => _p;

        /// <summary>Go to the next record that is not an empty line.</summary>
        public bool Record()
        {
            while (_p < _s.Length && _s[_p] is (byte)'\n' or (byte)'\r') _p++;
            if (_sep == (byte)' ') while (_p < _s.Length && _s[_p] == (byte)' ') _p++;
            More = _p < _s.Length;
            return More;
        }

        public ReadOnlySpan<byte> Field()
        {
            ReadOnlySpan<byte> f;
            if (_p < _s.Length && _s[_p] == (byte)'"')
            {
                int a = ++_p;
                bool doubled = false;
                while (true)
                {
                    int q = _p <= _s.Length ? _s[_p..].IndexOf((byte)'"') : -1;
                    if (q < 0) { _p = _s.Length; f = _s[a..]; break; }
                    _p += q + 1;
                    if (_p < _s.Length && _s[_p] == (byte)'"') { doubled = true; _p++; continue; }
                    f = _s[a..(_p - 1)];
                    break;
                }
                if (doubled) f = Encoding.UTF8.GetBytes(Encoding.UTF8.GetString(f).Replace("\"\"", "\""));
                while (_p < _s.Length && _s[_p] != _sep && _s[_p] is not ((byte)'\n' or (byte)'\r')) _p++;
            }
            else
            {
                int n = _s[_p..].IndexOfAny(_sep, (byte)'\n', (byte)'\r');
                if (n < 0) n = _s.Length - _p;
                f = _s.Slice(_p, n);
                _p += n;
            }
            More = _p < _s.Length && _s[_p] == _sep;
            if (More)
            {
                _p++;
                if (_sep == (byte)' ')
                {
                    while (_p < _s.Length && _s[_p] == (byte)' ') _p++;
                    if (_p >= _s.Length || _s[_p] is (byte)'\n' or (byte)'\r') More = false; // spaces at the end of the line
                }
            }
            return f;
        }
    }
}
