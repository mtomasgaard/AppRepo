using System.Runtime.InteropServices;

namespace DashAtlas;

/// <summary>
/// The values of one column: a flat little-endian array of one of the types the page decodes.
/// The array you pass is used as it is (no copy), so do not change it afterwards.
/// </summary>
public sealed class ColumnData
{
    private readonly Array _raw;

    private ColumnData(string dtype, Array raw, int itemSize)
    {
        Dtype = dtype;
        _raw = raw;
        ItemSize = itemSize;
        long bytes = Buffer.ByteLength(raw);
        if (bytes % itemSize != 0) throw new ArgumentException($"{bytes} bytes are not a whole number of {dtype} values");
        Length = (int)(bytes / itemSize);
    }

    /// <summary>f4, f8, i4, i2 or u1.</summary>
    public string Dtype { get; }
    public int ItemSize { get; }
    public int Length { get; }
    public int ByteLength => Length * ItemSize;

    public static ColumnData Of(float[] v) => new("f4", v, 4);
    public static ColumnData Of(double[] v) => new("f8", v, 8);
    public static ColumnData Of(int[] v) => new("i4", v, 4);
    public static ColumnData Of(short[] v) => new("i2", v, 2);
    public static ColumnData Of(byte[] v) => new("u1", v, 1);

    /// <summary>Raw little-endian bytes of a known type (a column file, or a base64 payload).</summary>
    public static ColumnData OfBytes(string dtype, byte[] raw) => new(dtype, raw, SizeOf(dtype));

    public static int SizeOf(string dtype) => dtype switch
    {
        "f8" => 8,
        "f4" or "i4" => 4,
        "i2" => 2,
        "u1" => 1,
        _ => throw new DashException($"unknown column type '{dtype}'; one of f4, f8, i4, i2, u1"),
    };

    public ReadOnlySpan<byte> Bytes =>
        _raw.Length == 0 ? default : MemoryMarshal.CreateReadOnlySpan(ref MemoryMarshal.GetArrayDataReference(_raw), ByteLength);

    /// <summary>The values as a span; <typeparamref name="T"/> must match <see cref="Dtype"/>.</summary>
    public ReadOnlySpan<T> Values<T>() where T : unmanaged => MemoryMarshal.Cast<byte, T>(Bytes);

    /// <summary>All values as doubles (codes as whole numbers). A copy.</summary>
    public double[] ToDoubles()
    {
        var o = new double[Length];
        switch (Dtype)
        {
            case "f8": Values<double>().CopyTo(o); break;
            case "f4": { var v = Values<float>(); for (int i = 0; i < o.Length; i++) o[i] = v[i]; break; }
            case "i4": { var v = Values<int>(); for (int i = 0; i < o.Length; i++) o[i] = v[i]; break; }
            case "i2": { var v = Values<short>(); for (int i = 0; i < o.Length; i++) o[i] = v[i]; break; }
            default: { var v = Bytes; for (int i = 0; i < o.Length; i++) o[i] = v[i]; break; }
        }
        return o;
    }

    /// <summary>Category codes as ints, -1 where missing (255 in a u1 column).</summary>
    public int[] ToCodes()
    {
        var o = new int[Length];
        switch (Dtype)
        {
            case "u1": { var v = Bytes; for (int i = 0; i < o.Length; i++) o[i] = v[i] == 255 ? -1 : v[i]; break; }
            case "i2": { var v = Values<short>(); for (int i = 0; i < o.Length; i++) o[i] = v[i]; break; }
            case "i4": Values<int>().CopyTo(o); break;
            default: throw new DashException($"a category column has whole-number codes, not {Dtype}");
        }
        return o;
    }

    internal (double? Min, double? Max, int Missing) Range()
    {
        double lo = double.PositiveInfinity, hi = double.NegativeInfinity;
        int n = 0;
        if (Dtype == "f4")
        {
            float a = float.PositiveInfinity, b = float.NegativeInfinity;
            foreach (float x in Values<float>())
            {
                if (!float.IsFinite(x)) continue;
                n++;
                if (x < a) a = x;
                if (x > b) b = x;
            }
            (lo, hi) = (a, b);
        }
        else if (Dtype == "f8")
        {
            foreach (double x in Values<double>())
            {
                if (!double.IsFinite(x)) continue;
                n++;
                if (x < lo) lo = x;
                if (x > hi) hi = x;
            }
        }
        else
        {
            foreach (double x in ToDoubles())
            {
                n++;
                if (x < lo) lo = x;
                if (x > hi) hi = x;
            }
        }
        return n == 0 ? (null, null, Length) : (lo, hi, Length - n);
    }
}
