using System.Text.Json.Nodes;

namespace DashAtlas.Tests;

public class DashboardTests : EngineTest
{
    [Fact]
    public async Task SaveListLoadDelete()
    {
        using var api = Engine();
        string? saved = null;
        api.DashboardSaved += id => saved = id;
        int examples = ((JsonArray)(await api.InvokeAsync("dashboards_list"))!).Count;
        Assert.True(examples >= 4);
        var r = await api.InvokeAsync("dashboard_save", Args(("doc", Doc("Mitt felt: ÆØÅ"))));
        Assert.Equal("mitt-felt", (string?)r!["id"]);
        Assert.Equal("mitt-felt", saved);
        var list = (JsonArray)(await api.InvokeAsync("dashboards_list"))!;
        Assert.Equal(examples + 1, list.Count);
        Assert.Equal(("mitt-felt", "user"), ((string?)list[0]!["id"], (string?)list[0]!["source"]));
        var doc = await api.InvokeAsync("dashboard_load", Args(("id", "mitt-felt")));
        Assert.Equal("Mitt felt: ÆØÅ", (string?)doc!["name"]);
        await api.InvokeAsync("dashboard_delete", Args(("id", "mitt-felt")));
        Assert.Contains("not one of your dashboards", await Refused(api, "dashboard_delete", Args(("id", "field-overview"))));
    }

    [Fact]
    public async Task ANewDashboardNeverReplacesAnother()
    {
        using var api = Engine();
        async Task<string> Save(string? id = null) => (string)(await api.InvokeAsync("dashboard_save", Args(("doc", Doc("Untitled dashboard")), ("id", id))))!["id"]!;
        Assert.Equal("untitled-dashboard", await Save());
        Assert.Equal("untitled-dashboard-2", await Save());
        Assert.Equal("untitled-dashboard", await Save("untitled-dashboard"));
    }

    [Fact]
    public async Task ASavedExampleHidesTheOriginalUntilItIsDeleted()
    {
        using var api = Engine();
        var doc = (JsonObject)(await api.InvokeAsync("dashboard_load", Args(("id", "field-overview"))))!;
        doc["name"] = "Mine";
        await api.InvokeAsync("dashboard_save", Args(("doc", doc), ("id", "field-overview")));
        Assert.Equal("Mine", (string?)(await api.InvokeAsync("dashboard_load", Args(("id", "field-overview"))))!["name"]);
        await api.InvokeAsync("dashboard_delete", Args(("id", "field-overview")));
        Assert.Equal("Field overview", (string?)(await api.InvokeAsync("dashboard_load", Args(("id", "field-overview"))))!["name"]);
    }

    [Fact]
    public async Task AnImportedFileTravelsWithItsDashboard()
    {
        using var api = Engine();
        string f = Write("Test wells.csv", "well,oil\nA,1\nB,2\n");
        var meta = (await api.InvokeAsync("dataset_import", Args(("path", f))))!;
        Assert.Equal("test_wells", (string?)meta["id"]);
        var doc = Doc("With a file");
        doc["sources"] = new JsonArray(new JsonObject { ["app"] = "file", ["path"] = f, ["id"] = "test_wells", ["name"] = "Test wells" });
        string id = (string)(await api.InvokeAsync("dashboard_save", Args(("doc", doc))))!["id"]!;

        File.WriteAllText(f, "well,oil\nA,1\nB,2\nC,3\n"); // read again: the same dataset, new rows
        Assert.Equal(3, (int)(await api.InvokeAsync("dataset_import", Args(("path", f))))!["rows"]!);
        Assert.Equal("test_wells", Assert.Single(api.Catalog.All, d => d.Source == "import").Id);

        await api.InvokeAsync("dataset_remove", Args(("id", "test_wells"))); // another session: opening brings it back
        Assert.Null((await api.InvokeAsync("dashboard_load", Args(("id", id))))!["missingSources"]);
        Assert.Equal(3, api.Catalog.Get("test_wells").Rows);

        await api.InvokeAsync("dataset_remove", Args(("id", "test_wells")));
        File.Delete(f); // gone: said, not thrown
        var missing = (await api.InvokeAsync("dashboard_load", Args(("id", id))))!["missingSources"]!;
        Assert.Contains("not found", (string?)missing[0]!["error"]);
    }

    [Fact]
    public async Task TwoFilesOfOneNameGetTheirOwnIds()
    {
        using var api = Engine();
        Directory.CreateDirectory(Path.Combine(Dir, "b"));
        await api.InvokeAsync("dataset_import", Args(("path", Write("rates.csv", "a\n1\n"))));
        Assert.Equal("rates_2", (string?)(await api.InvokeAsync("dataset_import", Args(("path", Write("b/rates.csv", "a\n1\n")))))!["id"]);
    }
}
