using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using DashAtlas;

/// <summary>
/// "canvas FILE OP [JSON]": build and edit a dashboard file from a shell, for agents and scripts on a machine without
/// Python. Answers {"ok": true, "result"} or {"ok": false, "error"} (exit code 1). The file is written when something changed.
/// </summary>
internal static class CanvasCommand
{
    private const string Usage = "canvas FILE OP [JSON | @file | -]  (OP: an operation, or new, batch, install, ops, help OP)";

    public static async Task<int> Run(string[] args)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        bool force = args.Contains("--force"), keepGoing = args.Contains("--keep-going");
        args = [.. args.Where(a => a is not ("--force" or "--keep-going"))];
        try
        {
            if (args is ["ops" or "help"] or ["help", _]) args = ["-", .. args];
            if (args.Length < 2) throw new DashException(Usage);
            return Say(true, await Do(args[0], args[1], args.ElementAtOrDefault(2), force, keepGoing));
        }
        catch (DashException e) { return Say(false, e.Message); }
        catch (JsonException e) { return Say(false, $"arguments are not JSON: {e.Message}"); }
    }

    private static int Say(bool ok, JsonNode? what)
    {
        var o = new JsonObject { ["ok"] = ok, [ok ? "result" : "error"] = what };
        Console.WriteLine(o.ToJsonString(new JsonSerializerOptions { WriteIndented = true, Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping }));
        return ok ? 0 : 1;
    }

    private static async Task<JsonNode?> Do(string file, string op, string? arg, bool force, bool keepGoing)
    {
        var options = new DashOptions();
        using var python = Environment.GetEnvironmentVariable("DASHATLAS_PYTHON") is { Length: > 0 } exe ? ProcessSource.Python(exe) : null;
        if (python is not null) foreach (var s in ProcessSource.PythonApps(python)) options.Sources.Add(s);
        using var api = new DashApi(options);
        string title = System.Globalization.CultureInfo.InvariantCulture.TextInfo.ToTitleCase(Path.GetFileNameWithoutExtension(file).Replace('_', ' ').Replace('-', ' '));
        var tools = api.AgentTools.All;
        JsonObject About(AgentTool t) => new() { ["op"] = t.Name, ["about"] = t.Description, ["parameters"] = t.Parameters.DeepClone(), ["changes"] = t.Mutates };

        switch (op)
        {
            case "ops":
                return new JsonObject(tools.Select(t => KeyValuePair.Create(t.Name, (JsonNode?)t.Description)));
            case "help" when arg is null:
                return new JsonObject { ["usage"] = Usage, ["ops"] = new JsonObject(tools.Select(t => KeyValuePair.Create(t.Name, (JsonNode?)t.Description.Split("\n\n")[0].Replace('\n', ' ')))) };
            case "help" when api.AgentTools.Plots.Any(p => p["id"]?.ToString() == arg):
                return await (await api.CanvasForAsync(null)).RunAsync("describe_plot", new JsonObject { ["plot"] = arg });
            case "help":
                return About(tools.FirstOrDefault(t => t.Name == arg) ?? throw new DashException($"no op '{arg}'; ops: {string.Join(", ", tools.Select(t => t.Name))}. Plots: describe_plot"));
            case "new":
                if (File.Exists(file) && !force) throw new DashException($"{file} exists (add --force to start over)");
                string name = arg is null ? title : Args(arg) is JsonObject o ? o["name"]?.ToString() ?? title : arg;
                Write(file, new JsonObject { ["format"] = "dashatlas/1", ["name"] = name, ["description"] = "", ["pages"] = new JsonArray(new JsonObject { ["id"] = "p1", ["name"] = "Overview", ["widgets"] = new JsonArray() }), ["calc"] = new JsonArray(), ["filters"] = new JsonArray() });
                return new JsonObject { ["file"] = file, ["name"] = name };
            case "install":
                var saved = Read(file) ?? throw new DashException($"{file} does not exist yet");
                var r = api.Dashboards.Save(saved, saved["id"]?.ToString());
                if (saved["id"]?.ToString() != r.Id) // the file keeps the id, so installing again updates the same dashboard
                {
                    saved["id"] = r.Id;
                    Write(file, saved);
                }
                return new JsonObject { ["installed"] = new JsonObject { ["id"] = r.Id, ["path"] = r.Path }, ["home"] = options.Home };
        }
        var doc = Read(file) ?? new JsonObject { ["format"] = "dashatlas/1", ["name"] = title };
        var canvas = await api.CanvasForAsync(doc, (int?)doc["page"] ?? 0, m => Console.Error.WriteLine(new JsonObject { ["warning"] = m }.ToJsonString()));
        string before = canvas.Doc.ToJsonString();
        JsonNode? result;
        if (op == "batch")
        {
            var steps = Args(arg ?? "-") as JsonArray ?? throw new DashException("batch takes a JSON list: [{\"op\": \"...\", \"args\": {...}}, ...]");
            var (results, failed) = await DashApi.RunOpsAsync(canvas, steps, keepGoing);
            if (failed is { } i && !keepGoing) // all or nothing: the file is left as it was
                throw new DashException($"step {i} ({results[i]!["op"]}) failed: {results[i]!["error"]}. Nothing was saved: fix that step and send the whole batch again (--keep-going saves the steps that work).");
            result = results;
        }
        else
        {
            // a bare word is the first argument the op needs: describe_plot kpi, find "oil rate per well"
            string? first = tools.FirstOrDefault(t => t.Name == op)?.Parameters["required"]?.AsArray().FirstOrDefault()?.ToString();
            result = await canvas.RunAsync(op, arg is not null && arg != "-" && arg.TrimStart() is not (['{' or '[' or '@', ..]) && first is not null ? new JsonObject { [first] = arg } : Args(arg));
        }
        if (canvas.Doc.ToJsonString() != before || canvas.Page != ((int?)doc["page"] ?? 0))
        {
            canvas.Doc["page"] = canvas.Page;
            Write(file, canvas.Doc);
        }
        return result;
    }

    private static JsonNode? Args(string? s) => s switch
    {
        null or "" => null,
        "-" => JsonNode.Parse(Console.In.ReadToEnd()),
        ['@', ..] => JsonNode.Parse(File.ReadAllText(s[1..])),
        _ => s.TrimStart() is ['{' or '[', ..] ? JsonNode.Parse(s) : JsonValue.Create(s),
    };

    private static JsonObject? Read(string file) => File.Exists(file) ? JsonNode.Parse(File.ReadAllText(file)) as JsonObject : null;

    private static void Write(string file, JsonObject doc)
    {
        if (Path.GetDirectoryName(Path.GetFullPath(file)) is { } dir) Directory.CreateDirectory(dir);
        File.WriteAllText(file, doc.ToJsonString(new JsonSerializerOptions { WriteIndented = true, Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping }));
    }
}
