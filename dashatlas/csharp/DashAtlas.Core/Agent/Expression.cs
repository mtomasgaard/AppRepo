using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>What the checks need to know of a calculated column's expression (the page evaluates it: lib/data/expr.ts).</summary>
internal static partial class Expression
{
    [GeneratedRegex(@"^\[([^\]]+)\]$|^([A-Za-z_][A-Za-z0-9_]*)$")]
    private static partial Regex Reference();

    [GeneratedRegex(@"^(if|coalesce)\s*\((.*)\)$", RegexOptions.Singleline | RegexOptions.IgnoreCase)]
    private static partial Regex Branches();

    /// <summary>"cat" with the labels it can take when a result can be text (a literal, a category column, a branch that is one); else "num".</summary>
    public static (string Kind, List<string> Labels) Kind(string expr, Func<string, JsonObject?> column)
    {
        string e = expr.Trim();
        while (e.Length > 1 && e[0] == '(' && e[^1] == ')' && Args(e[1..^1]).Count == 1 && Balanced(e[1..^1])) e = e[1..^1].Trim();
        if (e.Length > 1 && e[0] is '\'' or '"' && e[^1] == e[0] && !e[1..^1].Contains(e[0])) return ("cat", e.Length > 2 ? [e[1..^1]] : []);
        if (Reference().Match(e) is { Success: true } r)
        {
            var c = column(r.Groups[1].Success ? r.Groups[1].Value : r.Groups[2].Value);
            return c.Str("kind") == "cat" ? ("cat", [.. c!["labels"].Names()]) : ("num", []);
        }
        if (Branches().Match(e) is { Success: true } m && Balanced(m.Groups[2].Value))
        {
            var parts = Args(m.Groups[2].Value);
            var kinds = (m.Groups[1].Value.Equals("if", StringComparison.OrdinalIgnoreCase) ? parts.Skip(1).Take(2) : parts).Select(b => Kind(b, column)).ToArray();
            if (kinds.Any(k => k.Kind == "cat")) return ("cat", [.. kinds.SelectMany(k => k.Labels).Distinct().OrderBy(x => x, NaturalOrder.Instance)]);
        }
        return ("num", []);
    }

    [GeneratedRegex("'[^']*'|\"[^\"]*\"")]
    private static partial Regex Quoted();

    [GeneratedRegex(@"\[([^\]]+)\]")]
    private static partial Regex Bracketed();

    [GeneratedRegex("[A-Za-z_][A-Za-z0-9_]*")]
    private static partial Regex Name();

    /// <summary>The column names an expression reads.</summary>
    public static IEnumerable<string> Columns(string expr, IReadOnlyCollection<string> words)
    {
        string s = Quoted().Replace(expr, "");
        return Bracketed().Matches(s).Select(m => m.Groups[1].Value)
            .Concat(Name().Matches(Bracketed().Replace(s, "")).Select(m => m.Value).Where(t => !words.Contains(t.ToLowerInvariant()))).Distinct();
    }

    /// <summary>Top-level comma-separated arguments of the text inside a call's parentheses.</summary>
    private static List<string> Args(string s)
    {
        var o = new List<string>();
        int depth = 0, from = 0;
        char quote = '\0';
        for (int i = 0; i <= s.Length; i++)
        {
            if (i < s.Length)
            {
                char ch = s[i];
                if (quote != '\0') { if (ch == quote) quote = '\0'; continue; }
                if (ch is '\'' or '"') { quote = ch; continue; }
                if (ch is '(' or '[') depth++;
                else if (ch is ')' or ']') depth--;
                if (ch != ',' || depth != 0) continue;
                o.Add(s[from..i].Trim());
            }
            else if (s[from..].Trim() is { Length: > 0 } last) o.Add(last);
            from = i + 1;
        }
        return o;
    }

    private static bool Balanced(string s)
    {
        int depth = 0;
        char quote = '\0';
        foreach (char ch in s)
        {
            if (quote != '\0') { if (ch == quote) quote = '\0'; }
            else if (ch is '\'' or '"') quote = ch;
            else if (ch == '(') depth++;
            else if (ch == ')' && --depth < 0) return false;
        }
        return depth == 0;
    }
}
