using System.Text.Json.Nodes;

namespace DashAtlas.Tests;

public class DataTests : EngineTest
{
    [Fact]
    public void ColumnsTakeTheSmallestTypeThatHoldsThem()
    {
        Assert.Equal("f4", Column.Num("a", [1, double.NaN, 3]).Dtype);
        Assert.Equal("f8", Column.Num("utm", [6_721_300.5, 6_721_301.25]).Dtype);
        Assert.Equal("u1", Column.Cat("w", ["a", "b"]).Dtype);
        Assert.Equal("i2", Column.Cat("w", Enumerable.Range(0, 300).Select(i => $"W-{i}")).Dtype);
        var n = Column.Num("a", [1, double.NaN, 3]);
        Assert.Equal((1.0, 3.0, 1), (n.Min, n.Max, n.Missing));
    }

    [Fact]
    public void CategoriesSortTheWayPeopleRead()
    {
        var c = Column.Cat("well", ["A-10", "A-2", null, "B-1", "A-2", ""]);
        Assert.Equal(["A-2", "A-10", "B-1"], c.Labels);
        Assert.Equal([1, 0, -1, 2, 0, -1], c.Data!.ToCodes());
        var o = Column.Cat("phase", ["water", "oil"], order: ["oil", "gas", "water"]);
        Assert.Equal(["oil", "gas", "water"], o.Labels);
        Assert.Equal([2, 0], o.Data!.ToCodes());
    }

    [Fact]
    public async Task ADatasetFolderReadsBack()
    {
        var ds = new Dataset("t", "T", [
            Column.Num("a", [1, double.NaN, 3], "m", "Depth"), Column.Cat("b", ["x", null, "y"]),
            Column.Date("c", [new DateTime(2020, 1, 1), null, new DateTime(2021, 6, 30)]), Column.Num("big", [6.7e6, 6.8e6, 6.9e6]),
        ]) { Source = "sample", Description = "æøå" };
        await ds.WriteFolderAsync(Path.Combine(Dir, "t"));
        var back = Dataset.ReadFolder(Path.Combine(Dir, "t"));
        Assert.Equal(ds.Meta().ToJsonString(), back.Meta().ToJsonString());
        var v = await back.LoadAsync(["big", "a"]);
        Assert.Equal([6.7e6, 6.8e6, 6.9e6], v[0].Values<double>().ToArray());
        Assert.True(float.IsNaN(v[1].Values<float>()[1]));
    }

    [Fact]
    public void ABrokenFolderSaysSo()
    {
        Directory.CreateDirectory(Path.Combine(Dir, "x"));
        Write("x/dataset.json", """{"format": "dashatlas-dataset/1", "id": "x", "rows": 1, "columns": [{"name": "a", "kind": "num", "dtype": "f4", "file": "../../secret"}]}""");
        Assert.Contains("outside the folder", Assert.Throws<DashException>(() => Dataset.ReadFolder(Path.Combine(Dir, "x"))).Message);
        Assert.Throws<DashException>(() => new Dataset("d", "d", [Column.Num("a", [1.0]), Column.Num("b", [1.0, 2.0])]));
        Assert.Throws<DashException>(() => new Dataset("d", "d", [Column.Num("a", [1.0]), Column.Num("a", [2.0])]));
    }

    [Fact]
    public async Task ArraysTravelInTheJsonOrBesideIt()
    {
        using var api = Engine(o =>
        {
            o.Samples = false;
            o.Datasets.Add(new Dataset("big", "Big", [
                Column.NumFloat("v", Enumerable.Range(0, 100_001).Select(i => i * 0.5f).ToArray()), Column.Cat("few", new int[100_001], ["one"]),
                Column.Num("last", Enumerable.Range(0, 100_001).Select(i => 6e6 + i).ToArray()),
            ]));
        });
        var inline = await api.CallAsync("dataset_columns", """{"id": "big", "columns": ["v"]}""");
        Assert.Empty(inline.Blobs);
        byte[] b = Convert.FromBase64String((string)JsonNode.Parse(inline.ToString())!["result"]!["columns"]!["v"]!["$nd"]!["b64"]!);
        Assert.Equal(100_001 * 4, b.Length);
        Assert.Equal(50_000f, BitConverter.ToSingle(b, 400_000));

        var aside = await api.CallAsync("dataset_columns", """{"id": "big"}""", aside: true);
        Assert.Equal(3, aside.Blobs.Count);
        Assert.True(aside.Json.Length < 500);
        byte[] all = new byte[aside.BlobBytes];
        aside.CopyBlobs(all);
        var cols = JsonNode.Parse(aside.ToString())!["result"]!["columns"]!;
        int at = (int)cols["last"]!["$nd"]!["at"]!;
        Assert.Equal(0, at % 8);
        Assert.Equal(6e6 + 100_000, BitConverter.ToDouble(all, at + 800_000));
    }

    [Fact]
    public async Task WrongCallsAreRefusedInWords()
    {
        using var api = Engine();
        Assert.Contains("Unknown API method 'nope'", await Refused(api, "nope"));
        Assert.Contains("unexpected parameter(s) x", await Refused(api, "datasets", Args(("x", 1))));
        Assert.Contains("'id' is missing", await Refused(api, "dataset_columns"));
        Assert.Contains("no dataset 'zz'", await Refused(api, "dataset_columns", Args(("id", "zz"))));
        Assert.Contains("no column 'zz'", await Refused(api, "dataset_columns", Args(("id", "wells"), ("columns", new JsonArray("zz")))));
        Assert.Contains("cannot be removed", await Refused(api, "dataset_remove", Args(("id", "wells"))));
        Assert.Contains("bad dashboard id", await Refused(api, "dashboard_load", Args(("id", "../etc"))));
    }

    [Fact]
    public async Task AHostCanAddItsOwnMethod()
    {
        using var api = Engine(o => o.Samples = false);
        api.Register("host_ping", ["n"], (a, _) => Task.FromResult<Action<PayloadWriter>>(w => w.Json.WriteNumberValue((int)a["n"]! + 1)));
        Assert.Equal(42, (int)(await api.InvokeAsync("host_ping", Args(("n", 41))))!);
    }
}
