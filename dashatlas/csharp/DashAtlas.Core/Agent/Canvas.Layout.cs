using System.Text.Json.Nodes;

namespace DashAtlas;

/// <summary>Where tiles go: the page's own rules (model.svelte.ts arrangeList), a grid of 24 columns and rows of 30 px.</summary>
public sealed partial class Canvas
{
    private sealed class Box
    {
        public Box(JsonObject w)
        {
            Tile = w;
            (X, Y, W, H) = (w.Int("x") ?? 0, w.Int("y") ?? 0, w.Int("w") ?? 1, w.Int("h") ?? 1);
        }

        public JsonObject Tile { get; }
        public int X, Y, W, H;
        public string? Id => Tile.Str("id");
        public bool IsSection => Tile.Str("kind") == "section";
        public bool IsLocked => Tile.Is("locked");
        public bool Hits(Box b, int dy = 0) => X < b.X + b.W && b.X < X + W && Y + dy < b.Y + b.H && b.Y < Y + dy + H;

        public void Save()
        {
            if (Tile.Int("x") != X) Tile["x"] = X;
            if (Tile.Int("y") != Y) Tile["y"] = Y;
            if (Tile.Int("w") != W) Tile["w"] = W;
            if (Tile.Int("h") != H) Tile["h"] = H;
        }
    }

    private static List<Box> Boxes(JsonObject page) => [.. Widgets(page).OfType<JsonObject>().Select(w => new Box(w))];

    /// <summary>
    /// Resolve overlaps after the moved tiles were put where wanted. free: moved and locked tiles stay, a tile in their way
    /// goes just below, and so on. packed: the same, then every tile floats up. layered: overlaps are allowed. Sections never
    /// push and are never pushed.
    /// </summary>
    private void Settle(JsonObject page, params string?[] moved) => Resolve(page, page.Str("layout") ?? "free", moved);

    private void Resolve(JsonObject page, string mode, params string?[] moved)
    {
        var all = Boxes(page);
        foreach (var b in all) b.X = Math.Max(0, Math.Min(_cols - b.W, b.X));
        if (mode != "layered")
        {
            var solid = all.Where(b => !b.IsSection).ToArray();
            var placed = solid.Where(b => b.IsLocked).ToList();
            var lead = solid.Where(b => !b.IsLocked && moved.Contains(b.Id)).OrderBy(b => (b.Y, b.X)).ToArray();
            var others = solid.Where(b => !b.IsLocked && !moved.Contains(b.Id)).OrderBy(b => (b.Y, b.X)).ToArray();
            void Below(Box w)
            {
                while (placed.Find(p => w.Hits(p)) is { } hit) w.Y = hit.Y + hit.H;
                placed.Add(w);
            }
            foreach (var f in lead)
            {
                if (mode == "packed")
                {
                    var above = others.Where(o => o.Y + o.H <= f.Y).Concat(placed).ToArray();
                    while (f.Y > 0 && !above.Any(p => f.Hits(p, -1))) f.Y--;
                }
                Below(f);
            }
            foreach (var w in others)
            {
                if (mode == "packed") w.Y = 0;
                Below(w);
            }
        }
        foreach (var b in all) b.Save();
    }

    private void Place(JsonObject page, JsonObject w, int? x, int? y)
    {
        var others = Boxes(page).Where(b => b.Tile != w).ToArray();
        bool layered = page.Str("layout") == "layered", section = w.Str("kind") == "section";
        if (x is null && y is null) (w["x"], w["y"]) = FreeSpot(others, w.Int("w")!.Value, w.Int("h")!.Value, layered, section);
        else (w["x"], w["y"]) = (Math.Max(0, Math.Min(_cols - w.Int("w")!.Value, x ?? 0)), Math.Max(0, y ?? 0));
        if (w.Parent is null)
        {
            if (layered && !section && !w.ContainsKey("z")) w["z"] = others.Select(b => b.Tile.Int("z") ?? 0).DefaultIfEmpty(0).Max() + 1;
            Widgets(page).Add((JsonNode)w);
        }
        Settle(page, w.Str("id"));
    }

    private (int X, int Y) FreeSpot(Box[] others, int w, int h, bool layered, bool section)
    {
        var ws = others.Where(b => section || !b.IsSection).ToArray();
        int bottom = ws.Select(b => b.Y + b.H).DefaultIfEmpty(0).Max();
        if (layered && !section) return (0, bottom);
        var spot = new Box(new JsonObject { ["w"] = w, ["h"] = h });
        for (spot.Y = 0; spot.Y < 400; spot.Y++)
            for (spot.X = 0; spot.X <= _cols - w; spot.X++)
                if (!ws.Any(b => spot.Hits(b))) return (spot.X, spot.Y);
        return (0, bottom);
    }

    private JsonNode MoveWidget(JsonObject a)
    {
        string id = a.Str("id")!;
        var (page, w) = FindWidget(id);
        if (a["page"] is { } p && PageOf(p) is var target && target != page)
        {
            Widgets(page).Remove(w);
            Settle(page);
            page = target;
        }
        Place(page, w, a.Int("x"), a.Int("y"));
        Note("move_widget", $"moved {id} to x{w.Int("x")} y{w.Int("y")}");
        return Brief(w);
    }

    private JsonNode ResizeWidget(JsonObject a)
    {
        string id = a.Str("id")!;
        var (page, w) = FindWidget(id);
        int width = Math.Clamp(a.Int("w")!.Value, 2, _cols), height = Math.Clamp(a.Int("h")!.Value, 2, _maxH);
        (w["w"], w["h"], w["x"]) = (width, height, Math.Min(w.Int("x") ?? 0, _cols - width));
        Settle(page, id);
        Note("resize_widget", $"resized {id} to {width}x{height}");
        return Brief(w);
    }

    private JsonNode Arrange(JsonObject a)
    {
        var page = PageOf(a["page"]);
        string[] order = a["order"].Names();
        int Rank(Box b) => Array.IndexOf(order, b.Id) is var i and >= 0 ? i : order.Length;
        var ws = Boxes(page).Where(b => !b.IsSection && !b.IsLocked).OrderBy(b => (order.Length > 0 ? Rank(b) : 0, b.Y, b.X)).ToArray();
        int cols = Math.Clamp(a.Int("columns") ?? 2, 1, 4);
        var kpis = ws.Where(b => b.Tile.Str("kind") == "kpi").ToArray();
        var rest = ws.Where(b => b.Tile.Str("kind") != "kpi").ToArray();
        int y = 0;
        if (kpis.Length > 0)
        {
            int kw = kpis.Length <= 6 ? Math.Max(3, _cols / kpis.Length) : 4;
            for (int i = 0; i < kpis.Length; i++) (kpis[i].X, kpis[i].Y, kpis[i].W, kpis[i].H) = (i * kw % _cols, i * kw / _cols * 4, kw, 4);
            y = kpis.Max(b => b.Y + b.H);
        }
        int width = _cols / cols;
        for (int i = 0; i < rest.Length; i++)
            (rest[i].X, rest[i].Y, rest[i].W) = (i % cols * width, y + i / cols * 100, i % cols < cols - 1 ? width : _cols - (cols - 1) * width);
        foreach (var b in ws) b.Save();
        Resolve(page, "packed");
        Note("arrange", $"arranged {ws.Length} tiles in {cols} columns");
        return new JsonObject { ["widgets"] = Js.List(ws.Select(b => (JsonNode?)Brief(b.Tile))) };
    }

    private JsonNode SetPageLayout(JsonObject a)
    {
        var page = PageOf(a["page"]);
        if (a.Str("layout") is { } layout)
        {
            if (!_tools.List("layouts").Contains(layout)) throw new DashException($"layout must be one of {Js.Show(_tools.List("layouts"))}");
            page.Put("layout", layout, layout != "free");
            if (layout != "layered") Settle(page);
        }
        if (a.Bool("fit") is { } fit) page.Put("fit", true, fit);
        string mode = page.Str("layout") ?? "free";
        Note("set_page_layout", $"page {Js.Show(page.Str("name"))}: {mode}{(page.Is("fit") ? ", fit" : "")}");
        return new JsonObject { ["page"] = page.Str("name"), ["layout"] = mode, ["fit"] = page.Is("fit") };
    }

    private JsonNode AlignWidgets(JsonObject a)
    {
        string how = a.Str("how")!;
        if (!_tools.List("aligns").Contains(how)) throw new DashException($"how must be one of {Js.Show(_tools.List("aligns"))}");
        string[] ids = a["ids"].Names();
        var found = ids.Select(FindWidget).ToArray();
        if (found.Length < 2) throw new DashException("give two or more widget ids");
        var page = found[0].Page;
        if (found.Any(f => f.Page != page)) throw new DashException("the widgets must be on one page");
        var ws = found.Select(f => new Box(f.Widget)).ToArray();
        var last = ws[^1];
        int l = ws.Min(b => b.X), r = ws.Max(b => b.X + b.W), t = ws.Min(b => b.Y), bottom = ws.Max(b => b.Y + b.H);
        foreach (var b in ws)
        {
            switch (how)
            {
                case "left": b.X = l; break;
                case "right": b.X = r - b.W; break;
                case "top": b.Y = t; break;
                case "bottom": b.Y = bottom - b.H; break;
            }
            if (how is "width" or "size") b.W = last.W;
            if (how is "height" or "size") b.H = last.H;
        }
        if (how == "hspread")
        {
            var row = ws.OrderBy(b => b.X).ToArray();
            int each = Math.Max(1, (r - l) / row.Length);
            for (int i = 0; i < row.Length; i++) (row[i].X, row[i].W) = (l + i * each, i < row.Length - 1 ? each : r - l - each * (row.Length - 1));
        }
        foreach (var b in ws) b.Save();
        Settle(page, ids);
        Note("align_widgets", $"aligned {ws.Length} ({how})");
        return new JsonObject { ["widgets"] = Js.List(ws.Select(b => (JsonNode?)Brief(b.Tile))) };
    }

    private JsonNode OrderWidget(JsonObject a)
    {
        string where = a.Str("where")!, id = a.Str("id")!;
        if (where is not ("front" or "back")) throw new DashException("where must be front or back");
        var (page, w) = FindWidget(id);
        var zs = Widgets(page).OfType<JsonObject>().Where(o => o != w).Select(o => o.Int("z") ?? 0).Append(0);
        w["z"] = where == "front" ? zs.Max() + 1 : zs.Min() - 1;
        Note("order_widget", $"{id} to the {where}");
        return Brief(w);
    }
}
