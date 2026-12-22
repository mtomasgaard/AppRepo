using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace DashAtlas.Import;

/// <summary>A growing array (List&lt;T&gt; without the copy at the end when it fits).</summary>
internal struct Grow<T>
{
    private T[] _a;
    public int Count;
    public Grow(int capacity) { _a = new T[Math.Max(4, capacity)]; Count = 0; }
    public void Add(T v)
    {
        if (Count == _a.Length) Array.Resize(ref _a, (int)Math.Min(Array.MaxLength, _a.Length * 2L));
        _a[Count++] = v;
    }
    public T[] ToArray()
    {
        if (_a.Length != Count) Array.Resize(ref _a, Count);
        return _a;
    }
}

/// <summary>One column of a text table while it is read: numbers directly, anything else as codes into distinct texts.</summary>
internal sealed class TextColumn
{
    private static readonly HashSet<string> MissingTexts =
        ["", "#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan", "1.#IND", "1.#QNAN", "<NA>", "N/A", "NA", "NULL", "NaN", "None", "n/a", "nan", "null"];

    private readonly byte _decimal;
    private Grow<double> _num;
    private Grow<int> _codes;
    // distinct texts: an open hash table over UTF-8, so a repeated text costs no string
    private int[] _slots = [];
    private readonly List<byte[]> _texts = [];
    private readonly List<int> _counts = [];
    private readonly List<bool> _missing = [];
    private int _last = -1;

    public TextColumn(bool numeric, byte decimalPoint, int capacity)
    {
        Numeric = numeric;
        _decimal = decimalPoint;
        if (numeric) _num = new(capacity);
        else
        {
            _codes = new(capacity);
            _slots = NewSlots(256);
        }
    }

    public bool Numeric { get; }
    /// <summary>Cells with a text that is not a number (numeric columns only).</summary>
    public int Bad { get; private set; }
    public int Good { get; private set; }

    /// <summary>The rule both engines use: at least 98% of the cells that hold something are numbers.</summary>
    public bool StaysNumeric => Good + Bad == 0 || Good >= 0.98 * (Good + Bad);

    public void Add(ReadOnlySpan<byte> cell)
    {
        if (Numeric)
        {
            if (TryNumber(cell, _decimal, out double v)) { _num.Add(v); Good++; return; }
            _num.Add(double.NaN);
            if (!IsMissing(cell)) Bad++;
            return;
        }
        if (_last >= 0 && cell.SequenceEqual(_texts[_last])) { _counts[_last]++; _codes.Add(_last); return; }
        int code = Intern(cell);
        _last = code;
        _counts[code]++;
        _codes.Add(code);
    }

    private static int[] NewSlots(int n) { var a = new int[n]; Array.Fill(a, -1); return a; }

    private static int Hash(ReadOnlySpan<byte> s)
    {
        var h = new HashCode();
        h.AddBytes(s);
        return h.ToHashCode() & int.MaxValue;
    }

    private int Intern(ReadOnlySpan<byte> s)
    {
        int i = Hash(s) & (_slots.Length - 1);
        while (_slots[i] is var c && c >= 0)
        {
            if (s.SequenceEqual(_texts[c])) return c;
            i = (i + 1) & (_slots.Length - 1);
        }
        int code = _texts.Count;
        _slots[i] = code;
        _texts.Add(s.ToArray());
        _counts.Add(0);
        _missing.Add(IsMissing(s));
        if (_texts.Count * 2 > _slots.Length)
        {
            _slots = NewSlots(_slots.Length * 2);
            for (int k = 0; k < _texts.Count; k++)
            {
                int j = Hash(_texts[k]) & (_slots.Length - 1);
                while (_slots[j] >= 0) j = (j + 1) & (_slots.Length - 1);
                _slots[j] = k;
            }
        }
        return code;
    }

    internal static bool IsMissing(ReadOnlySpan<byte> s) => s.Length <= 8 && MissingTexts.Contains(Encoding.UTF8.GetString(s));

    internal static bool TryNumber(ReadOnlySpan<byte> s, byte decimalPoint, out double v)
    {
        v = 0;
        s = s.Trim((byte)' ');
        if (s.Length == 0) return false;
        byte c = s[0];
        if (!(c is >= (byte)'0' and <= (byte)'9' or (byte)'-' or (byte)'+' or (byte)'.' or (byte)',' or (byte)'i' or (byte)'I')) return false;
        if (decimalPoint == (byte)',' && s.IndexOf((byte)',') is var at && at >= 0)
        {
            if (s.Length > 64) return false;
            Span<byte> t = stackalloc byte[s.Length];
            s.CopyTo(t);
            t[at] = (byte)'.';
            return double.TryParse(t, NumberStyles.Float, CultureInfo.InvariantCulture, out v);
        }
        if (double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out v)) return true;
        if (s.SequenceEqual("inf"u8) || s.SequenceEqual("+inf"u8)) { v = double.PositiveInfinity; return true; }
        if (s.SequenceEqual("-inf"u8)) { v = double.NegativeInfinity; return true; }
        return false;
    }

    /// <summary>The column in its final kind, or null when it has to be read again the other way.</summary>
    public Column? Finish(string name)
    {
        if (Numeric) return StaysNumeric ? Column.Num(name, _num.ToArray()) : null;
        int good = 0, all = 0;
        for (int k = 0; k < _texts.Count; k++)
        {
            if (_missing[k]) continue;
            all += _counts[k];
            if (TryNumber(_texts[k], _decimal, out _)) good += _counts[k];
        }
        bool dates = LooksLikeDate(name) && all > 0 && good < all;
        if (!dates && (all == 0 || good >= 0.98 * all)) return null; // numbers after all
        var strings = _texts.Select(t => Encoding.UTF8.GetString(t)).ToArray();
        return FromTexts(name, _codes.ToArray(), strings, _missing, _counts, all, good >= 0.98 * all) ?? null;
    }

    /// <summary>Shared by CSV and Excel: distinct texts and one code per row become a date or a category column.</summary>
    internal static Column? FromTexts(string name, int[] codes, string[] texts, IReadOnlyList<bool> missing, IReadOnlyList<int> counts, int all, bool numbers)
    {
        if (LooksLikeDate(name) && all > 0)
        {
            var used = Enumerable.Range(0, texts.Length).Where(i => !missing[i]).Select(i => texts[i]).ToArray();
            var (style, _) = DateText.Choose(used);
            var ms = new double[texts.Length];
            int read = 0;
            for (int i = 0; i < ms.Length; i++)
                if (missing[i] || !DateText.TryParse(texts[i], style, out ms[i])) ms[i] = double.NaN;
                else read += counts[i];
            if (read >= 0.9 * all)
            {
                var o = new double[codes.Length];
                for (int i = 0; i < o.Length; i++) o[i] = codes[i] < 0 ? double.NaN : ms[codes[i]];
                return Column.Date(name, o);
            }
        }
        if (numbers) return null;
        bool flags = true, gaps = false;
        for (int i = 0; i < texts.Length && flags; i++)
        {
            if (missing[i]) gaps |= counts[i] > 0;
            else flags = texts[i] is "true" or "True" or "TRUE" or "false" or "False" or "FALSE";
        }
        // two texts can become one label (True and TRUE), so labels are made anew
        var labels = new List<string>();
        var index = new Dictionary<string, int>();
        var to = new int[texts.Length];
        for (int i = 0; i < texts.Length; i++)
        {
            if (missing[i]) { to[i] = -1; continue; }
            string t = !flags ? texts[i] : texts[i][0] is 't' or 'T' ? gaps ? "True" : "true" : gaps ? "False" : "false";
            if (!index.TryGetValue(t, out int c)) { c = labels.Count; index[t] = c; labels.Add(t); }
            to[i] = c;
        }
        for (int i = 0; i < codes.Length; i++) codes[i] = codes[i] < 0 ? -1 : to[codes[i]];
        return Column.FromCodes(name, codes, labels, 0);
    }

    internal static bool LooksLikeDate(string name) => DateNames.IsMatch(name);

    private static readonly Regex DateNames = new("date|time|day|month|spud|start|end", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    /// <summary>Column names as a table file gives them: trimmed, never empty, never twice. The same names the Python
    /// engine gives ("Unnamed: 2", "rate.1"), so a dashboard on the file opens in both.</summary>
    internal static string[] Names(IReadOnlyList<string> header)
    {
        var used = new HashSet<string>();
        var o = new string[header.Count];
        for (int i = 0; i < o.Length; i++)
        {
            string n = header[i].Trim();
            if (n.Length == 0) n = $"Unnamed: {i}";
            string u = n;
            for (int k = 1; !used.Add(u); k++) u = $"{n}.{k}";
            o[i] = u;
        }
        return o;
    }
}
