using System.Runtime.InteropServices;

namespace DashAtlas.Copilot;

/// <summary>
/// Which model answers and where its runtime is. The same environment variables as the Python version. A key is never
/// stored: <see cref="ByokKeyVariable"/> is the NAME of the environment variable that holds it.
/// </summary>
public sealed record CopilotSettings
{
    /// <summary>Model id; null takes the provider's default.</summary>
    public string? Model { get; init; }

    /// <summary>The Copilot runtime; null looks beside the app, where the SDK's build step puts it, then for "copilot" on PATH.</summary>
    public string? Runtime { get; init; }

    /// <summary>The runtime's own folder; null takes ai\copilot-home in the engine's home folder. Never ~/.copilot.</summary>
    public string? Home { get; init; }

    /// <summary>A company model endpoint in place of GitHub Copilot.</summary>
    public string? ByokUrl { get; init; }

    /// <summary>openai, azure, anthropic or ollama.</summary>
    public string ByokType { get; init; } = "openai";

    public string? ByokKeyVariable { get; init; }
    public string? AzureVersion { get; init; }

    /// <summary>How long one request may take.</summary>
    public TimeSpan Timeout { get; init; } = TimeSpan.FromMinutes(5);

    /// <summary>
    /// DASHATLAS_AI_MODEL, DASHATLAS_COPILOT_CLI (or COPILOT_CLI_PATH), DASHATLAS_AI_BYOK_URL, _TYPE, _KEY_ENV, _AZURE_VERSION
    /// and DASHATLAS_AI_TIMEOUT (seconds).
    /// </summary>
    public static CopilotSettings FromEnvironment()
    {
        static string? Env(string name) => Environment.GetEnvironmentVariable(name) is { Length: > 0 } v ? v : null;
        return new CopilotSettings
        {
            Model = Env("DASHATLAS_AI_MODEL"),
            Runtime = Env("DASHATLAS_COPILOT_CLI") ?? Env("COPILOT_CLI_PATH"),
            ByokUrl = Env("DASHATLAS_AI_BYOK_URL"),
            ByokType = Env("DASHATLAS_AI_BYOK_TYPE") ?? "openai",
            ByokKeyVariable = Env("DASHATLAS_AI_BYOK_KEY_ENV"),
            AzureVersion = Env("DASHATLAS_AI_BYOK_AZURE_VERSION"),
            Timeout = double.TryParse(Env("DASHATLAS_AI_TIMEOUT"), System.Globalization.CultureInfo.InvariantCulture, out double s) && s > 0 ? TimeSpan.FromSeconds(s) : TimeSpan.FromMinutes(5),
        };
    }

    /// <summary>The runtime to start, or null; <paramref name="looked"/> says where it was looked for.</summary>
    public string? FindRuntime(out string looked)
    {
        if (Runtime is { } set)
        {
            looked = set;
            return File.Exists(set) ? Path.GetFullPath(set) : null;
        }
        string exe = OperatingSystem.IsWindows() ? "copilot.exe" : "copilot";
        string os = OperatingSystem.IsWindows() ? "win" : OperatingSystem.IsMacOS() ? "osx" : "linux";
        string beside = Path.Combine(AppContext.BaseDirectory, "runtimes", $"{os}-{RuntimeInformation.OSArchitecture.ToString().ToLowerInvariant()}", "native", exe);
        looked = $"{beside}, {exe} on PATH";
        if (File.Exists(beside)) return beside;
        return (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries)
            .Select(d => Path.Combine(d.Trim('"'), exe)).FirstOrDefault(File.Exists);
    }
}
