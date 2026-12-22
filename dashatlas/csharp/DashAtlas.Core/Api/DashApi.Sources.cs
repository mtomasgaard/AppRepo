using System.Collections.Concurrent;
using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>Data and visuals of the sub-apps (dashatlas/api/endpoints_sources.py).</summary>
public sealed partial class DashApi
{
    private sealed record Opened(IDashSource Source, string? Sample, string? Path, string[] Datasets, JsonObject[] Visuals);

    private readonly ConcurrentDictionary<string, Task<Opened>> _opened = new();

    private void AddSourceEndpoints()
    {
        // samples are asked for here, not in app_info: a sub-app may have to start first. The page names the one it needs.
        Register("source_apps", ["app"], async (a, ct) =>
        {
            string? only = Text(a, "app");
            var list = await Task.WhenAll(Options.Sources.Where(s => only is null || s.Id == only).Select(async s =>
            {
                var o = new JsonObject { ["id"] = s.Id, ["name"] = s.Name, ["description"] = s.Description, ["available"] = true };
                try
                {
                    var samples = await Limited(s.Name, s.SamplesAsync, ct).ConfigureAwait(false);
                    o["samples"] = new JsonArray([.. samples.Select(x => new JsonObject { ["id"] = x.Id, ["name"] = x.Name })]);
                }
                catch (DashException e) // one broken app must not hide the others
                {
                    (o["available"], o["samples"], o["error"]) = (false, new JsonArray(), e.Message);
                }
                return o;
            })).ConfigureAwait(false);
            return w => w.Node(new JsonArray([.. list]));
        });

        Register("source_open", ["app", "sample", "path"], async (a, ct) =>
        {
            var o = await OpenSource(Need(a, "app"), Text(a, "sample"), Text(a, "path"), ct).ConfigureAwait(false);
            return w => w.Node(new JsonArray([.. o.Datasets.Select(id => Catalog.Get(id).Meta())]));
        }, mutates: true);

        Register("source_visuals", ["app", "sample", "path"], async (a, ct) =>
        {
            var o = await OpenSource(Need(a, "app"), Text(a, "sample"), Text(a, "path"), ct).ConfigureAwait(false);
            return w => w.Node(new JsonObject { ["source"] = SourceOf(o.Source.Id, o.Sample, o.Path), ["datasets"] = Strings(o.Datasets), ["visuals"] = new JsonArray([.. o.Visuals.Select(v => v.DeepClone())]) });
        }, mutates: true);
    }

    /// <summary>A source as dashboards record it.</summary>
    private static JsonObject SourceOf(string app, string? sample, string? path)
    {
        var o = new JsonObject { ["app"] = app };
        if (sample is not null) o["sample"] = sample;
        if (path is not null) o["path"] = path;
        return o;
    }

    private Task EnsureSource(JsonObject src, CancellationToken ct) =>
        Text(src, "app") == "file" ? EnsureFile(src, ct) : OpenSource(Text(src, "app") ?? "", Text(src, "sample"), Text(src, "path"), ct);

    private IDashSource SourceNamed(string app, string? sample, string? path)
    {
        var source = Options.Sources.FirstOrDefault(s => s.Id == app) ??
            throw new DashException(Options.Sources.Count == 0 ? $"the app '{app}' is not connected here" : $"the app '{app}' is not connected here; connected: {string.Join(", ", Options.Sources.Select(s => s.Id).Order(StringComparer.Ordinal))}");
        return sample is null && path is null ? throw new DashException("give a sample id or a path") : source;
    }

    /// <summary>Open a source once. Calls that come while it opens wait for the same answer; a failure is tried again next time.</summary>
    private async Task<Opened> OpenSource(string app, string? sample, string? path, CancellationToken ct)
    {
        var source = SourceNamed(app, sample, path);
        string key = $"{app}|{sample}|{path}";
        while (true)
        {
            var mine = new TaskCompletionSource<Opened>(TaskCreationOptions.RunContinuationsAsynchronously);
            var task = _opened.GetOrAdd(key, mine.Task);
            if (task == mine.Task)
            {
                try
                {
                    var o = await ReadSource(source, sample, path, null, ct).ConfigureAwait(false);
                    mine.SetResult(o);
                    return o;
                }
                catch (Exception e)
                {
                    _opened.TryRemove(key, out _);
                    mine.SetException(e);
                    _ = mine.Task.Exception; // seen, whether or not anyone waited for it
                    throw;
                }
            }
            var known = await task.WaitAsync(ct).ConfigureAwait(false);
            if (Array.TrueForAll(known.Datasets, id => Catalog.Find(id) is not null)) return known;
            _opened.TryRemove(new KeyValuePair<string, Task<Opened>>(key, task)); // a dataset was removed: open it again
        }
    }

    private async Task<Opened> ReadSource(IDashSource source, string? sample, string? path, Opened? before, CancellationToken ct)
    {
        var listing = await Limited(source.Name, t => source.OpenAsync(sample, path, t), ct).ConfigureAwait(false);
        var sets = listing.Datasets.Select(d => d.Source == source.Id ? d : d.With(source: source.Id)).ToArray();
        foreach (var d in sets)
            if (Catalog.Find(d.Id) is not null && !(before?.Datasets.Contains(d.Id) ?? false))
                throw new DashException($"{source.Name}: the dataset id '{d.Id}' is already in use. Ids are shared by all apps and projects, so start them with the app and the project.");
        foreach (string gone in before?.Datasets.Except(sets.Select(d => d.Id)) ?? []) Catalog.Remove(gone);
        foreach (var d in sets) Catalog.Put(d);
        string[] ids = sets.Select(d => d.Id).ToArray();
        DatasetsChanged?.Invoke([.. ids.Union(before?.Datasets ?? [])]);
        return new Opened(source, sample, path, ids, [.. listing.Visuals]);
    }

    /// <summary>
    /// The data of a sub-app has changed: read what is open of it again. The page then redraws the tiles that use it.
    /// </summary>
    /// <param name="app">The source's id.</param>
    /// <param name="ct">Cancels the call.</param>
    public async Task RefreshSourceAsync(string app, CancellationToken ct = default)
    {
        foreach (var key in _listings.Keys.Where(k => k.App == app)) _listings.TryRemove(key, out _);
        foreach (var (key, task) in _opened.ToArray())
        {
            if (!task.IsCompletedSuccessfully || task.Result.Source.Id != app) continue;
            var o = await ReadSource(task.Result.Source, task.Result.Sample, task.Result.Path, task.Result, ct).ConfigureAwait(false);
            _opened[key] = Task.FromResult(o);
            PageIsStale?.Invoke([.. o.Datasets.Union(task.Result.Datasets)]);
        }
    }
}
