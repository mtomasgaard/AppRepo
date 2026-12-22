namespace DashAtlas;

/// <summary>What a column holds: numbers, categories (codes into labels) or dates (ms since 1970, UTC).</summary>
public enum ColumnKind { Num, Cat, Date }

/// <summary>
/// One column of a dataset: what the page needs to know before it asks for values. <see cref="Data"/> is
/// set for columns held in memory; columns of a sub-app or a folder leave it empty and are read on demand.
/// </summary>
public sealed class Column
{
    public required string Name { get; init; }
    public required ColumnKind Kind { get; init; }
    /// <summary>f4, f8, i4, i2 or u1.</summary>
    public required string Dtype { get; init; }
    public string? Unit { get; init; }
    /// <summary>The name people read on axes and legends. Without one the page makes it from <see cref="Name"/>.</summary>
    public string? Title { get; init; }
    /// <summary>Category labels, in display order.</summary>
    public IReadOnlyList<string>? Labels { get; init; }
    public double? Min { get; init; }
    public double? Max { get; init; }
    public int? Missing { get; init; }
    public ColumnData? Data { get; init; }

    internal static string KindName(ColumnKind k) => k switch { ColumnKind.Num => "num", ColumnKind.Cat => "cat", _ => "date" };

    internal static ColumnKind ParseKind(string? s) => s switch
    {
        "num" => ColumnKind.Num,
        "cat" => ColumnKind.Cat,
        "date" => ColumnKind.Date,
        _ => throw new DashException($"unknown column kind '{s}'; one of num, cat, date"),
    };

    /// <summary>Numbers; NaN is missing. Stored as f4 unless the values need f8 (UTM coordinates).</summary>
    public static Column Num(string name, double[] values, string? unit = null, string? title = null, bool? precise = null)
    {
        double top = 0;
        foreach (double v in values) if (double.IsFinite(v) && Math.Abs(v) > top) top = Math.Abs(v);
        if (precise ?? top >= 1e6) return Numeric(name, ColumnKind.Num, ColumnData.Of(values), unit, title);
        var f = new float[values.Length];
        for (int i = 0; i < f.Length; i++) f[i] = (float)values[i];
        return Numeric(name, ColumnKind.Num, ColumnData.Of(f), unit, title);
    }

    /// <summary>Numbers already in single precision: used as they are, not copied.</summary>
    public static Column NumFloat(string name, float[] values, string? unit = null, string? title = null) =>
        Numeric(name, ColumnKind.Num, ColumnData.Of(values), unit, title);

    /// <summary>Dates. Unspecified and local times are taken as they are written (no time-zone shift).</summary>
    public static Column Date(string name, IReadOnlyList<DateTime?> values, string? title = null)
    {
        var ms = new double[values.Count];
        for (int i = 0; i < ms.Length; i++) ms[i] = values[i] is { } d ? ToMs(d) : double.NaN;
        return Date(name, ms, title);
    }

    public static Column Date(string name, IReadOnlyList<DateTime> values, string? title = null)
    {
        var ms = new double[values.Count];
        for (int i = 0; i < ms.Length; i++) ms[i] = ToMs(values[i]);
        return Date(name, ms, title);
    }

    /// <summary>Dates as ms since 1970-01-01 (what JavaScript uses); NaN is missing.</summary>
    public static Column Date(string name, double[] epochMs, string? title = null) =>
        Numeric(name, ColumnKind.Date, ColumnData.Of(epochMs), null, title);

    /// <summary>Categories from text; null or "" is missing. <paramref name="order"/> fixes the label order
    /// (otherwise natural order: A-2 before A-10).</summary>
    public static Column Cat(string name, IEnumerable<string?> values, IEnumerable<string>? order = null, string? title = null)
    {
        var index = new Dictionary<string, int>();
        var labels = new List<string>();
        foreach (string l in order ?? []) if (index.TryAdd(l, labels.Count)) labels.Add(l);
        int fixedCount = labels.Count;
        var codes = new List<int>(values.TryGetNonEnumeratedCount(out int n) ? n : 16);
        foreach (string? v in values)
        {
            if (string.IsNullOrEmpty(v)) { codes.Add(-1); continue; }
            if (!index.TryGetValue(v, out int c)) { c = labels.Count; index[v] = c; labels.Add(v); }
            codes.Add(c);
        }
        return FromCodes(name, codes.ToArray(), labels, fixedCount, title);
    }

    /// <summary>Categories the caller already has as codes into labels (-1 = missing).</summary>
    public static Column Cat(string name, int[] codes, IReadOnlyList<string> labels, string? title = null) =>
        FromCodes(name, codes, [.. labels], labels.Count, title);

    /// <summary>Labels past <paramref name="keep"/> are put in natural order, and the codes packed in the smallest type.</summary>
    internal static Column FromCodes(string name, int[] codes, List<string> labels, int keep, string? title = null)
    {
        if (labels.Count - keep > 1)
        {
            var order = Enumerable.Range(keep, labels.Count - keep).OrderBy(i => labels[i], NaturalOrder.Instance).ToArray();
            var to = new int[labels.Count];
            for (int i = 0; i < keep; i++) to[i] = i;
            for (int i = 0; i < order.Length; i++) to[order[i]] = keep + i;
            labels = [.. labels.Take(keep), .. order.Select(i => labels[i])];
            for (int i = 0; i < codes.Length; i++) if (codes[i] >= 0) codes[i] = to[codes[i]];
        }
        ColumnData data;
        if (labels.Count < 255)
        {
            var b = new byte[codes.Length];
            for (int i = 0; i < b.Length; i++) b[i] = codes[i] < 0 ? (byte)255 : (byte)codes[i];
            data = ColumnData.Of(b);
        }
        else if (labels.Count < 32767)
        {
            var s = new short[codes.Length];
            for (int i = 0; i < s.Length; i++) s[i] = (short)Math.Max(-1, codes[i]);
            data = ColumnData.Of(s);
        }
        else data = ColumnData.Of(codes);
        return new Column { Name = name, Kind = ColumnKind.Cat, Dtype = data.Dtype, Labels = labels, Title = title, Data = data };
    }

    internal static Column Numeric(string name, ColumnKind kind, ColumnData data, string? unit, string? title)
    {
        var (lo, hi, miss) = data.Range();
        return new Column { Name = name, Kind = kind, Dtype = data.Dtype, Unit = unit, Title = title, Min = lo, Max = hi, Missing = miss, Data = data };
    }

    internal static double ToMs(DateTime d) => (d - DateTime.UnixEpoch).TotalMilliseconds;
}

/// <summary>"A-2" before "A-10": digit runs compare as numbers, letters without case.</summary>
public sealed class NaturalOrder : IComparer<string>
{
    public static readonly NaturalOrder Instance = new();

    public int Compare(string? a, string? b)
    {
        a ??= "";
        b ??= "";
        int i = 0, j = 0;
        while (i < a.Length && j < b.Length)
        {
            bool da = char.IsAsciiDigit(a[i]), db = char.IsAsciiDigit(b[j]);
            if (da && db)
            {
                int i0 = i, j0 = j;
                while (i < a.Length && char.IsAsciiDigit(a[i])) i++;
                while (j < b.Length && char.IsAsciiDigit(b[j])) j++;
                var x = a.AsSpan(i0, i - i0).TrimStart('0');
                var y = b.AsSpan(j0, j - j0).TrimStart('0');
                int c = x.Length != y.Length ? x.Length.CompareTo(y.Length) : x.SequenceCompareTo(y);
                if (c != 0) return c;
            }
            else if (da != db) return da ? -1 : 1;
            else
            {
                int c = char.ToLowerInvariant(a[i]).CompareTo(char.ToLowerInvariant(b[j]));
                if (c != 0) return c;
                i++;
                j++;
            }
        }
        return (a.Length - i).CompareTo(b.Length - j);
    }
}
