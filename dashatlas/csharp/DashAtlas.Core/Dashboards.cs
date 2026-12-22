using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>
/// Dashboard documents as JSON files: read-only examples, and the user's own in a folder. The same files the Python
/// engine reads and writes. A user dashboard with the id of an example hides it (saving an example keeps your copy).
/// </summary>
public sealed partial class Dashboards(string? examples, string folder)
{
    public const string Format = "dashatlas/1";

    /// <summary>Where the user's dashboards are written.</summary>
    public string Folder => folder;

    [GeneratedRegex("^[a-z0-9][a-z0-9_-]{0,63}$")]
    private static partial Regex Id();

    private static string Check(string id) =>
        Id().IsMatch(id) ? id : throw new DashException($"bad dashboard id '{id}' (lower-case letters, digits, - and _)");

    public JsonArray List()
    {
        var all = new Dictionary<string, JsonObject>();
        foreach (var (dir, source) in new[] { (examples, "example"), (folder, "user") })
        {
            if (dir is null || !Directory.Exists(dir)) continue;
            foreach (string f in Directory.EnumerateFiles(dir, "*.json").Order(StringComparer.Ordinal))
            {
                string id = Path.GetFileNameWithoutExtension(f);
                if (!Id().IsMatch(id)) continue;
                JsonObject? doc = null;
                try { doc = JsonNode.Parse(File.ReadAllText(f)) as JsonObject; }
                catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { }
                if (doc is null) continue; // not a dashboard, or being written
                var entry = new JsonObject
                {
                    ["id"] = id, ["name"] = Text(doc, "name") is { Length: > 0 } n ? n : id, ["source"] = source, ["description"] = Text(doc, "description") ?? "",
                    ["pages"] = (doc["pages"] as JsonArray)?.Count ?? 0,
                    ["modified"] = (File.GetLastWriteTimeUtc(f) - DateTime.UnixEpoch).TotalMilliseconds,
                };
                if (source == "user" && all.ContainsKey(id)) entry["shadows"] = true;
                all[id] = entry;
            }
        }
        return new JsonArray([.. all.Values.OrderBy(e => (string?)e["source"] != "user").ThenBy(e => ((string)e["name"]!).ToLowerInvariant(), StringComparer.Ordinal)]);
    }

    public JsonObject Load(string id)
    {
        Check(id);
        foreach (string? dir in new[] { folder, examples })
        {
            if (dir is null) continue;
            string f = Path.Combine(dir, id + ".json");
            if (!File.Exists(f)) continue;
            JsonObject? doc;
            try { doc = JsonNode.Parse(File.ReadAllText(f)) as JsonObject; }
            catch (JsonException e) { throw new DashException($"dashboard '{id}' is not valid JSON ({e.Message})", e); }
            if (doc is null) throw new DashException($"dashboard '{id}' is not a JSON object");
            doc["id"] = id;
            return doc;
        }
        throw new DashException($"no dashboard '{id}'");
    }

    /// <summary>Write a dashboard. Without an id it gets one from its name, and never replaces another.</summary>
    public (string Id, string Path) Save(JsonObject doc, string? id = null)
    {
        if (doc["pages"] is not JsonArray) throw new DashException("a dashboard needs a list of pages");
        Directory.CreateDirectory(folder);
        if (!string.IsNullOrEmpty(id)) Check(id);
        else
        {
            string stem = Catalog.Slug(Text(doc, "name") ?? "", "dashboard", '-');
            stem = stem.Length > 48 ? stem[..48].TrimEnd('-') : stem;
            id = stem;
            for (int k = 2; File.Exists(Path.Combine(folder, id + ".json")); k++) id = $"{stem}-{k}";
        }
        var o = (JsonObject)doc.DeepClone();
        o["format"] = Format;
        o["id"] = id;
        o["saved"] = DateTime.Now.ToString("yyyy-MM-ddTHH:mm:ss", CultureInfo.InvariantCulture);
        string path = Path.Combine(folder, id + ".json"), tmp = Path.Combine(folder, $".{id}.json.tmp");
        File.WriteAllText(tmp, o.ToJsonString(Dataset.Indented)); // written whole, then renamed: a crash never leaves half a file
        File.Move(tmp, path, overwrite: true);
        return (id, path);
    }

    public void Delete(string id)
    {
        string f = Path.Combine(folder, Check(id) + ".json");
        if (!File.Exists(f)) throw new DashException($"'{id}' is not one of your dashboards (examples cannot be deleted)");
        File.Delete(f);
    }

    private static string? Text(JsonObject o, string key) => Dataset.Str(o, key);
}
