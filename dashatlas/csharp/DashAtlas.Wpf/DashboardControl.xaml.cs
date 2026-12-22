using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Web.WebView2.Core;
using Microsoft.Win32;

namespace DashAtlas.Wpf;

/// <summary>
/// The DashAtlas dashboard as a control:
/// <code>
/// &lt;dash:DashboardControl x:Name="Dash" Theme="Dark" /&gt;
///
/// var options = new DashOptions { Samples = false };
/// options.Sources.Add(new InProcessSource("reservoir", "Reservoir", OpenProject));
/// Dash.Api = new DashApi(options);          // before the control is shown
/// </code>
/// </summary>
/// <remarks>The page loads when the control is first shown, and stays loaded when it leaves the screen (a tab, a page of the
/// host): call <see cref="Dispose"/> when you are done with it.</remarks>
public partial class DashboardControl : UserControl, IDisposable
{
    public static readonly DependencyProperty ThemeProperty = DependencyProperty.Register(nameof(Theme), typeof(DashTheme), typeof(DashboardControl),
        new PropertyMetadata(DashTheme.Light, (d, e) => ((DashboardControl)d).OnTheme((DashTheme)e.NewValue)));

    public static readonly DependencyProperty DashboardProperty = DependencyProperty.Register(nameof(Dashboard), typeof(string), typeof(DashboardControl),
        new PropertyMetadata(null, (d, e) => ((DashboardControl)d).Host?.Open((string?)e.NewValue)));

    private bool _started, _ownsApi;
    private DashApi? _api;

    public DashboardControl()
    {
        InitializeComponent();
        OnTheme(Theme);
        Loaded += async (_, _) => await StartAsync();
    }

    /// <summary>The engine. Set it before the control is shown; without one the control makes its own, with the sample field.</summary>
    public DashApi? Api
    {
        get => _api;
        set => _api = _started ? throw new InvalidOperationException("Set Api before the control is shown.") : value;
    }

    /// <summary>The host's own WebView2 environment, if it has one. All views that share a user data folder must share it.</summary>
    public CoreWebView2Environment? WebViewEnvironment { get; set; }

    /// <summary>Keep the web view off the graphics card (virtual desktops). Has no effect on a <see cref="WebViewEnvironment"/> you pass.</summary>
    public bool DisableGpu { get; set; }

    /// <summary>Allow the developer tools (F12).</summary>
    public bool DebugTools { get; set; }

    public DashTheme Theme
    {
        get => (DashTheme)GetValue(ThemeProperty);
        set => SetValue(ThemeProperty, value);
    }

    /// <summary>Id of the open dashboard. Setting it opens another one; it does not follow what the user opens.</summary>
    public string? Dashboard
    {
        get => (string?)GetValue(DashboardProperty);
        set => SetValue(DashboardProperty, value);
    }

    /// <summary>The running page; null until it has started.</summary>
    public DashHost? Host { get; private set; }

    /// <summary>The page could not start. The control shows the message too.</summary>
    public event Action<Exception>? Failed;

    /// <summary>Start now instead of when the control is first shown.</summary>
    public async Task StartAsync()
    {
        if (_started) return;
        _started = true;
        try
        {
            if (_api is null) (_api, _ownsApi) = (new DashApi(), true);
            _api.PickPaths ??= PickAsync;
            WebViewEnvironment ??= await CoreWebView2Environment.CreateAsync(null, Path.Combine(_api.Options.Home, "WebView2"),
                new CoreWebView2EnvironmentOptions(DisableGpu ? "--disable-gpu" : null));
            await View.EnsureCoreWebView2Async(WebViewEnvironment);
            View.CoreWebView2.ProcessFailed += OnProcessFailed;
            View.CoreWebView2.DOMContentLoaded += (_, _) => View.Visibility = Visibility.Visible; // no white flash
            Host = DashHost.Attach(View.CoreWebView2, _api, new DashStart { Dashboard = Dashboard, Theme = Theme, Debug = DebugTools });
        }
        catch (WebView2RuntimeNotFoundException e)
        {
            Fail("The dashboard needs the Microsoft Edge WebView2 Runtime, which is not installed on this computer.", e);
        }
        catch (Exception e) when (e is System.Runtime.InteropServices.COMException or IOException or UnauthorizedAccessException or ArgumentException or InvalidOperationException)
        {
            Fail($"The dashboard could not start: {e.Message}", e);
        }
    }

    private void Fail(string message, Exception e)
    {
        Problem.Text = message;
        Problem.Visibility = Visibility.Visible;
        Failed?.Invoke(e);
    }

    /// <summary>The page's process ended (out of memory, a crash): load the page again. Unsaved changes are lost.</summary>
    private void OnProcessFailed(object? sender, CoreWebView2ProcessFailedEventArgs e)
    {
        if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited) View.CoreWebView2.Reload();
        else if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited) Fail("The dashboard stopped. Open it again to go on.", new InvalidOperationException(e.Reason.ToString()));
    }

    /// <summary>The page's own background, so nothing flashes while it loads.</summary>
    private void OnTheme(DashTheme t)
    {
        var page = t == DashTheme.Dark ? Color.FromRgb(0x12, 0x11, 0x0F) : Color.FromRgb(0xF6, 0xF5, 0xF1);
        Root.Background = new SolidColorBrush(page);
        Problem.Foreground = t == DashTheme.Dark ? Brushes.WhiteSmoke : Brushes.Black;
        View.DefaultBackgroundColor = System.Drawing.Color.FromArgb(page.R, page.G, page.B);
        Host?.SetTheme(t);
    }

    private Task<IReadOnlyList<string>> PickAsync(PickRequest r, CancellationToken ct) => Dispatcher.InvokeAsync<IReadOnlyList<string>>(() =>
    {
        var owner = Window.GetWindow(this);
        if (r.Folder)
        {
            var d = new OpenFolderDialog();
            return d.ShowDialog(owner) == true ? [d.FolderName] : [];
        }
        var f = new OpenFileDialog { Multiselect = true, Filter = r.Filter };
        return f.ShowDialog(owner) == true ? f.FileNames : [];
    }, System.Windows.Threading.DispatcherPriority.Normal, ct).Task;

    public void Dispose()
    {
        Host?.Dispose();
        Host = null;
        View.Dispose();
        if (_ownsApi) _api?.Dispose();
        GC.SuppressFinalize(this);
    }
}
