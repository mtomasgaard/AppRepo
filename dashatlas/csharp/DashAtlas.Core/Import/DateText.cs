using System.Text;

namespace DashAtlas.Import;

/// <summary>How the dates of a text column are written. One style is chosen for the whole column.</summary>
internal enum DateStyle
{
    /// <summary>2020-01-31, 2020/01/31, 2020-01, with or without a time</summary>
    YearFirst,
    /// <summary>31.01.2020, 31/01/2020, 31-01-20</summary>
    DayFirst,
    /// <summary>01/31/2020</summary>
    MonthFirst,
    /// <summary>31 JAN 2020, 31-Jan-20, Jan 31, 2020, Jan 2020</summary>
    MonthName,
}

/// <summary>Dates written as text. The Python engine follows the same rules (store.py, parse_dates).</summary>
internal static class DateText
{
    private static readonly string[] Months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

    /// <summary>The style that reads the most of these texts, and the share it reads.</summary>
    public static (DateStyle Style, double Share) Choose(IReadOnlyList<string> texts)
    {
        if (texts.Count == 0) return (DateStyle.YearFirst, 0);
        var best = DateStyle.YearFirst;
        int most = -1;
        foreach (var style in Enum.GetValues<DateStyle>())
        {
            int n = 0;
            foreach (string t in texts) if (TryParse(t, style, out _)) n++;
            if (n > most) (best, most) = (style, n);
        }
        if (best == DateStyle.DayFirst && texts.Count(t => TryParse(t, DateStyle.MonthFirst, out _)) == most && MonthLeads(texts)) best = DateStyle.MonthFirst;
        return (best, (double)most / texts.Count);
    }

    /// <summary>
    /// 01/02/2020 can be read both ways. Dots and dashes mean day first. With slashes the month leads, unless
    /// the first number never changes while the second does: that is a monthly series on day 1.
    /// </summary>
    private static bool MonthLeads(IReadOnlyList<string> texts)
    {
        var first = new HashSet<string>();
        var second = new HashSet<string>();
        foreach (string t in texts)
        {
            string[] p = t.Trim().Split('/');
            if (p.Length < 3) return false;
            first.Add(p[0].TrimStart('0'));
            second.Add(p[1].TrimStart('0'));
        }
        return !(first.Count == 1 && second.Count > 1);
    }

    /// <summary>Milliseconds since 1970-01-01. A text with a time zone is moved to UTC; without one it is taken as written.</summary>
    public static bool TryParse(string text, DateStyle style, out double ms)
    {
        ms = double.NaN;
        var s = text.AsSpan().Trim();
        Span<int> num = stackalloc int[3];
        Span<int> len = stackalloc int[3];
        int k = 0, month = 0, i = 0, monthAt = -1;
        // the date: up to three numbers and perhaps a month name, parted by one of - / . , or spaces
        while (i < s.Length)
        {
            char c = s[i];
            if (char.IsAsciiDigit(c))
            {
                if (k == 3 || (k == 2 && month > 0)) break;
                int j = i, v = 0;
                while (j < s.Length && char.IsAsciiDigit(s[j]) && j - i < 5) v = v * 10 + (s[j++] - '0');
                if (j < s.Length && s[j] == ':') break; // the time starts here
                num[k] = v;
                len[k++] = j - i;
                i = j;
                if (k + (month > 0 ? 1 : 0) == 3) break;
            }
            else if (char.IsAsciiLetter(c))
            {
                if (month > 0 || c is 'T' or 't' && i + 1 < s.Length && char.IsAsciiDigit(s[i + 1])) break;
                int j = i;
                while (j < s.Length && char.IsAsciiLetter(s[j])) j++;
                month = MonthOf(s[i..j]);
                if (month == 0) return false;
                monthAt = k;
                i = j;
            }
            else if (c is '-' or '/' or '.' or ',' or ' ') i++;
            else return false;
        }
        int year, day = 1, mon;
        switch (style)
        {
            case DateStyle.YearFirst:
                if (month > 0 || k < 2 || len[0] != 4) return false;
                (year, mon) = (num[0], num[1]);
                if (k == 3) day = num[2];
                break;
            case DateStyle.DayFirst or DateStyle.MonthFirst:
                if (month > 0 || k != 3 || len[0] > 2 || len[1] > 2 || len[2] is not (2 or 4)) return false;
                (day, mon) = style == DateStyle.DayFirst ? (num[0], num[1]) : (num[1], num[0]);
                year = len[2] == 2 ? Century(num[2]) : num[2];
                break;
            default:
                if (month == 0 || k is 0 or 3) return false;
                mon = month;
                if (k == 1) year = len[0] == 4 ? num[0] : -1; // Jan 2020
                else if (monthAt == 0 || len[0] <= 2) // Jan 31 2020, 31 Jan 2020, 31-Jan-20
                {
                    day = num[0];
                    year = len[1] == 4 ? num[1] : len[1] == 2 ? Century(num[1]) : -1;
                }
                else (year, day) = (num[0], num[1]); // 2020 Jan 31
                break;
        }
        if (year is < 1 or > 9999 || mon is < 1 or > 12 || day < 1 || day > DateTime.DaysInMonth(year, mon)) return false;
        ms = (new DateTime(year, mon, day) - DateTime.UnixEpoch).TotalMilliseconds;
        return Time(s[i..], ref ms);
    }

    private static int Century(int yy) => yy < 69 ? 2000 + yy : 1900 + yy;

    private static int MonthOf(ReadOnlySpan<char> s)
    {
        if (s.Length < 3) return 0;
        for (int m = 0; m < 12; m++) if (s[..3].Equals(Months[m], StringComparison.OrdinalIgnoreCase)) return m + 1;
        return 0;
    }

    /// <summary>What follows the date: nothing, or hh:mm[:ss[.fff]] with AM / PM and a zone.</summary>
    private static bool Time(ReadOnlySpan<char> s, ref double ms)
    {
        s = s.Trim();
        if (s.Length > 0 && s[0] is 'T' or 't') s = s[1..];
        if (s.Length == 0) return true;
        int p = 0;
        if (!Two(s, ref p, out int h) || p >= s.Length || s[p] != ':') return false;
        p++;
        if (!Two(s, ref p, out int m)) return false;
        double sec = 0;
        if (p < s.Length && s[p] == ':')
        {
            p++;
            if (!Two(s, ref p, out int ss)) return false;
            sec = ss;
            if (p < s.Length && s[p] is '.' or ',')
            {
                double f = 0.1;
                for (p++; p < s.Length && char.IsAsciiDigit(s[p]); p++, f /= 10) sec += (s[p] - '0') * f;
            }
        }
        var rest = s[p..].Trim();
        if (rest.Length >= 2 && (rest[1] is 'M' or 'm') && rest[0] is 'A' or 'a' or 'P' or 'p')
        {
            if (h is < 1 or > 12) return false;
            h = h % 12 + (rest[0] is 'P' or 'p' ? 12 : 0);
            rest = rest[2..].Trim();
        }
        if (h > 23 || m > 59 || sec >= 61) return false;
        double off = 0;
        if (rest.Length > 0)
        {
            if (rest is "Z" or "z" || rest.Equals("UTC", StringComparison.OrdinalIgnoreCase)) { }
            else if (rest[0] is '+' or '-')
            {
                int q = 1, om = 0;
                if (!Two(rest, ref q, out int oh)) return false;
                if (q < rest.Length && rest[q] == ':') q++;
                if (q < rest.Length && !Two(rest, ref q, out om)) return false;
                if (q != rest.Length) return false;
                off = (rest[0] == '-' ? -1 : 1) * (oh * 60 + om);
            }
            else return false;
        }
        ms = Math.Round(ms + ((h * 60 + m - off) * 60 + sec) * 1000);
        return true;
    }

    private static bool Two(ReadOnlySpan<char> s, ref int p, out int v)
    {
        v = 0;
        int n = 0;
        while (p < s.Length && n < 2 && char.IsAsciiDigit(s[p])) { v = v * 10 + (s[p++] - '0'); n++; }
        return n > 0;
    }
}
