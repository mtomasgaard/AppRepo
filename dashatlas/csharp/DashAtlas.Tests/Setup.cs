using System.Text.Json.Nodes;

namespace DashAtlas.Tests;

/// <summary>An engine with its own home folder, removed at the end.</summary>
public abstract class EngineTest : IDisposable
{
    protected readonly string Dir = Directory.CreateTempSubdirectory("dashatlas-").FullName;

    protected DashApi Engine(Action<DashOptions>? set = null)
    {
        var o = new DashOptions { Home = Path.Combine(Dir, "home") };
        set?.Invoke(o);
        return new DashApi(o);
    }

    protected string Write(string name, string text)
    {
        string p = Path.Combine(Dir, name);
        File.WriteAllText(p, text);
        return p;
    }

    protected static JsonObject Args(params (string Key, JsonNode? Value)[] kv)
    {
        var o = new JsonObject();
        foreach (var (k, v) in kv) o[k] = v;
        return o;
    }

    /// <summary>The envelope of a call that must fail for a reason the user is told.</summary>
    protected static async Task<string> Refused(DashApi api, string method, JsonObject? args = null)
    {
        var env = JsonNode.Parse((await api.CallAsync(method, args?.ToJsonString())).ToString())!;
        Assert.False((bool)env["ok"]!);
        Assert.Equal("user", (string?)env["error"]!["kind"]);
        return (string)env["error"]!["message"]!;
    }

    protected static JsonObject Doc(string name) => new()
    {
        ["name"] = name, ["pages"] = new JsonArray(new JsonObject { ["id"] = "p1", ["name"] = "One", ["widgets"] = new JsonArray() }),
    };

    public virtual void Dispose()
    {
        Directory.Delete(Dir, true);
        GC.SuppressFinalize(this);
    }
}
