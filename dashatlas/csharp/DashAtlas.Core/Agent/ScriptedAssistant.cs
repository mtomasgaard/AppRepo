using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>
/// Stands in for a model, offline, for tests and demos: "heading Field review; oil rate per well; theme ember; arrange 2".
/// Each part is a command, or else a need: "find" is asked and the first candidate taken, reuse before template.
/// </summary>
public sealed partial class ScriptedAssistant : IAssistant
{
    public string Name => "scripted";
    public string Label => "Scripted (offline, no model)";
    public string? Model => null;

    [GeneratedRegex(@"^(?:heading|title)\s+(.+)|^theme\s+(\w+)|^(arrange)(?:\s+(\d))?|^layout\s+(free|packed|layered)|^(?:new )?page\s+(.+)", RegexOptions.IgnoreCase)]
    private static partial Regex Command();

    public async Task<string> TurnAsync(AssistantTurn turn, CancellationToken ct)
    {
        var done = new List<string>();
        async Task<JsonObject?> Try(string op, JsonObject args, string? say)
        {
            var r = await turn.Execute(op, args, ct).ConfigureAwait(false);
            var o = JsonNode.Parse(r.Json) as JsonObject;
            if (!r.Ok) done.Add(o.Str("error")!);
            else if (say is not null) done.Add(say);
            return r.Ok ? o : null;
        }
        foreach (string part in turn.Prompt.Split("[Request]", 2)[^1].Split([';', '\n'], StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries))
        {
            var g = Command().Match(part).Groups;
            if (g[1].Success) await Try("add_heading", new JsonObject { ["text"] = g[1].Value }, $"heading {Js.Show(g[1].Value)}").ConfigureAwait(false);
            else if (g[2].Success) await Try("set_theme", new JsonObject { ["palette"] = g[2].Value.ToLowerInvariant() }, $"theme {g[2].Value.ToLowerInvariant()}").ConfigureAwait(false);
            else if (g[3].Success) await Try("arrange", new JsonObject { ["columns"] = g[4].Success ? g[4].Value : "2" }, "arranged").ConfigureAwait(false);
            else if (g[5].Success) await Try("set_page_layout", new JsonObject { ["layout"] = g[5].Value.ToLowerInvariant() }, $"{g[5].Value.ToLowerInvariant()} layout").ConfigureAwait(false);
            else if (g[6].Success) await Try("add_page", new JsonObject { ["name"] = g[6].Value }, $"page {Js.Show(g[6].Value)}").ConfigureAwait(false);
            else if (await Try("find", new JsonObject { ["need"] = part, ["limit"] = 3 }, null).ConfigureAwait(false) is { } found)
            {
                var reuse = found.Objs("1_reuse").FirstOrDefault();
                var template = found.Objs("2_template").FirstOrDefault();
                // a model judges what fits; this stand-in takes the app's visual unless a template matches clearly better
                var pick = reuse is not null && (template is null || reuse.Num("score") >= template.Num("score") - 0.5) ? reuse : template;
                if (pick is null) done.Add($"{Js.Show(part)}: no app visual or library plot fits; a custom plot would be needed");
                else await Try(pick.Obj("call").Str("op")!, pick.Obj("call").Obj("args").CopyObj(), $"{(pick == reuse ? "reused" : "template")}: {pick.Str("name")}").ConfigureAwait(false);
            }
        }
        return done.Count > 0 ? "Done: " + string.Join("; ", done) : "Nothing to do.";
    }

    public Task ResetAsync(CancellationToken ct) => Task.CompletedTask;

    public void Dispose() { }
}
