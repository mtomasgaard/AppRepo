using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>
/// An example of a sub-app in code: two datasets and three ready-made visuals. The demo window and the tests use it;
/// copy it to start your own.
/// </summary>
public sealed class ReservoirApp
{
    public ReservoirApp() => Source = new InProcessSource("reservoir", "Reservoir", (_, _, _) => Task.FromResult(Open()))
    {
        Description = "Example sub-app: wells and monthly rates",
        Samples = () => [new SourceSample("forecast", "Forecast")],
    };

    public IDashSource Source { get; }

    /// <summary>Another seed gives other rates: set it, then call <see cref="DashApi.RefreshSourceAsync"/>.</summary>
    public int Seed { get; set; } = 1;

    private SourceListing Open()
    {
        var rnd = new Random(Seed);
        string[] names = ["R-1", "R-2", "R-3", "R-4", "R-5", "R-6"];
        const int months = 96;
        var well = new List<string>();
        var date = new List<DateTime>();
        var oil = new List<double>();
        var water = new List<double>();
        var cum = new double[names.Length];
        for (int w = 0; w < names.Length; w++)
        {
            double start = 900 + 1400 * rnd.NextDouble(), decline = 0.012 + 0.02 * rnd.NextDouble(), breakthrough = 18 + 40 * rnd.NextDouble();
            for (int m = 0; m < months; m++)
            {
                double q = start * Math.Exp(-decline * m) * (0.97 + 0.06 * rnd.NextDouble()), cut = 0.9 / (1 + Math.Exp(-(m - breakthrough) / 9));
                well.Add(names[w]);
                date.Add(new DateTime(2018, 1, 1).AddMonths(m));
                oil.Add(q * (1 - cut));
                water.Add(q * cut);
                cum[w] += q * (1 - cut) * 30.4;
            }
        }
        // ids are shared by all apps of the dashboard: start them with your app's name
        var wells = new Dataset("reservoir_wells", "Reservoir: wells", [
            Column.Cat("well", names),
            Column.Num("x", [431_200, 432_050, 432_900, 431_700, 432_600, 433_300], "m"),
            Column.Num("y", [6_521_300, 6_521_900, 6_521_200, 6_520_400, 6_520_100, 6_520_800], "m"),
            Column.Num("cum_oil", cum, "Sm3"),
        ]);
        var rates = new Dataset("reservoir_rates", "Reservoir: monthly rates", [
            Column.Cat("well", well, order: names),
            Column.Date("date", date),
            Column.Num("oil_rate", oil.ToArray(), "Sm3/d"),
            Column.Num("water_rate", water.ToArray(), "Sm3/d"),
        ]);
        return new SourceListing([wells, rates], Visuals.Select(v => (JsonObject)v.DeepClone()).ToArray());
    }

    /// <summary>Plot specs: "plot" is an id of plots.json, "bind" gives each role its columns, w and h are grid cells.</summary>
    private static readonly JsonObject[] Visuals =
    [
        Visual("oil_rates", "Oil rate per well", "line", "reservoir_rates", 14, 10, new JsonObject { ["x"] = "date", ["y"] = new JsonArray("oil_rate"), ["series"] = "well" }),
        Visual("well_map", "Well map", "map", "reservoir_wells", 10, 10, new JsonObject { ["x"] = "x", ["y"] = "y", ["color"] = "cum_oil", ["size"] = "cum_oil", ["label"] = "well" }),
        Visual("cum_oil", "Cumulative oil per well", "bar", "reservoir_wells", 12, 9, new JsonObject { ["category"] = "well", ["value"] = "cum_oil" }),
    ];

    private static JsonObject Visual(string id, string name, string plot, string dataset, int w, int h, JsonObject bind) =>
        new() { ["id"] = id, ["name"] = name, ["plot"] = plot, ["dataset"] = dataset, ["bind"] = bind, ["w"] = w, ["h"] = h };

    /// <summary>A dashboard with the three visuals. It records its source, so opening it opens the app's data.</summary>
    public static JsonObject Dashboard()
    {
        (int X, int Y, int W, int H)[] at = [(0, 0, 14, 11), (14, 0, 10, 11), (0, 11, 24, 9)];
        var widgets = new JsonArray();
        for (int i = 0; i < Visuals.Length; i++)
        {
            var v = Visuals[i];
            widgets.Add(new JsonObject
            {
                ["id"] = $"v{i + 1:000}", ["kind"] = "plot", ["x"] = at[i].X, ["y"] = at[i].Y, ["w"] = at[i].W, ["h"] = at[i].H,
                ["title"] = v["name"]!.DeepClone(), ["plot"] = v["plot"]!.DeepClone(), ["dataset"] = v["dataset"]!.DeepClone(), ["bind"] = v["bind"]!.DeepClone(),
                ["opts"] = new JsonObject(), ["origin"] = $"app:reservoir/forecast/{v["id"]}",
            });
        }
        return new JsonObject
        {
            ["name"] = "Reservoir demo", ["description"] = "Visuals of a sub-app written in C#.",
            ["sources"] = new JsonArray(new JsonObject { ["app"] = "reservoir", ["sample"] = "forecast" }),
            ["pages"] = new JsonArray(new JsonObject { ["id"] = "p1", ["name"] = "Overview", ["widgets"] = widgets }),
        };
    }
}
