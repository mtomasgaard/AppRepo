using System.Windows.Threading;
using Microsoft.Web.WebView2.Core;

namespace DashAtlas.Wpf;

/// <summary>A sub-app of the host whose data lives in its own page: see <see cref="PageSource"/>.</summary>
public static class WebViewSource
{
    /// <summary>Call on the thread of the sub-app's web view. <paramref name="view"/> gives the view while the sub-app is open and
    /// null when it is not; the dashboard then says that the app is closed.</summary>
    public static CallSource Create(string id, string name, Func<CoreWebView2?> view, string description = "")
    {
        var ui = Dispatcher.CurrentDispatcher;
        return new CallSource(id, name, async (method, args, ct) =>
        {
            string answer = await await ui.InvokeAsync(() =>
                (view() ?? throw new DashException("the app is not open")).CallDevToolsProtocolMethodAsync("Runtime.evaluate", PageSource.Request(method, args)),
                DispatcherPriority.Normal, ct);
            return PageSource.Response(answer);
        }) { Description = description };
    }
}
