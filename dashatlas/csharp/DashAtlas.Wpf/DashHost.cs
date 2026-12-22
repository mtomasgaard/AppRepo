using System.Diagnostics;
using System.IO;
using System.Text.Json.Nodes;
using System.Windows.Threading;
using Microsoft.Web.WebView2.Core;

namespace DashAtlas.Wpf;

/// <summary>Light or dark, as the host app is.</summary>
public enum DashTheme { Light, Dark }

/// <summary>What the page shows first.</summary>
public sealed record DashStart
{
    /// <summary>Id of the dashboard to open; without one, the first example or an empty canvas.</summary>
    public string? Dashboard { get; init; }
    public DashTheme Theme { get; init; } = DashTheme.Light;
    /// <summary>Allow the developer tools (F12) and the browser's own keys.</summary>
    public bool Debug { get; init; }
}

/// <summary>
/// Puts the dashboard page in a web view and answers it from a <see cref="DashApi"/>. For a host that already makes its own
/// WebView2 controls for its sub-apps; <see cref="DashboardControl"/> does all of it for you.
/// </summary>
/// <remarks>
/// No port: the page is loaded from its folder under a made-up host name that exists only inside this web view, calls are web
/// messages, and large arrays go over in shared memory. Everything here runs on the web view's own thread.
/// </remarks>
public sealed class DashHost : IDisposable
{
    /// <summary>The name the page is served under. ".example" is reserved, so it can never be a real site.</summary>
    public const string HostName = "dashatlas.example";

    private readonly CoreWebView2 _core;
    private readonly PageBridge _bridge;

    private DashHost(CoreWebView2 core, DashApi api, DashStart start)
    {
        _core = core;
        Api = api;
        _bridge = new PageBridge(api, new Channel(core, Dispatcher.CurrentDispatcher));

        var s = core.Settings;
        s.AreDevToolsEnabled = s.AreBrowserAcceleratorKeysEnabled = start.Debug;
        s.IsStatusBarEnabled = false;
        s.IsZoomControlEnabled = false; // Ctrl + wheel belongs to the plots
        s.IsPinchZoomEnabled = false;
        s.IsPasswordAutosaveEnabled = s.IsGeneralAutofillEnabled = false;

        core.WebMessageReceived += OnMessage;
        core.NavigationStarting += OnNavigate;
        core.NewWindowRequested += OnNewWindow;
        core.ContextMenuRequested += OnMenu;
        core.SetVirtualHostNameToFolderMapping(HostName, Path.Combine(api.Options.Assets, "web"), CoreWebView2HostResourceAccessKind.Deny);

        // the file's time is in the address, so a new version of the page is never taken from the browser's cache
        long built = File.GetLastWriteTimeUtc(Path.Combine(api.Options.Assets, "web", "index.html")).Ticks;
        string query = $"?v={built}&theme={start.Theme.ToString().ToLowerInvariant()}";
        if (!string.IsNullOrEmpty(start.Dashboard)) query += "&dashboard=" + Uri.EscapeDataString(start.Dashboard);
        core.Navigate($"https://{HostName}/index.html{query}");
    }

    public DashApi Api { get; }

    /// <summary>Show the dashboard in this web view. Call it on the thread the web view was made on.</summary>
    public static DashHost Attach(CoreWebView2 core, DashApi api, DashStart? start = null) => new(core, api, start ?? new DashStart());

    /// <summary>Open a saved dashboard, or an empty one.</summary>
    public void Open(string? id) => _bridge.Send("dashboard", new JsonObject { ["id"] = id });

    public void SetTheme(DashTheme theme) => _bridge.Send("theme", new JsonObject { ["value"] = theme.ToString().ToLowerInvariant() });

    /// <summary>"dashboard", "library" or "data".</summary>
    public void Show(string view) => _bridge.Send("view", new JsonObject { ["id"] = view });

    private static bool IsOurs(string? uri) => Uri.TryCreate(uri, UriKind.Absolute, out var u) && u.Scheme == "https" && u.Host == HostName;

    private void OnMessage(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (IsOurs(e.Source)) _bridge.Receive(e.WebMessageAsJson);
    }

    /// <summary>The view never leaves the page; a link in a text tile opens in the user's browser.</summary>
    private static void OnNavigate(object? sender, CoreWebView2NavigationStartingEventArgs e)
    {
        if (IsOurs(e.Uri)) return;
        e.Cancel = true;
        if (e.IsUserInitiated) Browse(e.Uri);
    }

    private static void OnNewWindow(object? sender, CoreWebView2NewWindowRequestedEventArgs e)
    {
        e.Handled = true;
        if (e.IsUserInitiated) Browse(e.Uri);
    }

    private static void Browse(string uri)
    {
        if (Uri.TryCreate(uri, UriKind.Absolute, out var u) && u.Scheme is "https" or "http" or "mailto")
            Process.Start(new ProcessStartInfo(u.AbsoluteUri) { UseShellExecute = true })?.Dispose();
    }

    /// <summary>The browser's own menu only where text is edited (cut, copy, paste); tiles have their own.</summary>
    private void OnMenu(object? sender, CoreWebView2ContextMenuRequestedEventArgs e)
    {
        if (!e.ContextMenuTarget.IsEditable && !_core.Settings.AreDevToolsEnabled) e.Handled = true;
    }

    /// <summary>Stop answering. The web view itself belongs to whoever made it.</summary>
    public void Dispose()
    {
        _core.WebMessageReceived -= OnMessage;
        _core.NavigationStarting -= OnNavigate;
        _core.NewWindowRequested -= OnNewWindow;
        _core.ContextMenuRequested -= OnMenu;
        _bridge.Dispose();
    }

    /// <summary>WebView2 as the bridge sees it. Its objects may only be touched on their own thread; the memory they share
    /// may be written from any, so a large answer is copied without holding up the window.</summary>
    private sealed class Channel : IPageChannel
    {
        private readonly CoreWebView2 _core;
        private readonly Dispatcher _ui;

        public Channel(CoreWebView2 core, Dispatcher ui)
        {
            _core = core;
            _ui = ui;
            try
            {
                core.Environment.CreateSharedBuffer(8).Dispose();
                CanPostBytes = true;
            }
            catch (Exception e) when (e is NotImplementedException or System.Runtime.InteropServices.COMException or InvalidCastException)
            {
                CanPostBytes = false; // a WebView2 runtime from before 2023: arrays travel as text
            }
        }

        public bool CanPostBytes { get; }

        public void Post(string json) => _ui.BeginInvoke(() => Quietly(() => _core.PostWebMessageAsJson(json)));

        public void PostBytes(string json, long size, FillBytes fill)
        {
            CoreWebView2SharedBuffer? buffer = null;
            nint at = 0;
            _ui.Invoke(() => Quietly(() =>
            {
                buffer = _core.Environment.CreateSharedBuffer((ulong)size);
                at = buffer.Buffer;
            }));
            if (buffer is null) return;
            unsafe { fill(new Span<byte>((void*)at, checked((int)size))); }
            _ui.BeginInvoke(() =>
            {
                Quietly(() => _core.PostSharedBufferToScript(buffer, CoreWebView2SharedBufferAccess.ReadOnly, json));
                buffer.Dispose(); // our handle; the page's view of the memory lives until the page releases it
            });
        }

        /// <summary>The view can close while an answer is on its way; there is nobody left to tell then.</summary>
        private static void Quietly(Action act)
        {
            try { act(); }
            catch (Exception e) when (e is ObjectDisposedException or InvalidOperationException) { Debug.WriteLine($"DashAtlas: the web view is gone ({e.Message})"); }
        }
    }
}
