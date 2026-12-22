namespace DashAtlas;

/// <summary>How the engine is set up. Every value has a working default.</summary>
public sealed class DashOptions
{
    /// <summary>The apps that contribute data and visuals, in the order the user sees them.</summary>
    public IList<IDashSource> Sources { get; } = [];

    /// <summary>Datasets that are there from the start (the host's own tables, for instance).</summary>
    public IList<Dataset> Datasets { get; } = [];

    /// <summary>Load the sample field and the example dashboards. Turn this off in your own app.</summary>
    public bool Samples { get; set; } = true;

    /// <summary>Where the user's dashboards are kept: DASHATLAS_HOME, else %LOCALAPPDATA%\DashAtlas (the folder the
    /// Python version uses too).</summary>
    public string Home { get; set; } = DefaultHome();

    /// <summary>Extra read-only dashboards that ship with the host (a folder of JSON files); used when <see cref="Samples"/> is off.</summary>
    public string? ExamplesFolder { get; set; }

    /// <summary>The folder with web\index.html, samples and plots.json: "DashAtlas" beside this DLL.</summary>
    public string Assets { get; set; } = Path.Combine(Path.GetDirectoryName(typeof(DashOptions).Assembly.Location) is { Length: > 0 } d ? d : AppContext.BaseDirectory, "DashAtlas");

    /// <summary>How long a sub-app may take to open a project or to send columns before the tile says so.</summary>
    public TimeSpan SourceTimeout { get; set; } = TimeSpan.FromMinutes(2);

    /// <summary>
    /// The model behind the page's Assistant panel; none leaves the panel off. DashAtlas.Copilot has one for the GitHub
    /// Copilot SDK. The engine disposes it.
    /// </summary>
    public IAssistant? Assistant { get; set; }

    private static string DefaultHome()
    {
        if (Environment.GetEnvironmentVariable("DASHATLAS_HOME") is { Length: > 0 } e) return e;
        return OperatingSystem.IsWindows()
            ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DashAtlas")
            : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".dashatlas");
    }
}
