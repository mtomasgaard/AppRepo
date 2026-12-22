using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>Datasets and dashboards (dashatlas/api/endpoints_data.py).</summary>
public sealed partial class DashApi
{
    private void AddDataEndpoints()
    {
        Register("app_info", [], (_, _) => Json(new JsonObject
        {
            ["name"] = "DashAtlas", ["version"] = Version, ["backend"] = "dotnet", ["desktop"] = PickPaths is not null, ["home"] = Options.Home,
            ["apps"] = new JsonArray([.. Options.Sources.Select(s => new JsonObject { ["id"] = s.Id, ["name"] = s.Name, ["description"] = s.Description, ["available"] = true })]),
            ["datasets"] = Catalog.All.Count,
            ["importTypes"] = Strings(TableFile.Extensions.Select(e => e.TrimStart('.'))),
        }));

        Register("datasets", [], (_, _) => Json(new JsonArray([.. Catalog.All.Select(d => d.Meta())])));

        Register("dataset_columns", ["id", "columns"], async (a, ct) =>
        {
            var ds = Catalog.Get(Need(a, "id"));
            string[] names = a["columns"] is JsonArray c ? c.Select(n => n?.ToString() ?? "").ToArray() : ds.Columns.Select(x => x.Name).ToArray();
            foreach (string n in names) ds.Column(n); // an unknown name is refused before anything is read
            var values = await Limited(ds.Name, t => ds.LoadAsync(names, t), ct).ConfigureAwait(false);
            return w =>
            {
                w.Json.WriteStartObject();
                w.Json.WriteString("id", ds.Id);
                w.Json.WriteNumber("rows", ds.Rows);
                w.Json.WriteStartObject("columns");
                for (int i = 0; i < names.Length; i++)
                {
                    w.Json.WritePropertyName(names[i]);
                    w.Nd(values[i]);
                }
                w.Json.WriteEndObject();
                w.Json.WriteEndObject();
            };
        });

        Register("dataset_import", ["path", "name"], async (a, ct) =>
        {
            string path = Expand(Need(a, "path"));
            string? name = Text(a, "name");
            // a file that is already imported is read again into the same dataset
            var known = Catalog.All.FirstOrDefault(d => d.Source == "import" && SamePath(d.Path, path));
            string stem = Path.GetFileNameWithoutExtension(path);
            var ds = await Task.Run(() => TableFile.Read(path, known?.Id ?? Catalog.Slug(name ?? stem), name ?? known?.Name ?? stem), ct).ConfigureAwait(false);
            ds = known is null ? Catalog.Add(ds) : Catalog.Put(ds);
            DatasetsChanged?.Invoke([ds.Id]);
            return w => w.Node(ds.Meta());
        }, mutates: true);

        Register("dataset_remove", ["id"], (a, _) =>
        {
            var ds = Catalog.Get(Need(a, "id"));
            if (ds.Source == "sample") throw new DashException("sample datasets cannot be removed");
            Catalog.Remove(ds.Id);
            DatasetsChanged?.Invoke([ds.Id]);
            return Json(new JsonObject { ["id"] = ds.Id });
        }, mutates: true);

        Register("dashboards_list", [], (_, _) => Json(Dashboards.List()));

        Register("dashboard_load", ["id"], async (a, ct) =>
        {
            var doc = Dashboards.Load(Need(a, "id"));
            var missing = new JsonArray();
            // the files and apps the dashboard uses are opened first; what cannot be is listed, not thrown
            var opened = (doc["sources"] as JsonArray ?? []).OfType<JsonObject>().Select(async s =>
            {
                try { await EnsureSource(s, ct).ConfigureAwait(false); return null; }
                catch (DashException e)
                {
                    var m = (JsonObject)s.DeepClone();
                    m["error"] = e.Message;
                    return m;
                }
            }).ToArray();
            foreach (var m in await Task.WhenAll(opened).ConfigureAwait(false)) if (m is not null) missing.Add(m);
            if (missing.Count > 0) doc["missingSources"] = missing;
            return w => w.Node(doc);
        }, mutates: true);

        Register("dashboard_save", ["doc", "id"], (a, _) =>
        {
            var (id, path) = Dashboards.Save(a["doc"] as JsonObject ?? throw new DashException("a dashboard needs a list of pages"), Text(a, "id"));
            DashboardSaved?.Invoke(id);
            return Json(new JsonObject { ["id"] = id, ["path"] = path });
        }, mutates: true);

        Register("dashboard_delete", ["id"], (a, _) =>
        {
            string id = Need(a, "id");
            Dashboards.Delete(id);
            return Json(new JsonObject { ["id"] = id });
        }, mutates: true);

        Register("pick_path", ["kind", "fileTypes"], async (a, ct) =>
        {
            string kind = Text(a, "kind") ?? "files";
            if (kind is not ("folder" or "files")) throw new DashException("kind must be 'folder' or 'files'");
            var types = (a["fileTypes"] as JsonArray ?? []).Select(t => t?.ToString() ?? "").ToArray();
            var paths = PickPaths is null ? [] : await PickPaths(new PickRequest(kind == "folder", types), ct).ConfigureAwait(false);
            return w => w.Node(new JsonObject { ["paths"] = Strings(paths) });
        });
    }

    /// <summary>A dashboard's file source {app: "file", path, id, name} under the id its tiles use.</summary>
    private async Task EnsureFile(JsonObject src, CancellationToken ct)
    {
        if (Text(src, "id") is not { } id || Text(src, "path") is not { } raw) throw new DashException("a file source has an id and a path");
        string path = Expand(raw);
        if (Catalog.Find(id) is { } have)
        {
            if (have.Source == "import") return; // the same data, or a newer import the user chose for it
            throw new DashException($"{Path.GetFileName(path)}: the id '{id}' belongs to another dataset");
        }
        var ds = await Task.Run(() => TableFile.Read(path, id, Text(src, "name") ?? Path.GetFileNameWithoutExtension(path)), ct).ConfigureAwait(false);
        Catalog.Put(ds);
        DatasetsChanged?.Invoke([ds.Id]);
    }

    private static string Expand(string path) =>
        path.StartsWith('~') ? Environment.GetFolderPath(Environment.SpecialFolder.UserProfile) + path[1..] : path;

    private static bool SamePath(string? a, string b) =>
        a is not null && string.Equals(Path.GetFullPath(a), Path.GetFullPath(b), OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal);
}
