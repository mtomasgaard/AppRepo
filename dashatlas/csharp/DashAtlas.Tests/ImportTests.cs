using System.IO.Compression;
using System.Text;

namespace DashAtlas.Tests;

public class ImportTests : EngineTest
{
    private Dataset Csv(string text, string name = "t.csv") => TableFile.Read(Write(name, text), "t", "t");
    private static double Day(int y, int m, int d) => (new DateTime(y, m, d) - DateTime.UnixEpoch).TotalMilliseconds;
    private static double[] Values(Dataset ds, string col) => ds.Column(col).Data!.ToDoubles();

    [Fact]
    public void KindsFollowTheContent()
    {
        var ds = Csv("Well,Date,Oil rate,Comment,On\nA-1,2020-01-01,100.5,ok,true\nA-2,2020-02-01,,\"say \"\"hi\"\", now\",false\n\nA-1,2020-03-01,90,ok,true\n");
        Assert.Equal("cat,date,num,cat,cat", string.Join(',', ds.Columns.Select(c => DashAtlas.Column.KindName(c.Kind))));
        Assert.Equal(3, ds.Rows);
        Assert.Equal([100.5, double.NaN, 90], Values(ds, "Oil rate"));
        Assert.Equal(Day(2020, 2, 1), Values(ds, "Date")[1]);
        Assert.Contains("say \"hi\", now", ds.Column("Comment").Labels!);
        Assert.Equal(["false", "true"], ds.Column("On").Labels);
    }

    [Fact]
    public void ANorwegianExcelCsv()
    {
        string p = Path.Combine(Dir, "n.csv");
        File.WriteAllBytes(p, Encoding.Latin1.GetBytes("Brønn;Dato;Startdato;Rate\r\nÅ-1;x;31.12.2020;1234,5\r\nÅ-2;y;01.02.2021;-0,25\r\n"));
        var ds = TableFile.Read(p, "n", "n");
        Assert.Equal(["Å-1", "Å-2"], ds.Column("Brønn").Labels);
        Assert.Equal([1234.5, -0.25], Values(ds, "Rate"));
        Assert.Equal([Day(2020, 12, 31), Day(2021, 2, 1)], Values(ds, "Startdato"));
    }

    [Theory]
    [InlineData("01/02/2020|13/02/2020", 2020, 2, 1)] // 13 can only be a day
    [InlineData("01/02/2020|02/13/2020", 2020, 1, 2)]
    [InlineData("01/01/2020|01/02/2020|01/03/2020", 2020, 1, 1)] // a monthly series
    [InlineData("1 JAN 2020|1 FEB 2020", 2020, 1, 1)]
    [InlineData("01-Mar-20|01-Apr-20", 2020, 3, 1)]
    [InlineData("Jan 2020|Feb 2020", 2020, 1, 1)]
    [InlineData("2020-05|2020-06", 2020, 5, 1)]
    [InlineData("2020/05/03|2020/06/03", 2020, 5, 3)]
    [InlineData("03.05.2020|04.05.2020", 2020, 5, 3)]
    public void DatesInTheStylesPeopleUse(string texts, int y, int m, int d)
    {
        var ds = Csv("date;v\n" + string.Join('\n', texts.Split('|').Select(t => t + ";1")));
        Assert.Equal(ColumnKind.Date, ds.Column("date").Kind);
        Assert.Equal(Day(y, m, d), Values(ds, "date")[0]);
    }

    [Fact]
    public void TimesAndZones()
    {
        var ds = Csv("time\n2020-01-01T12:30:00Z\n2020-01-01 14:30:15.5\n2020-01-01T14:30:00+02:00\n");
        double noon = Day(2020, 1, 1) + 12.5 * 3600_000;
        Assert.Equal([noon, noon + 2 * 3600_000 + 15_500, noon], Values(ds, "time"));
        Assert.Equal(noon, Values(Csv("start time\n01/20/2020 1:00 AM\n01/01/2020 12:30 PM\n"), "start time")[1]);
    }

    [Fact]
    public void AColumnThatTurnsOutOtherwiseIsReadAgain()
    {
        // the first 2000 rows look like numbers, the rest are names
        var b = new StringBuilder("id,code\n");
        for (int i = 0; i < 6000; i++) b.Append(i).Append(',').Append(i < 3000 ? $"{i % 7}" : $"well {i % 5}").Append('\n');
        var ds = Csv(b.ToString());
        Assert.Equal(ColumnKind.Cat, ds.Column("code").Kind);
        Assert.Equal(12, ds.Column("code").Labels!.Count);
        // and the other way: a few stray texts in a column of numbers are missing values
        b = new StringBuilder("v\n");
        for (int i = 0; i < 6000; i++) b.Append(i is > 10 and < 70 ? "?" : $"{i}").Append('\n');
        ds = Csv(b.ToString());
        Assert.Equal(ColumnKind.Num, ds.Column("v").Kind);
        Assert.Equal(59, ds.Column("v").Missing);
    }

    [Fact]
    public void OddFiles()
    {
        Assert.Equal([1, 2], Values(Csv("a\tb\n1\t2\n2\t3\n", "t.tsv"), "a"));
        Assert.Equal([10.5, 20], Values(Csv("DEPTH  GR\n 100  10.5 \n 200  20\n", "t.txt"), "GR"));
        Assert.Equal(["x", "x.1", "Unnamed: 2"], Csv("x,x,\n1,2,3\n").Columns.Select(c => c.Name));
        Assert.Equal([1, 3], Values(Csv("a,b\n1\n3,4\n"), "a")); // a short row has gaps
        Assert.Equal([2, 4], Values(Csv("a,b,\n1,2,\n3,4,\n"), "b")); // a comma at the end of every line
        Assert.Contains("no rows", Assert.Throws<DashException>(() => Csv("a,b\n")).Message);
        Assert.Contains("more values than the header", Assert.Throws<DashException>(() => Csv("a,b\n1,2,3\n")).Message);
        Assert.Contains("not found", Assert.Throws<DashException>(() => TableFile.Read(Path.Combine(Dir, "no.csv"), "x", "x")).Message);
        Assert.Contains("export the table", Assert.Throws<DashException>(() => TableFile.Read(Write("t.parquet", "x"), "x", "x")).Message);
    }

    [Fact]
    public void AnExcelWorkbook()
    {
        string p = Path.Combine(Dir, "t.xlsx");
        using (var z = ZipFile.Open(p, ZipArchiveMode.Create))
        {
            void Part(string name, string xml) { using var w = new StreamWriter(z.CreateEntry(name).Open()); w.Write(xml); }
            const string main = "xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\"";
            Part("xl/workbook.xml", $"<workbook {main} xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\"><sheets><sheet name=\"S\" sheetId=\"1\" r:id=\"rId1\"/></sheets></workbook>");
            Part("xl/_rels/workbook.xml.rels", "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Target=\"worksheets/sheet1.xml\"/></Relationships>");
            Part("xl/sharedStrings.xml", $"<sst {main}><si><t>well</t></si><si><t>spud</t></si><si><t>rate</t></si><si><r><t>A</t></r><r><t xml:space=\"preserve\"> 1</t></r></si></sst>");
            Part("xl/styles.xml", $"<styleSheet {main}><numFmts><numFmt numFmtId=\"164\" formatCode=\"dd/mm/yyyy\"/></numFmts><cellXfs><xf numFmtId=\"0\"/><xf numFmtId=\"164\"/></cellXfs></styleSheet>");
            Part("xl/worksheets/sheet1.xml", $"<worksheet {main}><sheetData><row r=\"1\"><c r=\"A1\" t=\"s\"><v>0</v></c><c r=\"B1\" t=\"s\"><v>1</v></c><c r=\"C1\" t=\"s\"><v>2</v></c></row>" +
                "<row r=\"2\"><c r=\"A2\" t=\"s\"><v>3</v></c><c r=\"B2\" s=\"1\"><v>43831</v></c><c r=\"C2\"><v>12.5</v></c></row>" +
                "<row r=\"3\"><c r=\"A3\" t=\"inlineStr\"><is><t>B</t></is></c><c r=\"C3\"><v>7</v></c></row></sheetData></worksheet>");
        }
        var ds = TableFile.Read(p, "t", "t");
        Assert.Equal(["A 1", "B"], ds.Column("well").Labels);
        Assert.Equal(ColumnKind.Date, ds.Column("spud").Kind);
        Assert.Equal(Day(2020, 1, 1), Values(ds, "spud")[0]);
        Assert.Equal([12.5, 7], Values(ds, "rate"));
    }

    [Fact]
    public void AHostCanReadOtherFormats()
    {
        TableFile.Register(".las2", _ => [Column.Num("GR", [1.0, 2.0])]);
        Assert.Equal(2, TableFile.Read(Write("w.las2", ""), "w", "w").Rows);
    }
}
