using System.Collections.Concurrent;
using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>Canvas operations and the assistant (dashatlas/api/endpoints_ai.py, dashatlas/ai/sources.py and service.py).</summary>
public sealed partial class DashApi : ICanvasSources
{
    private readonly Lazy<AgentTools> _agentTools;
    private readonly SemaphoreSlim _asking = new(1);

    // what the projects of the apps offer, for "find" and the checks: metadata only, so a project that is not used stays closed
    private readonly ConcurrentDictionary<(string App, string? Sample, string? Path), AppListing> _listings = new();

    /// <summary>The canvas operations as tools for a model, and the instructions that go with them.</summary>
    public AgentTools AgentTools => _agentTools.Value;

    private void AddAgentEndpoints()
    {
        Register("ai_status", [], (_, _) => Json(new JsonObject
        {
            ["enabled"] = Options.Assistant is not null, ["mode"] = Options.Assistant?.Name ?? "off", ["provider"] = Options.Assistant?.Name, ["label"] = Options.Assistant?.Label,
            ["error"] = null, ["model"] = Options.Assistant?.Model, ["hint"] = Options.Assistant is null ? "The host app has not set up an assistant (DashOptions.Assistant)." : null,
        }));

        Register("ai_ask", ["prompt", "doc", "page"], async (a, ct) =>
        {
            string prompt = a.Str("prompt")?.Trim() is { Length: > 0 } p ? p : throw new DashException("Ask something, e.g. 'add the field oil rate by run next to the map'.");
            var assistant = Options.Assistant ?? throw new DashException("The assistant is not available: the host app has not set one up.");
            await _asking.WaitAsync(ct).ConfigureAwait(false); // one conversation, so one request at a time
            try
            {
                var canvas = await CanvasForAsync(a.Obj("doc"), a.Int("page") ?? 0, ct: ct).ConfigureAwait(false);
                using var one = new SemaphoreSlim(1);
                async Task<AgentReply> Execute(string op, JsonNode? args, CancellationToken t)
                {
                    await one.WaitAsync(t).ConfigureAwait(false); // a model may send several calls at once; they change one document
                    try { return await canvas.CallAsync(op, args, t).ConfigureAwait(false); }
                    finally { one.Release(); }
                }
                var turn = new AssistantTurn($"[Dashboard now]\n{canvas.Summary()}\n\n[Request]\n{prompt}", AgentTools.System, AgentTools.All, Execute);
                string reply;
                try { reply = await assistant.TurnAsync(turn, ct).ConfigureAwait(false); }
                catch (Exception e) when (e is not (DashException or OperationCanceledException)) { throw new DashException($"The assistant is not available: {e.Message}", e); }
                return await Changed(canvas, new JsonObject { ["ops"] = canvas.Log.DeepClone(), ["reply"] = reply }, ct).ConfigureAwait(false);
            }
            finally { _asking.Release(); }
        });

        Register("ai_reset", [], async (_, ct) =>
        {
            if (Options.Assistant is { } assistant) await assistant.ResetAsync(ct).ConfigureAwait(false);
            return w => w.Node(new JsonObject { ["reset"] = true });
        });

        Register("canvas_ops", ["doc", "ops", "page", "keep_going"], async (a, ct) =>
        {
            var canvas = await CanvasForAsync(a.Obj("doc"), a.Int("page") ?? 0, ct: ct).ConfigureAwait(false);
            var (results, failed) = await RunOpsAsync(canvas, a.Arr("ops") ?? throw new DashException("ops is a list: [{\"op\": \"...\", \"args\": {...}}]"), a.Is("keep_going"), ct).ConfigureAwait(false);
            if (failed is not null && !a.Is("keep_going"))
                return w => w.Node(new JsonObject { ["doc"] = a["doc"].Copy(), ["page"] = a.Int("page") ?? 0, ["ok"] = false, ["results"] = results });
            return await Changed(canvas, new JsonObject { ["ok"] = failed is null, ["results"] = results }, ct).ConfigureAwait(false);
        });
    }

    /// <summary>
    /// The canvas operations on a dashboard document, for an assistant, a script or the host itself. Work is done on a copy:
    /// take <see cref="Canvas.Doc"/> when done.
    /// </summary>
    /// <param name="doc">The dashboard, or nothing for a new one.</param>
    /// <param name="page">The page operations act on.</param>
    /// <param name="warn">Told of a source of the dashboard that could not be opened.</param>
    /// <param name="ct">Cancels the call.</param>
    public async Task<Canvas> CanvasForAsync(JsonObject? doc, int page = 0, Action<string>? warn = null, CancellationToken ct = default)
    {
        foreach (var s in doc.Objs("sources"))
        {
            try
            {
                if (s.Str("app") == "file") await EnsureFile(s, ct).ConfigureAwait(false); // imported files are read under the ids the tiles use
                else await ListAsync(s.Str("app") ?? "", s.Text("sample"), s.Text("path"), ct).ConfigureAwait(false);
            }
            catch (DashException e) { warn?.Invoke($"source {Js.Json(s)} could not be opened: {e.Message}"); }
        }
        foreach (var o in _opened.Values.Where(t => t.IsCompletedSuccessfully).Select(t => t.Result)) // what the user opened in the palette
            _listings.TryAdd((o.Source.Id, o.Sample, o.Path), Listing(o.Source.Id, o.Sample, o.Path, o.Datasets.Select(Catalog.Find).OfType<Dataset>(), o.Visuals));
        // the engine's own datasets, then those of the projects: the same order whatever was opened first
        var known = _listings.OrderBy(l => l.Key.App, StringComparer.Ordinal).ThenBy(l => l.Key.Sample, StringComparer.Ordinal).ThenBy(l => l.Key.Path, StringComparer.Ordinal).Select(l => l.Value).ToArray();
        var ofApps = known.SelectMany(l => l.Metas).Select(m => m.Str("id")).ToHashSet();
        var canvas = new Canvas(doc, AgentTools, Catalog.All.Where(d => !ofApps.Contains(d.Id)).Select(d => d.Meta()), page, this);
        foreach (var l in known) canvas.Know(l);
        return canvas;
    }

    /// <summary>Run several operations ([{op, args}]). Stops at the first refusal unless told to go on.</summary>
    /// <returns>One result per step, and the index of the first that was refused.</returns>
    public static async Task<(JsonArray Results, int? Failed)> RunOpsAsync(Canvas canvas, JsonArray steps, bool keepGoing = false, CancellationToken ct = default)
    {
        var results = new JsonArray();
        int? failed = null;
        for (int i = 0; i < steps.Count; i++)
        {
            string? op = (steps[i] as JsonObject).Str("op");
            var r = new JsonObject { ["op"] = op, ["ok"] = true };
            try
            {
                if (op is null) throw new DashException("each step is {\"op\": \"...\", \"args\": {...}}");
                r["result"] = await canvas.RunAsync(op, steps[i]!["args"], ct).ConfigureAwait(false);
            }
            catch (DashException e)
            {
                (r["ok"], r["error"]) = (false, e.Message);
                failed ??= i;
            }
            results.Add((JsonNode)r);
            if (failed is not null && !keepGoing) break;
        }
        return (results, failed);
    }

    /// <summary>The new document, with the sources it uses opened so their datasets draw.</summary>
    private async Task<Action<PayloadWriter>> Changed(Canvas canvas, JsonObject o, CancellationToken ct)
    {
        (o["doc"], o["page"]) = (canvas.Doc.DeepClone(), canvas.Page);
        var problems = new List<string>();
        foreach (var s in canvas.Doc.Objs("sources"))
        {
            try { await EnsureSource(s, ct).ConfigureAwait(false); }
            catch (DashException e) { problems.Add($"source {Js.Json(s)} could not be opened: {e.Message}"); }
        }
        if (problems.Count > 0) o["problems"] = Js.List(problems);
        return w => w.Node(o);
    }

    private static AppListing Listing(string app, string? sample, string? path, IEnumerable<Dataset> sets, IReadOnlyList<JsonObject> visuals) =>
        new(SourceOf(app, sample, path), [.. sets.Select(d => (d.Source == app ? d : d.With(source: app)).Meta())], visuals);

    private async Task<AppListing> ListAsync(string app, string? sample, string? path, CancellationToken ct)
    {
        if (_listings.TryGetValue((app, sample, path), out var known)) return known;
        var source = SourceNamed(app, sample, path);
        var l = await Limited(source.Name, t => source.OpenAsync(sample, path, t), ct).ConfigureAwait(false);
        return _listings[(app, sample, path)] = Listing(app, sample, path, l.Datasets, l.Visuals);
    }

    async Task<IReadOnlyList<JsonObject>> ICanvasSources.AppsAsync(CancellationToken ct) =>
        [.. (await InvokeAsync("source_apps", null, ct).ConfigureAwait(false) as JsonArray ?? []).OfType<JsonObject>()];

    Task<AppListing> ICanvasSources.VisualsAsync(string app, string? sample, string? path, CancellationToken ct) => ListAsync(app, sample, path, ct);

    async Task<Dataset> ICanvasSources.DataAsync(string id, JsonObject? source, CancellationToken ct)
    {
        if (Catalog.Find(id) is null && source is not null) await EnsureSource(source, ct).ConfigureAwait(false);
        return Catalog.Get(id);
    }
}
