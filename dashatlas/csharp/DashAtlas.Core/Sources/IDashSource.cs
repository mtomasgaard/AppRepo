using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>A project, case or model an app can open for the dashboard.</summary>
public sealed record SourceSample(string Id, string Name);

/// <summary>What a source offers: datasets, and ready-made visuals (plot specs) on them. See docs/INTEGRATION.md.</summary>
public sealed record SourceListing(IReadOnlyList<Dataset> Datasets, IReadOnlyList<JsonObject> Visuals);

/// <summary>
/// A sub-app that contributes data and visuals to the dashboard. Nothing of its window or page is used.
/// </summary>
/// <remarks>
/// Ready-made ones: <see cref="InProcessSource"/> (the data is in this process), <see cref="CallSource"/>
/// (the sub-app answers dash_info, dash_manifest and dash_columns), <see cref="ProcessSource"/> (the same over
/// stdin / stdout) and <see cref="FolderSource"/> (dataset folders on disk).
/// </remarks>
public interface IDashSource
{
    /// <summary>Short id, recorded in dashboards: keep it stable.</summary>
    string Id { get; }
    string Name { get; }
    string Description { get; }

    /// <summary>The projects to choose from. Asked when the user opens the list, so it may take a moment.</summary>
    Task<IReadOnlyList<SourceSample>> SamplesAsync(CancellationToken ct = default);

    /// <summary>Open one of the samples, or a path. Values are read later, column by column.</summary>
    Task<SourceListing> OpenAsync(string? sample, string? path, CancellationToken ct = default);
}

/// <summary>The data is in this process: the host builds datasets and visuals in code.</summary>
public sealed class InProcessSource(string id, string name, Func<string?, string?, CancellationToken, Task<SourceListing>> open) : IDashSource
{
    public string Id => id;
    public string Name => name;
    public string Description { get; init; } = "";
    /// <summary>The choices; one called after the app when there is nothing to choose.</summary>
    public Func<IReadOnlyList<SourceSample>>? Samples { get; init; }

    public Task<IReadOnlyList<SourceSample>> SamplesAsync(CancellationToken ct = default) =>
        Task.FromResult(Samples?.Invoke() ?? [new SourceSample("default", name)]);

    public Task<SourceListing> OpenAsync(string? sample, string? path, CancellationToken ct = default) => open(sample, path, ct);
}

/// <summary>
/// Dataset folders on disk (written by <see cref="Dataset.WriteFolderAsync"/> or the Python engine). Each sub-folder of
/// <paramref name="root"/> with datasets in it is a sample; an optional visuals.json beside them holds the plot specs.
/// </summary>
public sealed class FolderSource(string id, string name, string root) : IDashSource
{
    public string Id => id;
    public string Name => name;
    public string Description { get; init; } = "";

    public Task<IReadOnlyList<SourceSample>> SamplesAsync(CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<SourceSample>>(!Directory.Exists(root) ? [] :
            Directory.EnumerateDirectories(root).Where(d => Folders(d).Any()).Order(StringComparer.Ordinal)
                .Select(d => new SourceSample(Path.GetFileName(d), Path.GetFileName(d))).ToArray());

    public Task<SourceListing> OpenAsync(string? sample, string? path, CancellationToken ct = default) => Task.Run(() =>
    {
        if (sample is not null && Path.GetFileName(sample) != sample) throw new DashException($"'{sample}' is not a sample of {name}");
        string dir = path ?? Path.Combine(root, sample ?? "");
        var sets = Directory.Exists(dir) ? Folders(dir).Select(f => Dataset.ReadFolder(f).With(source: id)).ToArray() : [];
        if (sets.Length == 0) throw new DashException($"{dir}: no datasets");
        string file = Path.Combine(dir, "visuals.json");
        var visuals = File.Exists(file) ? (JsonNode.Parse(File.ReadAllText(file)) as JsonArray ?? []).OfType<JsonObject>().ToArray() : [];
        return new SourceListing(sets, visuals);
    }, ct);

    private static IEnumerable<string> Folders(string dir) =>
        Directory.EnumerateDirectories(dir).Where(d => File.Exists(Path.Combine(d, "dataset.json"))).Order(StringComparer.Ordinal);
}
