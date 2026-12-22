using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>One canvas operation as a model sees it.</summary>
/// <param name="Name">Name of the operation.</param>
/// <param name="Description">What it does and what its arguments mean.</param>
/// <param name="Parameters">JSON schema of the arguments.</param>
/// <param name="Mutates">It changes the dashboard.</param>
public sealed record AgentTool(string Name, string Description, JsonObject Parameters, bool Mutates);

/// <summary>What one operation answered: JSON text for a model, the result or a refusal that says what is valid.</summary>
public sealed record AgentReply(bool Ok, string Json);

/// <summary>
/// The tools and tables of the agent layer, from agent.json. That file is written by the Python package
/// (python -m dashatlas.ai.export), so names, descriptions and word lists exist once.
/// </summary>
public sealed partial class AgentTools
{
    private readonly Dictionary<string, AgentTool> _tools;

    internal AgentTools(string assets)
    {
        Tables = Read(Path.Combine(assets, "agent.json"));
        Plots = [.. Read(Path.Combine(assets, "plots.json")).Objs("plots")];
        All = [.. Tables.Objs("tools").Select(t => new AgentTool(t.Str("name")!, t.Str("description")!, t.Obj("parameters")!, t.Is("mutates")))];
        _tools = All.ToDictionary(t => t.Name);
        System = Tables.Str("system")!;
        Words = new Words(Tables.Obj("find")!);
    }

    public IReadOnlyList<AgentTool> All { get; }

    /// <summary>The assistant's instructions: work through the tools, reuse before template before new.</summary>
    public string System { get; }

    internal JsonObject Tables { get; }
    internal IReadOnlyList<JsonObject> Plots { get; }
    internal Words Words { get; }

    internal string[] List(string name) => Tables.Obj("lists")![name].Names();

    private static JsonObject Read(string file) =>
        JsonNode.Parse(File.Exists(file) ? File.ReadAllText(file) : throw new DashException($"{file} is missing: ship the DashAtlas folder beside the DLLs")) as JsonObject ?? [];

    // ---------------------------------------------------------------- arguments
    /// <summary>The arguments as the operation takes them, or a refusal that names the wrong one.</summary>
    internal AgentTool Check(string? op, JsonNode? args, out JsonObject checked_)
    {
        if (op is null || !_tools.TryGetValue(op, out var tool)) throw new DashException($"unknown op {Js.Show(op)}; ops: {Js.Show(_tools.Keys)}");
        if (args is not (null or JsonObject)) throw new DashException($"{op}: the arguments are an object, e.g. {{\"need\": \"...\"}}");
        var given = args as JsonObject ?? [];
        var props = tool.Parameters.Obj("properties")!;
        string[] names = [.. props.Select(p => p.Key)], unknown = [.. given.Select(a => a.Key).Where(k => !props.ContainsKey(k))];
        if (unknown.Length > 0) throw new DashException($"{op}: unknown argument(s) {Js.Show(unknown)}; it takes {Js.Show(names)}");
        checked_ = [];
        foreach (var (k, v) in given)
        {
            if (v is not null) checked_[k] = Coerce(op, k, (JsonObject)props[k]!, v);
            else if (Options((JsonObject)props[k]!).Any(s => s.Str("type") == "null")) checked_[k] = null;
        }
        var got = checked_;
        string[] missing = [.. tool.Parameters["required"].Names().Where(k => !got.ContainsKey(k))];
        if (missing.Length > 0) throw new DashException($"{op}: missing argument(s) {Js.Show(missing)}; it takes {Js.Show(names)}");
        return tool;
    }

    private static IEnumerable<JsonObject> Options(JsonObject schema) => schema.Arr("anyOf") is { } any ? any.OfType<JsonObject>() : [schema];

    private static bool Is(JsonNode v, string type) => type switch
    {
        "integer" => v.Num() is { } d && d == Math.Floor(d) && !v.ToJsonString().Contains('.'),
        "number" => v.Num() is not null,
        "boolean" => v.GetValueKind() is JsonValueKind.True or JsonValueKind.False,
        "string" => v.IsText(),
        "array" => v is JsonArray,
        "object" => v is JsonObject,
        _ => false,
    };

    [GeneratedRegex(@"^-?[0-9]{1,9}$")]
    private static partial Regex WholeNumber();

    [GeneratedRegex(@"^-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]{1,3})?$")]
    private static partial Regex AnyNumber();

    /// <summary>The value as the schema wants it; what a model plainly meant ("12" for 12, one name for a list of one) is taken.</summary>
    private JsonNode Coerce(string op, string name, JsonObject schema, JsonNode v)
    {
        string[] kinds = [.. Options(schema).Select(s => s.Str("type")).OfType<string>()];
        if (Options(schema).FirstOrDefault(s => s.Str("type") is { } t && Is(v, t)) is { } hit)
            return v is JsonArray list && hit.Obj("items") is { } item ? Js.List(list.Select(x => x is null ? null : Coerce(op, name, item, x))) : v.DeepClone();
        if (kinds.Length == 0 || name is "where" or "spec") return v.DeepClone(); // those two also come as JSON text, and say themselves what they take
        string? text = v.IsText() ? v.GetValue<string>().Trim() : null;
        foreach (string t in kinds)
        {
            switch (t)
            {
                case "integer" when v.Num() is { } d && d == Math.Floor(d):
                    return Js.Number(d);
                case "integer" when text is not null && WholeNumber().IsMatch(text):
                    return JsonValue.Create(int.Parse(text, CultureInfo.InvariantCulture));
                case "number" when text is not null && AnyNumber().IsMatch(text):
                    return JsonValue.Create(double.Parse(text, CultureInfo.InvariantCulture));
                case "boolean" when (text ?? v.ToJsonString()).ToLowerInvariant() is "true" or "1":
                    return JsonValue.Create(true);
                case "boolean" when (text ?? v.ToJsonString()).ToLowerInvariant() is "false" or "0":
                    return JsonValue.Create(false);
                case "string" when v.Num() is not null:
                    return JsonValue.Create(v.ToJsonString());
                case "array" or "object" when text?.StartsWith(t == "array" ? '[' : '{') == true:
                    JsonNode? parsed = null;
                    try { parsed = JsonNode.Parse(text); }
                    catch (JsonException) { }
                    if (parsed is not null) return Coerce(op, name, schema, parsed);
                    goto wrong;
                case "array" when v.Num() is not null || text is not null:
                    return Coerce(op, name, schema, new JsonArray(v.DeepClone()));
            }
        }
        wrong:
        var words = Tables.Obj("arg_words")!;
        throw new DashException($"{op}: {name} takes {string.Join(" or ", kinds.Where(words.ContainsKey).Select(t => words.Str(t)))}, not {Js.Show(v)}");
    }
}
