using System.Globalization;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace DashAtlas;

/// <summary>What the apps offer, and "find": what to add for a need. Reuse a visual, else a library plot, else a new one.</summary>
public sealed partial class Canvas
{
    // ================================================================ app sources
    private async Task<JsonNode> ListAppSources(CancellationToken ct)
    {
        var used = Doc.Objs("sources").Select(Key).ToHashSet();
        return Js.List((await _sources.AppsAsync(ct).ConfigureAwait(false)).Select(a => (JsonNode?)new JsonObject
        {
            ["app"] = a.Str("id"), ["name"] = a.Str("name"), ["description"] = a.Str("description") ?? "", ["available"] = a.Bool("available") != false,
            ["samples"] = Js.List(a.Objs("samples").Select(s => (JsonNode?)new JsonObject
            {
                ["sample"] = s.Str("id"), ["name"] = s.Str("name") ?? s.Str("id"), ["in_dashboard"] = used.Contains((a.Str("id"), s.Str("id"), null)),
            })),
        }));
    }

    private async Task<AppListing> OpenApp(string app, string? sample, string? path, CancellationToken ct)
    {
        var r = await _sources.VisualsAsync(app, sample, path, ct).ConfigureAwait(false);
        Know(r);
        return r;
    }

    private async Task<JsonNode> ListAppVisuals(JsonObject a, CancellationToken ct)
    {
        var r = await OpenApp(a.Str("app")!, a.Text("sample"), a.Text("path"), ct).ConfigureAwait(false);
        return new JsonObject
        {
            ["source"] = r.Source.DeepClone(), ["datasets"] = Js.List(r.Metas.Select(m => m.Str("id")!)),
            ["visuals"] = Js.List(r.Visuals.Select(v =>
            {
                var o = new JsonObject
                {
                    ["visual"] = v.Str("id"), ["name"] = v.Str("name"), ["plot"] = v.Str("plot"), ["plot_name"] = PlotOf(v).Str("name"), ["dataset"] = v.Str("dataset"), ["bind"] = v["bind"].Copy(),
                };
                if (!v["opts"].IsBlank()) o["opts"] = v["opts"].Copy();
                o["size"] = new JsonArray(v["w"].Copy(), v["h"].Copy());
                return (JsonNode?)o;
            })),
        };
    }

    private async Task<JsonNode> AddAppVisual(JsonObject a, CancellationToken ct)
    {
        string app = a.Str("app")!, visual = a.Str("visual")!;
        string? sample = a.Text("sample"), path = a.Text("path");
        var r = await OpenApp(app, sample, path, ct).ConfigureAwait(false);
        var v = r.Visuals.FirstOrDefault(x => x.Str("id") == visual) ??
            throw new DashException($"{app} {sample ?? path} has no visual {Js.Show(visual)}; visuals: {Js.Show(r.Visuals.Select(x => x.Str("id")))}");
        var c = new JsonObject { ["kind"] = "plot" };
        foreach (string k in new[] { "plot", "dataset", "bind", "dataset2", "bind2", "w", "h", "where" }) if (v[k] is { } n) c[k] = n.DeepClone();
        c["title"] = a.Text("title") ?? v.Str("name");
        c["options"] = Js.Merge(v.Obj("opts"), a.Obj("options"));
        foreach (string k in new[] { "x", "y", "w", "h", "page", "frame", "hide_title", "subtitle", "where" }) if (a[k] is { } n && !(k is "w" or "h" && n.Num() == 0)) c[k] = n.DeepClone();
        return AddWidget(c, $"app:{app}/{sample ?? path}/{visual}");
    }

    // ================================================================ find
    [GeneratedRegex(@"\b(?:top|best|worst|largest|biggest|highest|lowest|first)\s+(\d{1,2})\b")]
    private static partial Regex HowMany();

    private static double Round(double v) => double.Parse(v.ToString("F2", CultureInfo.InvariantCulture), CultureInfo.InvariantCulture);

    private static readonly (string Word, string Agg)[] AggWords =
        [("average", "mean"), ("mean", "mean"), ("total", "sum"), ("sum", "sum"), ("count", "count"), ("median", "median"), ("max", "max"), ("min", "min")];

    private async Task<JsonNode> Find(JsonObject a, CancellationToken ct)
    {
        var words = _tools.Words;
        string need = a.Str("need")!;
        string? dataset = a.Text("dataset"), app = a.Text("app"), sample = a.Text("sample");
        var want = words.Of(need);
        if (want.Count == 0) throw new DashException("describe the need in a few words, e.g. 'oil rate per well over time'");
        // a ranking shows the first 15 unless the need names how many ("top 10 wells")
        int topN = HowMany().Match(need.ToLowerInvariant()) is { Success: true } m ? Math.Clamp(int.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture), 3, 50) : 15;
        int limit = Math.Clamp(a.Int("limit") ?? 6, 1, 20);

        var (reuse, skipped) = await FindVisuals(want, app, sample, ct).ConfigureAwait(false);
        // the dashboard's data: reuse from the same source first, and say when a candidate is from another one
        var used = Pages.OfType<JsonObject>().SelectMany(p => Widgets(p).OfType<JsonObject>()).SelectMany(w => new[] { w.Text("dataset"), w.Text("dataset2") }).OfType<string>().ToHashSet();
        string[] fields = [.. used.Select(FieldOf).Distinct().Order(StringComparer.Ordinal)];
        foreach (var c in reuse)
        {
            string f = FieldOf(c.Str("dataset"));
            if (fields.Contains(f)) c["score"] = Round(c.Num("score")!.Value + 0.8);
            else if (fields.Length > 0)
            {
                c["score"] = Round(c.Num("score")!.Value - 0.5);
                c["note"] = $"from {f}, not the source of this dashboard's data ({string.Join(", ", fields)}): another field?";
            }
        }
        // datasets worth binding a template to (those of the app / sample asked for, if any); the dashboard's own come first at equal fit
        string[] every;
        if (dataset is not null)
        {
            DatasetOf(dataset);
            every = [dataset];
        }
        else
        {
            bool Asked(string id) => (app is null && sample is null) || (_origin.TryGetValue(id, out var s) && (app is null || s.Str("app") == app) && (sample is null || s.Str("sample") == sample));
            every = [.. _ids.Where(Asked).OrderByDescending(id => words.Score(want, $"{_datasets[id].Str("name")} {id}",
                $"{string.Join(" ", _datasets[id].Objs("columns").Select(c => c.Str("name")))} {_datasets[id].Str("description")}") + (used.Contains(id) ? 1.5 : 0)).ThenBy(id => id, StringComparer.Ordinal)];
        }
        string[] first = [.. every.Take(4)];
        var templates = new List<JsonObject>();
        foreach (var p in _tools.Plots.Where(p => p.Str("id") != "custom"))
        {
            double ps = words.Score(want, p.Str("name")!, $"{p.Str("id")} {p.Str("blurb")} {p.Str("group")}");
            if (ps < 1) continue;
            // the plot's own sample dataset, with its curated binding, is a known-good fit when it is here
            string own = p.Obj("sample").Str("dataset")!;
            bool free = dataset is null && app is null && sample is null && _datasets.ContainsKey(own);
            // a plot the need names (lorenz, hall, pareto) tries every dataset, not only those the need's words rank first
            var tries = dataset is null && ps >= 2 ? every : first;
            foreach (string ds in free && !tries.Contains(own) ? [.. tries, own] : tries)
                if (Template(p, ds, free && ds == own, ps, want, used.Contains(ds), topN) is { } t) templates.Add(t);
        }
        var best = templates.OrderByDescending(c => c.Num("score")).DistinctBy(c => c.Str("plot")).ToList(); // the best dataset per plot
        if (want.Overlaps(_tools.Tables.Obj("find")!["headline"].Names())) best.InsertRange(0, Headlines(want, first));
        var o = new JsonObject
        {
            ["need"] = need, ["order"] = "Take the first that shows what is needed: 1 reuse (an app's visual), 2 template (a library plot), 3 new (custom spec).",
            ["1_reuse"] = Js.List(reuse.OrderByDescending(c => c.Num("score")).Take(limit)), ["2_template"] = Js.List(best.Take(limit)),
            ["3_new"] = new JsonObject
            {
                ["call"] = new JsonObject { ["op"] = "add_custom_plot", ["args"] = new JsonObject { ["dataset"] = first.FirstOrDefault(), ["spec"] = "<see spec_help>" } },
                ["when"] = "only if no reuse or template candidate shows what is needed",
            },
        };
        if (skipped.Count > 0) o["note"] = $"not every project was searched ({string.Join(", ", skipped)}): give app and sample to search one (list_app_sources)";
        return o;
    }

    private async Task<(List<JsonObject> Found, List<string> Skipped)> FindVisuals(HashSet<string> want, string? app, string? sample, CancellationToken ct)
    {
        int most = _tools.Tables.Obj("grid").Int("find_samples")!.Value;
        var inUse = Doc.Objs("sources").Select(s => (s.Str("app"), s.Str("sample"))).ToHashSet();
        var found = new List<JsonObject>();
        var skipped = new List<string>();
        foreach (var a in await _sources.AppsAsync(ct).ConfigureAwait(false))
        {
            string id = a.Str("id")!, name = a.Str("name")!;
            if ((app is not null && id != app) || a.Bool("available") == false) continue;
            // opening a project takes time: the ones in use, then the first few
            var samples = a.Objs("samples").Where(s => sample is null || s.Str("id") == sample).OrderBy(s => !inUse.Contains((id, s.Str("id")))).ToArray();
            if (samples.Length > most) skipped.Add($"{samples.Length - most} more of {id}");
            foreach (var smp in samples.Take(most))
            {
                string sid = smp.Str("id")!, sname = smp.Str("name") ?? sid;
                AppListing r;
                try { r = await OpenApp(id, sid, null, ct).ConfigureAwait(false); }
                catch (DashException) { continue; } // one broken source does not hide the others
                foreach (var v in r.Visuals)
                {
                    var p = PlotOf(v);
                    string cols = string.Join(" ", v.Obj("bind")!.SelectMany(e => e.Value.Names()));
                    double score = _tools.Words.Score(want, v.Str("name")!, $"{v.Str("plot")} {p.Str("name")} {p.Str("blurb")} {cols} {v.Str("dataset")} {id} {name} {sid} {sname}");
                    if (score < 1.5) continue;
                    found.Add(new JsonObject
                    {
                        ["score"] = Round(score), ["name"] = v.Str("name"), ["from"] = $"{name} · {sname}", ["plot"] = v.Str("plot"), ["dataset"] = v.Str("dataset"), ["bind"] = v["bind"].Copy(),
                        ["call"] = new JsonObject { ["op"] = "add_app_visual", ["args"] = new JsonObject { ["app"] = id, ["sample"] = sid, ["visual"] = v.Str("id") } },
                    });
                }
            }
        }
        // the same visual of several samples of an app: one entry, the best-matching sample first
        static JsonObject Args(JsonObject c) => c.Obj("call").Obj("args")!;
        var one = found.OrderByDescending(c => c.Num("score")).GroupBy(c => (Args(c).Str("app"), Args(c).Str("visual"))).Select(g =>
        {
            var c = g.First();
            if (g.Count() > 1) c["also_in_samples"] = Js.List(g.Skip(1).Select(x => Args(x).Str("sample")!));
            return c;
        });
        return (one.ToList(), skipped);
    }

    /// <summary>A library plot on a dataset as a candidate, or nothing when it does not fit the need or the data.</summary>
    private JsonObject? Template(JsonObject p, string ds, bool own, double plotScore, HashSet<string> want, bool used, int topN)
    {
        var sample = p.Obj("sample")!;
        JsonObject bind;
        double quality = 1;
        if (own) bind = sample.Obj("bind").CopyObj();
        else if (AutoBind(p, ds, want) is { } b) (bind, quality) = b;
        else return null;
        string cols = string.Join(" ", bind.SelectMany(e => e.Value.Names()));
        double score = (plotScore + 0.6 * _tools.Words.Score(want, "", $"{cols} {ds}")) * (0.4 + 0.6 * quality) + (own ? 0.4 : 0) + (used ? 0.6 : 0);
        if (score < 1.5 || quality < 0.5) return null;
        var args = new JsonObject { ["kind"] = "plot", ["plot"] = p.Str("id"), ["dataset"] = ds, ["bind"] = bind.DeepClone() };
        var options = own ? sample.Obj("opts").CopyObj() : [];
        if (own && sample.Text("dataset2") is { } ds2 && _datasets.ContainsKey(ds2)) (args["dataset2"], args["bind2"]) = (ds2, sample.Obj("bind2").CopyObj());
        bool Takes(string key, string? choice = null) => p.Objs("options").Any(o => o.Str("key") == key && (choice is null || o["choices"].Names().Contains(choice)));
        string? agg = AggWords.FirstOrDefault(x => want.Contains(x.Word)).Agg;
        if (agg is not null && Takes("agg", agg)) options["agg"] = agg;
        if (want.Overlaps(["field", "total", "overall", "all"]) && Takes("scope", "all"))
        {
            options.Remove("well");
            options["scope"] = "all";
        }
        if (want.Overlaps(_tools.Tables.Obj("find")!["rank"].Names()) && Takes("sort", "desc"))
        {
            options["sort"] = "desc";
            if (Takes("horizontal")) options["horizontal"] = true;
            if (Takes("top")) options["top"] = topN;
            score += 2.5; // a ranking need is a sorted bar first
        }
        if (options.Count > 0) args["options"] = options;
        return new JsonObject
        {
            ["score"] = Round(score), ["plot"] = p.Str("id"), ["name"] = p.Str("name"), ["blurb"] = p.Str("blurb"), ["dataset"] = ds, ["bind"] = bind,
            ["call"] = new JsonObject { ["op"] = "add_widget", ["args"] = args },
        };
    }

    /// <summary>Headline numbers for a need ("total oil produced", "how many wells"): KPI tiles on the best-matching column.</summary>
    private IEnumerable<JsonObject> Headlines(HashSet<string> want, string[] datasets)
    {
        (string, string)[] aggWords = [("average", "mean"), ("mean", "mean"), ("max", "max"), ("peak", "max"), ("min", "min"), ("median", "median"), ("latest", "last"), ("current", "last")];
        string? agg = aggWords.FirstOrDefault(x => want.Contains(x.Item1)).Item2;
        foreach (string ds in datasets.Take(2))
        {
            var cols = ColumnsOf(ds);
            foreach (var (score, n) in cols.Names.Select(n => (Score: _tools.Words.Score(want, n, ""), Name: n)).OrderByDescending(x => x.Score).Take(6))
            {
                if (score <= 0) break;
                JsonObject args;
                if (cols.Kind(n) == "cat")
                {
                    if (!want.Overlaps(["many", "count", "number"])) continue;
                    args = new JsonObject
                    {
                        ["kind"] = "kpi", ["dataset"] = ds, ["bind"] = new JsonObject { ["value"] = n }, ["options"] = new JsonObject { ["agg"] = "distinct", ["format"] = "int" },
                        ["title"] = CultureInfo.InvariantCulture.TextInfo.ToTitleCase(n.Replace('_', ' ').ToLowerInvariant()) + "s",
                    };
                }
                else if (cols.Kind(n) == "num")
                {
                    string? date = cols.OfKind("date").FirstOrDefault();
                    var bind = new JsonObject { ["value"] = n };
                    var options = new JsonObject { ["agg"] = agg ?? "sum" };
                    if (date is not null) bind["x"] = date;
                    if (date is not null && want.Overlaps(["total", "cumulative", "overall"])) options["at"] = "all";
                    args = new JsonObject { ["kind"] = "kpi", ["dataset"] = ds, ["bind"] = bind, ["options"] = options, ["title"] = n.Replace('_', ' ') };
                }
                else continue;
                yield return new JsonObject
                {
                    ["score"] = Round(1.5 + score), ["plot"] = "kpi", ["name"] = "KPI tile", ["blurb"] = "a headline number (describe_plot kpi)", ["dataset"] = ds,
                    ["bind"] = args["bind"].Copy(), ["call"] = new JsonObject { ["op"] = "add_widget", ["args"] = args },
                };
                break;
            }
        }
    }

    /// <summary>Words a column for a role is likely named by. None: any column of the kind will do.</summary>
    private HashSet<string> RoleWords(JsonObject role, JsonObject plot)
    {
        var find = _tools.Tables.Obj("find")!;
        string key = role.Str("key")!;
        if (find["generic"].Names().Contains(key))
        {
            if (plot.Str("group") == "spatial" && find.Obj("axis")![key] is { } axis) return [key, .. axis.Names()];
            var label = _tools.Words.Of(role.Str("label"));
            label.ExceptWith(find["label_stop"].Names());
            return label;
        }
        var o = _tools.Words.Of($"{key} {role.Str("label")}");
        o.UnionWith(find.Obj("roles")![key].Names());
        return o;
    }

    /// <summary>
    /// A binding of a plot on a dataset and how sensible it is (0..1): for each role a column of the right kind that its
    /// meaning (key, label) or the need names. Nothing when a required role cannot be filled.
    /// </summary>
    private (JsonObject Bind, double Quality)? AutoBind(JsonObject p, string ds, HashSet<string> want)
    {
        if (ds == p.Obj("sample").Str("dataset")) return (p.Obj("sample").Obj("bind").CopyObj(), 1);
        var cols = ColumnsOf(ds);
        var used = new HashSet<string>();
        var bind = new JsonObject();
        double good = 0, total = 0;
        foreach (var r in p.Objs("roles"))
        {
            bool required = r.Is("required");
            string key = r.Str("key")!;
            string[] candidates = [.. cols.OfKind(r.Str("kind")!)];
            if (candidates.Length == 0)
            {
                if (required) return null;
                continue;
            }
            var meaning = RoleWords(r, p);
            var fit = candidates.ToDictionary(n => n, n => 2 * _tools.Words.Score(meaning, n, "") + _tools.Words.Score(want, n, ""));
            string[] scored = [.. candidates.OrderByDescending(n => fit[n]).ThenBy(used.Contains)], hit = [.. scored.Where(n => fit[n] > 0 && !used.Contains(n))];
            if (required && meaning.Count > 0 && !hit.Any(n => _tools.Words.Score(meaning, n, "") > 0)) return null; // the dataset has nothing this role means (a depth, a date ...)
            if (r.Is("multi"))
            {
                string[] pick = [.. hit.Where(n => fit[n] >= 0.75 * fit[hit[0]]).Take(4)];
                if (pick.Length == 0 && required) pick = [scored[0]];
                if (pick.Length > 0) bind[key] = Js.List(pick);
                used.UnionWith(pick);
            }
            else if (required || hit.Length > 0)
            {
                string choice = hit.FirstOrDefault() ?? scored.FirstOrDefault(n => !used.Contains(n)) ?? scored[0];
                bind[key] = choice;
                used.Add(choice);
            }
            if (!required) continue;
            total++;
            good += hit.Length > 0 ? 1 : meaning.Count == 0 ? 0.5 : 0;
        }
        return (bind, total > 0 ? good / total : 1);
    }

    // ================================================================ peek
    /// <summary>Compute a number the way a KPI or a live value does, so an agent can check what it shows.</summary>
    private async Task<JsonNode> Peek(JsonObject a, CancellationToken ct)
    {
        string dataset = a.Str("dataset")!, agg = a.Str("agg") ?? "sum";
        string? value = a.Text("value"), x = a.Text("x"), by = a.Text("by");
        DatasetOf(dataset);
        if (!_tools.List("aggs").Contains(agg)) throw new DashException($"agg must be one of {Js.Show(_tools.List("aggs"))}");
        var cols = ColumnsOf(dataset);
        foreach (string? n in new[] { value, x, by })
        {
            if (n is null) continue;
            if (!cols.Has(n)) throw new DashException($"no column {Js.Show(n)} in {Js.Show(dataset)}; columns: {First(cols.Names)}");
            if (cols[n].Is("calculated")) throw new DashException($"{Js.Show(n)} is a calculated column: the app computes it; peek reads stored columns ({cols[n].Str("expr")})");
        }
        if (by is not null && cols.Kind(by) != "cat") throw new DashException($"by takes a category column; {Js.Show(by)} is {cols.Kind(by)}");
        var own = a["where"].IsBlank() ? [] : CheckWhere(new JsonObject { ["dataset"] = dataset }, a["where"]);
        var shared = Filters.OfType<JsonObject>().Where(f => cols.Has(f.Str("col")) && !cols[f.Str("col")].Is("calculated")).ToArray();
        // a number that does not tell the cases (simulation runs) apart is that of the first one the filters leave, as in a tile
        string? @case = DatasetOf(dataset).Str("case"), one = null;
        if (@case is not null && cols.Labels(@case) is { Length: > 1 } cases && @case != value && @case != x && @case != by && !own.OfType<JsonObject>().Any(f => f.Str("col") == @case))
            one = cases.FirstOrDefault(v => shared.Where(f => f.Str("col") == @case).All(f => f["values"].Names().Contains(v)));
        JsonObject[] filters = [.. shared, .. own.OfType<JsonObject>()];
        if (one is not null) filters = [.. filters, new JsonObject { ["col"] = @case, ["kind"] = "set", ["values"] = new JsonArray(one) }];

        var ds = await _sources.DataAsync(dataset, _origin.GetValueOrDefault(dataset), ct).ConfigureAwait(false);
        string[] names = [.. new[] { value, x, by }.Concat(filters.Select(f => f.Str("col"))).OfType<string>().Distinct()];
        var loaded = await ds.LoadAsync(names, ct).ConfigureAwait(false);
        ColumnData Data(string n) => loaded[Array.IndexOf(names, n)];

        var keep = new bool[ds.Rows];
        Array.Fill(keep, true);
        foreach (var f in filters)
        {
            string col = f.Str("col")!;
            if (f.Str("kind") == "set")
            {
                var values = f["values"].Names().ToHashSet();
                bool[] on = [.. cols.Labels(col).Select(values.Contains)];
                int[] codes = Data(col).ToCodes();
                for (int i = 0; i < keep.Length; i++) keep[i] &= codes[i] >= 0 && codes[i] < on.Length && on[codes[i]];
            }
            else
            {
                double[] v = Data(col).ToDoubles();
                double lo = f.Num("min")!.Value, hi = f.Num("max")!.Value;
                for (int i = 0; i < keep.Length; i++) keep[i] &= v[i] >= lo && v[i] <= hi;
            }
        }
        int[] rows = [.. Enumerable.Range(0, ds.Rows).Where(i => keep[i])];
        double? when = null;
        if (x is not null && (a.Str("at") ?? "last") == "last")
        {
            double[] xv = Data(x).ToDoubles();
            double last = double.NegativeInfinity;
            foreach (int i in rows) if (double.IsFinite(xv[i]) && xv[i] > last) last = xv[i];
            if (double.IsFinite(last))
            {
                rows = [.. rows.Where(i => xv[i] == last)];
                when = last;
            }
        }
        int[]? valueCodes = value is not null && cols.Kind(value) == "cat" ? Data(value).ToCodes() : null;
        double[]? numbers = value is not null && valueCodes is null ? Data(value).ToDoubles() : null;
        double? One(int[] rs)
        {
            if (agg == "count" || value is null) return rs.Length;
            if (valueCodes is not null)
                return agg == "distinct" ? rs.Select(i => valueCodes[i]).Where(c => c >= 0 && c < cols.Labels(value).Length).Distinct().Count() : throw new DashException($"{Js.Show(value)} is a category: agg count or distinct");
            double[] v = [.. rs.Select(i => numbers![i]).Where(double.IsFinite)];
            if (agg == "distinct") return v.Distinct().Count();
            if (v.Length == 0) return null;
            switch (agg)
            {
                case "sum": return v.Sum();
                case "mean": return v.Average();
                case "max": return v.Max();
                case "min": return v.Min();
                case "median":
                    Array.Sort(v);
                    return v.Length % 2 == 1 ? v[v.Length / 2] : (v[v.Length / 2 - 1] + v[v.Length / 2]) / 2;
                default: return v[^1];
            }
        }

        var o = new JsonObject { ["value"] = One(rows), ["rows"] = rows.Length, ["agg"] = agg, ["column"] = value };
        if (when is { } w) o["at"] = cols.Kind(x) == "date" ? DateTime.UnixEpoch.AddMilliseconds(w).ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) : w;
        if (one is not null) o["case"] = new JsonObject { [@case!] = one };
        if (shared.Length > 0) o["shared_filters"] = Js.List(shared.Select(f => f.Str("col")!));
        if (by is not null)
        {
            string[] labels = cols.Labels(by);
            int[] codes = Data(by).ToCodes();
            o["by"] = new JsonObject(rows.Where(i => codes[i] >= 0 && codes[i] < labels.Length).GroupBy(i => codes[i]).OrderBy(g => g.Key).Select(g => (Label: labels[g.Key], Value: One([.. g])))
                .OrderByDescending(g => g.Value ?? -1e300).Take(30).Select(g => KeyValuePair.Create(g.Label, (JsonNode?)g.Value)));
        }
        return o;
    }
}
