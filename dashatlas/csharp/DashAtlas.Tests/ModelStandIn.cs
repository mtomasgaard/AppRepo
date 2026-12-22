using System.Collections.Concurrent;
using System.Net;
using System.Net.Sockets;
using System.Text.Json.Nodes;

namespace DashAtlas.Tests;

/// <summary>
/// An OpenAI-compatible chat endpoint on localhost that answers from a fixed script. For tests only; the same as
/// tests/model_stand_in.py, which says more. "#fail" in the request answers with an error, "#slow" waits.
/// </summary>
internal sealed class ModelStandIn : IDisposable
{
    private readonly HttpListener _http = new();
    private int _n;

    public string Url { get; }
    public ConcurrentQueue<(JsonNode Body, string? Key)> Requests { get; } = new();

    public ModelStandIn()
    {
        using (var free = new TcpListener(IPAddress.Loopback, 0))
        {
            free.Start();
            Url = $"http://localhost:{((IPEndPoint)free.LocalEndpoint).Port}/";
        }
        _http.Prefixes.Add(Url);
        _http.Start();
        _ = Task.Run(async () =>
        {
            while (_http.IsListening)
            {
                HttpListenerContext c;
                try { c = await _http.GetContextAsync(); }
                catch (Exception e) when (e is HttpListenerException or ObjectDisposedException) { return; }
                _ = Task.Run(async () =>
                {
                    try { await Answer(c); }
                    catch (Exception e) when (e is HttpListenerException or IOException or ObjectDisposedException) { /* the caller has gone */ }
                });
            }
        });
    }

    private async Task Answer(HttpListenerContext c)
    {
        if (c.Request.HttpMethod == "GET")
        {
            await Send(c, 200, new JsonObject { ["object"] = "list", ["data"] = new JsonArray(new JsonObject { ["id"] = "stand-in", ["object"] = "model" }) });
            return;
        }
        var body = JsonNode.Parse(await new StreamReader(c.Request.InputStream).ReadToEndAsync())!;
        Requests.Enqueue((body, c.Request.Headers["Authorization"]));
        var messages = body["messages"]!.AsArray();
        string asked = messages.Last(m => m!["role"]!.ToString() == "user")!["content"]!.ToString();
        if (asked.Contains("#fail"))
        {
            await Send(c, 400, new JsonObject { ["error"] = new JsonObject { ["message"] = "the stand-in was told to fail", ["type"] = "invalid_request_error" } });
            return;
        }
        if (asked.Contains("#slow")) await Task.Delay(6000);
        var (calls, text) = Next(messages);
        int turn = Interlocked.Increment(ref _n);
        var delta = new JsonObject { ["role"] = "assistant", ["content"] = text };
        if (calls.Length > 0)
            delta["tool_calls"] = new JsonArray([.. calls.Select((t, i) => new JsonObject
            {
                ["index"] = i, ["id"] = $"call_{turn}_{i}", ["type"] = "function", ["function"] = new JsonObject { ["name"] = t.Name, ["arguments"] = t.Args.ToJsonString() },
            })]);
        string end = calls.Length > 0 ? "tool_calls" : "stop";
        var usage = new JsonObject { ["prompt_tokens"] = 10, ["completion_tokens"] = 5, ["total_tokens"] = 15 };
        if (body["stream"]?.GetValue<bool>() != true)
        {
            await Send(c, 200, new JsonObject { ["id"] = "x", ["object"] = "chat.completion", ["created"] = 1, ["model"] = "stand-in", ["usage"] = usage, ["choices"] = new JsonArray(new JsonObject { ["index"] = 0, ["message"] = delta, ["finish_reason"] = end }) });
            return;
        }
        c.Response.ContentType = "text/event-stream";
        await using var w = new StreamWriter(c.Response.OutputStream);
        JsonObject Chunk(JsonArray choices) => new() { ["id"] = "x", ["object"] = "chat.completion.chunk", ["created"] = 1, ["model"] = "stand-in", ["choices"] = choices };
        await w.WriteAsync($"data: {Chunk([new JsonObject { ["index"] = 0, ["delta"] = delta, ["finish_reason"] = null }]).ToJsonString()}\n\n");
        await w.WriteAsync($"data: {Chunk([new JsonObject { ["index"] = 0, ["delta"] = new JsonObject(), ["finish_reason"] = end }]).ToJsonString()}\n\n");
        var last = Chunk([]);
        last["usage"] = usage;
        await w.WriteAsync($"data: {last.ToJsonString()}\n\ndata: [DONE]\n\n");
    }

    private static ((string Name, JsonNode Args)[] Calls, string? Text) Next(JsonArray messages)
    {
        int last = messages.Select((m, i) => (m, i)).Last(x => x.m!["role"]!.ToString() == "user").i;
        var results = messages.Skip(last).Where(m => m!["role"]!.ToString() == "tool").Select(m => m!["content"]!.ToString()).ToArray();
        switch (results.Length)
        {
            case 0: return ([("add_heading", new JsonObject { ["text"] = "Field review" }), ("find", new JsonObject { ["need"] = "oil rate per well over time" })], null);
            case 2:
                var found = JsonNode.Parse(results.First(r => r.Contains("2_template")))!;
                var call = (found["1_reuse"]!.AsArray().FirstOrDefault() ?? found["2_template"]![0])!["call"]!;
                return ([(call["op"]!.ToString(), call["args"]!), ("set_theme", new JsonObject { ["palette"] = "nope" })], null);
            case 4: return ([("set_theme", new JsonObject { ["palette"] = "jewel" }), ("validate", new JsonObject())], null);
            default: return ([], $"Done after {results.Length} calls; {results.Count(r => JsonNode.Parse(r) is JsonObject o && o["error"] is not null)} refused.");
        }
    }

    private static async Task Send(HttpListenerContext c, int status, JsonNode body)
    {
        c.Response.StatusCode = status;
        c.Response.ContentType = "application/json";
        await using var w = new StreamWriter(c.Response.OutputStream);
        await w.WriteAsync(body.ToJsonString());
    }

    public void Dispose() => _http.Close();
}
