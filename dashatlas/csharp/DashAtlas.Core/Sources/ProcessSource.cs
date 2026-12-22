using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>
/// A child process that answers calls as one JSON object per line: {"id", "method", "params"} in, the envelope with
/// that id out. No port. Started at the first call, and again if it has stopped.
/// </summary>
public sealed class ProcessChannel(string fileName, IReadOnlyList<string> arguments) : IDisposable
{
    private readonly object _gate = new();
    private readonly SemaphoreSlim _write = new(1, 1);
    private Running? _run;
    private int _next;
    private bool _disposed;

    public string? WorkingDirectory { get; init; }
    public IReadOnlyDictionary<string, string>? Environment { get; init; }

    private sealed class Running
    {
        public required Process Process;
        public readonly ConcurrentDictionary<int, TaskCompletionSource<string>> Waiting = new();
        public readonly StringBuilder Errors = new();
        public Task ErrorsRead = Task.CompletedTask;
        public volatile bool Stopped;

        public void Stop(string why)
        {
            Stopped = true;
            foreach (int id in Waiting.Keys)
                if (Waiting.TryRemove(id, out var w)) w.TrySetException(new DashException(why));
        }
    }

    public async Task<string> CallAsync(string method, string paramsJson, CancellationToken ct = default)
    {
        var run = Start();
        int id = Interlocked.Increment(ref _next);
        var done = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        run.Waiting[id] = done;
        string line = new JsonObject { ["id"] = id, ["method"] = method, ["params"] = paramsJson }.ToJsonString();
        await _write.WaitAsync(ct).ConfigureAwait(false);
        try
        {
            await run.Process.StandardInput.WriteLineAsync(line.AsMemory(), ct).ConfigureAwait(false);
            await run.Process.StandardInput.FlushAsync(ct).ConfigureAwait(false);
        }
        catch (IOException) { run.Stop(await WhyAsync(run).ConfigureAwait(false)); }
        finally { _write.Release(); }
        if (run.Stopped) run.Stop(await WhyAsync(run).ConfigureAwait(false)); // it ended between the start and the registration
        await using var _ = ct.Register(() => { if (run.Waiting.TryRemove(id, out var w)) w.TrySetCanceled(ct); }).ConfigureAwait(false);
        return await done.Task.ConfigureAwait(false);
    }

    /// <summary>Why it stopped: its last error line. That line can arrive after the end of the output, so wait for it a moment.</summary>
    private async Task<string> WhyAsync(Running run)
    {
        await Task.WhenAny(run.ErrorsRead, Task.Delay(1000)).ConfigureAwait(false);
        string err;
        lock (run.Errors) err = run.Errors.ToString().Trim();
        string last = err.Length == 0 ? "" : ": " + err.Split('\n')[^1].Trim();
        return $"{Path.GetFileName(fileName)} stopped{last}";
    }

    private Running Start()
    {
        lock (_gate)
        {
            ObjectDisposedException.ThrowIf(_disposed, this);
            if (_run is { Stopped: false } ok) return ok;
            var psi = new ProcessStartInfo(fileName)
            {
                RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false, CreateNoWindow = true,
                StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
                WorkingDirectory = WorkingDirectory ?? "",
            };
            foreach (string a in arguments) psi.ArgumentList.Add(a);
            foreach (var (k, v) in Environment ?? new Dictionary<string, string>()) psi.Environment[k] = v;
            psi.Environment["PYTHONIOENCODING"] = "utf-8";
            Process p;
            try { p = Process.Start(psi)!; }
            catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException) { throw new DashException($"could not start {fileName} ({e.Message})", e); }
            var run = new Running { Process = p };
            run.ErrorsRead = Task.Run(async () =>
            {
                while (await p.StandardError.ReadLineAsync().ConfigureAwait(false) is { } l)
                    lock (run.Errors)
                    {
                        if (run.Errors.Length > 20_000) run.Errors.Remove(0, 10_000);
                        run.Errors.Append(l).Append('\n');
                    }
            });
            _ = Task.Run(async () =>
            {
                try
                {
                    while (await p.StandardOutput.ReadLineAsync().ConfigureAwait(false) is { } l)
                        if (IdOf(l) is { } id && run.Waiting.TryRemove(id, out var w)) w.TrySetResult(l);
                }
                finally { run.Stop(await WhyAsync(run).ConfigureAwait(false)); }
            });
            return _run = run;
        }
    }

    /// <summary>The id of an answer, without reading the rest of a line that can be megabytes long.</summary>
    private static int? IdOf(string line)
    {
        var head = Encoding.UTF8.GetBytes(line.Length > 64 ? line[..64] : line);
        var r = new Utf8JsonReader(head, isFinalBlock: false, default);
        try
        {
            if (r.Read() && r.TokenType == JsonTokenType.StartObject && r.Read() && r.ValueTextEquals("id") && r.Read() && r.TokenType == JsonTokenType.Number) return r.GetInt32();
            return JsonNode.Parse(line)?["id"]?.GetValue<int>();
        }
        catch (Exception e) when (e is JsonException or InvalidOperationException or FormatException) { return null; }
    }

    public void Dispose()
    {
        lock (_gate)
        {
            _disposed = true;
            if (_run is not { } run) return;
            try
            {
                run.Process.StandardInput.Close(); // the process ends when its input does
                if (!run.Process.WaitForExit(1500)) run.Process.Kill(entireProcessTree: true);
            }
            catch (Exception e) when (e is InvalidOperationException or IOException or System.ComponentModel.Win32Exception) { }
            run.Process.Dispose();
            _run = null;
        }
    }
}

/// <summary>Sources behind a child process that speaks the sub-app contract over stdin / stdout.</summary>
public static class ProcessSource
{
    public static CallSource Create(string id, string name, ProcessChannel channel, string description = "", JsonObject? extra = null) =>
        new(id, name, channel.CallAsync) { Description = description, Extra = extra };

    /// <summary>LogAtlas and SimAtlas projects, read by the Python packages: one Python process for both, started when
    /// one of them is first used. Needs a Python environment with dashatlas and the app installed.</summary>
    public static IReadOnlyList<IDashSource> PythonApps(ProcessChannel channel) =>
    [
        Create("simatlas", "SimAtlas", channel, "Simulation results: maps, 3D, time series, wells, sections, ensembles", new JsonObject { ["app"] = "simatlas" }),
        Create("logatlas", "LogAtlas", channel, "Well logs: maps, log viewer, crossplots, 3D, petrophysics", new JsonObject { ["app"] = "logatlas" }),
    ];

    /// <summary>The channel to a Python environment (its python.exe).</summary>
    public static ProcessChannel Python(string python, string? workingDirectory = null) =>
        new(python, ["-m", "dashatlas", "--stdio"]) { WorkingDirectory = workingDirectory };
}
