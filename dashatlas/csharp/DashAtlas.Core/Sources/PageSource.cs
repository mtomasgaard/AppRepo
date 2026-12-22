using System.Text.Json;
using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>
/// A sub-app whose data lives in its web page: the page sets <c>window.dashSource = (method, params) =&gt; envelope</c>
/// (dashatlas/subapp/dashSource.ts writes it) and the host evaluates that call in the page's own web view.
/// </summary>
/// <remarks>These two functions make and read the DevTools message "Runtime.evaluate", the one WebView2 call that waits for
/// a promise. It runs inside the process of the host; no debugging port is opened.</remarks>
public static class PageSource
{
    /// <summary>Parameters for "Runtime.evaluate".</summary>
    public static string Request(string method, string paramsJson)
    {
        // JSON is a JavaScript literal, apart from two line separators that old engines refuse
        string args = paramsJson.Replace("\u2028", "\\u2028").Replace("\u2029", "\\u2029");
        string js = $"(async () => {{ const f = window.dashSource; if (typeof f !== 'function') throw new Error('the page has no dashSource'); " +
                    $"const r = await f({JsonSerializer.Serialize(method)}, {args}); return typeof r === 'string' ? r : JSON.stringify(r); }})()";
        return new JsonObject { ["expression"] = js, ["awaitPromise"] = true, ["returnByValue"] = true }.ToJsonString();
    }

    /// <summary>The envelope out of the answer to "Runtime.evaluate".</summary>
    public static string Response(string json)
    {
        using var doc = JsonDocument.Parse(json);
        var r = doc.RootElement;
        if (r.TryGetProperty("exceptionDetails", out var x))
        {
            string text = x.TryGetProperty("exception", out var e) && e.TryGetProperty("description", out var d) ? d.GetString() ?? "" : x.TryGetProperty("text", out var t) ? t.GetString() ?? "" : "";
            throw new DashException(text.Split('\n')[0].Replace("Error: ", ""));
        }
        return r.TryGetProperty("result", out var v) && v.TryGetProperty("value", out var s) && s.ValueKind == JsonValueKind.String
            ? s.GetString()! : throw new DashException("the page's dashSource returned nothing");
    }
}
