using System.Windows;
using DashAtlas.Copilot;
using DashAtlas.Wpf;

namespace DashAtlas.Demo;

public partial class MainWindow : Window
{
    private readonly DashApi _api;
    private readonly ProcessChannel? _python;
    private readonly ReservoirApp _reservoir = new();

    public MainWindow()
    {
        InitializeComponent();
        var options = new DashOptions();
        options.Sources.Add(_reservoir.Source);
        // LogAtlas and SimAtlas projects, when a Python environment has them: set DASHATLAS_PYTHON to its python.exe
        if (Environment.GetEnvironmentVariable("DASHATLAS_PYTHON") is { Length: > 0 } python)
        {
            _python = ProcessSource.Python(python);
            foreach (var s in ProcessSource.PythonApps(_python)) options.Sources.Add(s);
        }
        // the Assistant panel, with the same variable as the Python version: copilot, or scripted (a stand-in without a model)
        options.Assistant = Environment.GetEnvironmentVariable("DASHATLAS_AI") switch
        {
            "copilot" => new CopilotAssistant(options),
            "scripted" => new ScriptedAssistant(),
            _ => null,
        };
        _api = new DashApi(options);
        _api.DashboardSaved += id => Dispatcher.BeginInvoke(() => Status.Text = $"Saved {id}");
        Dash.Api = _api;
        Closed += (_, _) =>
        {
            Dash.Dispose();
            _api.Dispose();
            _python?.Dispose();
        };
    }

    private void OnReservoir(object sender, RoutedEventArgs e)
    {
        _api.Dashboards.Save(ReservoirApp.Dashboard(), "reservoir-demo");
        Dash.Host?.Open("reservoir-demo");
    }

    private async void OnNewRates(object sender, RoutedEventArgs e)
    {
        _reservoir.Seed++;
        await _api.RefreshSourceAsync(_reservoir.Source.Id);
        Status.Text = $"Rates of forecast {_reservoir.Seed}";
    }

    private void OnTheme(object sender, RoutedEventArgs e) => Dash.Theme = Dash.Theme == DashTheme.Dark ? DashTheme.Light : DashTheme.Dark;
}
