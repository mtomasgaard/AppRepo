"""Markings: clause evaluation, combination, runs, selection rules in the filter, the endpoint."""

from __future__ import annotations

import base64
import json

import numpy as np
import pytest

from helpers_stats import make_project as make_stats_project
from logatlas.api import Api
from logatlas.marking import Clause, Marking, Rows, Selection, md_runs, points_in_polygon, table_rows
from logatlas.model import Exclusion, Filter
from test_core import make_horizontal_project


def call(api: Api, method: str, **params):
    env = json.loads(api.call(method, json.dumps(params)))
    assert env["ok"], env.get("error")
    return env["result"]


def fail(api: Api, method: str, **params) -> str:
    env = json.loads(api.call(method, json.dumps(params)))
    assert not env["ok"] and env["error"]["kind"] == "user", env
    return env["error"]["message"]


def runs_of(well: dict) -> np.ndarray:
    nd = well["runs"]["$nd"]
    assert nd["dtype"] == "f8"
    return np.frombuffer(base64.b64decode(nd["b64"]), dtype="<f8").reshape(nd["shape"])


def rows(columns: dict, wells="W", zones=None) -> Rows:
    n = len(next(iter(columns.values())))
    return Rows(n, lambda c: np.asarray(columns[c], dtype=float), wells, zones or {})


def group(key, *include, exclude=()):
    return {"key": key, "include": list(include), "exclude": list(exclude)}


PHIT_HIGH = {"kind": "range", "curve": "PHIT", "min": 0.18}


# --------------------------------------------------------------------- geometry
def test_points_in_polygon_matches_simple_shapes():
    square = np.array([[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]])
    px = np.array([1.0, 3.0, -0.1, 1.0, np.nan, 1.9])
    py = np.array([1.0, 1.0, 1.0, 2.5, 1.0, 0.1])
    assert points_in_polygon(px, py, square).tolist() == [True, False, False, False, False, True]
    # concave "L": the notch is outside
    ell = np.array([[0, 0], [3, 0], [3, 1], [1, 1], [1, 3], [0, 3]], dtype=float)
    assert points_in_polygon(np.array([0.5, 2.0, 2.0]), np.array([2.0, 2.0, 0.5]), ell).tolist() == [True, False, True]
    # orientation does not matter; fewer than three vertices select nothing
    assert points_in_polygon(px, py, square[::-1]).tolist() == points_in_polygon(px, py, square).tolist()
    assert not points_in_polygon(px, py, square[:2]).any()
    # agrees with a random-point area estimate of a triangle (area 0.5 of the unit square)
    rng = np.random.default_rng(1)
    x, y = rng.random(20000), rng.random(20000)
    inside = points_in_polygon(x, y, np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]))
    assert inside.tolist() == (x + y < 1).tolist()


def test_md_runs_pad_half_a_sample_and_merge_by_resolution():
    md = np.arange(100.0, 110.0, 1.0)
    keep = np.array([1, 1, 0, 0, 1, 0, 1, 1, 1, 1], dtype=bool)
    runs = md_runs(md, keep)
    assert runs.tolist() == [[100.0, 101.5], [103.5, 104.5], [105.5, 109.0]]
    # every kept sample is strictly inside a run, no excluded one is
    inside = np.array([any(a <= m <= b for a, b in runs) for m in md])
    assert inside.tolist() == keep.tolist()
    assert md_runs(md, keep, resolution=1.5).tolist() == [[100.0, 101.5], [103.5, 109.0]]
    assert md_runs(md, keep, resolution=5).tolist() == [[100.0, 109.0]]
    assert md_runs(md, np.zeros(10, bool)).shape == (0, 2)
    assert md_runs(np.zeros(0), np.zeros(0, bool)).shape == (0, 2)
    assert md_runs(np.array([5.0]), np.array([True])).tolist() == [[5.0, 5.0]]


# ---------------------------------------------------------------------- clauses
def test_range_clause_is_closed_and_false_for_missing_values():
    r = rows({"PHIT": [0.1, 0.2, np.nan, 0.3, 0.25]})
    assert Clause.from_dict({"kind": "range", "curve": "PHIT", "min": 0.2, "max": 0.25}).mask(r).tolist() == [False, True, False, False, True]
    assert Clause.from_dict({"kind": "range", "curve": "PHIT", "max": 0.2}).mask(r).tolist() == [True, True, False, False, False]
    swapped = Clause.from_dict({"kind": "range", "curve": "PHIT", "min": 0.25, "max": 0.2})
    assert (swapped.min, swapped.max) == (0.2, 0.25)


def test_polygon_clause_follows_the_log_axis_it_was_drawn_on():
    # a box from K = 1 to 100 mD: on a log axis its diagonal edge passes through K = 10 at mid-porosity
    tri = [[0.1, 1.0], [0.3, 100.0], [0.3, 1.0]]
    r = rows({"PHIT": [0.2, 0.2, 0.2, 0.2], "K": [5.0, 20.0, -1.0, np.nan]})
    log = Clause.from_dict({"kind": "polygon", "x": "PHIT", "y": "K", "logY": True, "points": tri})
    lin = Clause.from_dict({"kind": "polygon", "x": "PHIT", "y": "K", "points": tri})
    assert log.mask(r).tolist() == [True, False, False, False]  # below the line log10(K) = 1 at PHIT 0.2
    assert lin.mask(r).tolist() == [True, True, False, False]  # linear edge is at K = 50.5 there
    assert log.columns == ["PHIT", "K"]
    with pytest.raises(ValueError, match="positive"):
        Clause.from_dict({"kind": "polygon", "x": "PHIT", "y": "K", "logY": True, "points": [[0, 0], [1, 0], [1, 1]]})


def test_wells_zones_codes_and_interval_clauses():
    names = ["A", "B", "C"]
    codes = np.array([0, 0, 1, 1, 2, 2])
    cols = {"MD": [10, 20, 10, 20, 10, 20], "ZONE": [0, 1, 1, -1, 0, 1], "FAC": [1, 2, np.nan, 2, 3, 1]}
    r = Rows(6, lambda c: np.asarray(cols[c], dtype=float), (codes, names), {"Upper": 0, "Lower": 1})
    assert Clause.from_dict({"kind": "wells", "wells": ["A", "C", "nope"]}).mask(r).tolist() == [True, True, False, False, True, True]
    assert Clause.from_dict({"kind": "zones", "zones": ["Lower", "unknown"]}).mask(r).tolist() == [False, True, True, False, False, True]
    assert Clause.from_dict({"kind": "codes", "curve": "FAC", "codes": [2, 3]}).mask(r).tolist() == [False, True, False, True, True, False]
    iv = Clause.from_dict({"kind": "intervals", "intervals": [{"well": "B", "mdMin": 25, "mdMax": 15}, {"well": "C", "mdMin": 0, "mdMax": 10}]})
    assert iv.mask(r).tolist() == [False, False, False, True, True, False]
    # one well name for all rows (how Project.samples evaluates a rule per well)
    one = Rows(2, lambda c: np.array([1.0, 2.0]), "B", {})
    assert Clause.from_dict({"kind": "wells", "wells": ["B"]}).mask(one).all()
    assert not Clause.from_dict({"kind": "wells", "wells": ["A"]}).mask(one).any()


@pytest.mark.parametrize("bad, message", [
    ({"kind": "nope"}, "needs a kind"),
    ({"kind": "range", "curve": "PHIT"}, "min, a max or both"),
    ({"kind": "range", "min": 1}, "a curve"),
    ({"kind": "range", "curve": "PHIT", "min": "x"}, "must be a number"),
    ({"kind": "polygon", "x": "A", "y": "B", "points": [[0, 0], [1, 1]]}, "at least three"),
    ({"kind": "polygon", "x": "A", "y": "B", "points": [[0, 0], [1, 1], [None, 2]]}, "at least three"),
    ({"kind": "codes", "curve": "F", "codes": ["sand"]}, "integers"),
    ({"kind": "intervals", "intervals": [{"well": "A"}]}, "mdMin and mdMax"),
])
def test_malformed_clauses_are_rejected_with_a_readable_message(bad, message):
    with pytest.raises(ValueError, match=message):
        Clause.from_dict(bad)


# ------------------------------------------------------------------ combination
def test_groups_intersect_includes_unite_excludes_subtract_and_invert_flips():
    r = rows({"PHIT": [0.05, 0.15, 0.25, 0.35, np.nan], "SW": [0.9, 0.2, 0.3, 0.8, 0.1]})
    low = {"kind": "range", "curve": "PHIT", "max": 0.1}
    high = {"kind": "range", "curve": "PHIT", "min": 0.3}
    mid = {"kind": "range", "curve": "PHIT", "min": 0.1, "max": 0.3}
    wet = {"kind": "range", "curve": "SW", "min": 0.5}

    def marked(**d):
        return Marking.from_dict(d).mask(r).tolist()

    assert marked(groups=[group("a", low, high)]) == [True, False, False, True, False]  # union inside a group
    assert marked(groups=[group("a", low, high), group("b", wet)]) == [True, False, False, True, False]
    assert marked(groups=[group("a", mid), group("b", wet)]) == [False, False, False, False, False]  # groups intersect
    assert marked(groups=[group("a", exclude=[mid])]) == [True, False, False, True, True]  # nothing included = everything
    assert marked(groups=[group("a", low, mid, exclude=[{"kind": "range", "curve": "SW", "max": 0.25}])]) == [True, False, True, False, False]
    # invert: the complement inside the rows, so a sample without a value joins the inverted set
    assert marked(groups=[group("a", low, high)], invert=True) == [False, True, True, False, True]
    # no brush at all marks nothing, inverted or not
    assert marked(groups=[], invert=True) == [False] * 5
    assert Marking.from_dict({"groups": [{"key": "empty"}]}).is_empty
    assert Marking.from_dict(None).is_empty


def test_marking_round_trips_and_lists_only_curve_columns():
    d = {"groups": [group("xy", {"kind": "polygon", "x": "PHIT", "y": "TVDSS", "points": [[0, 0], [1, 0], [1, 1]]}),
                    group("map", {"kind": "polygon", "x": "X", "y": "Y", "points": [[0, 0], [1, 0], [1, 1]]}),
                    group("f", {"kind": "codes", "curve": "FACIES", "codes": [1]}, exclude=[{"kind": "range", "curve": "MD", "max": 5}]),
                    group("z", {"kind": "zones", "zones": ["Upper"]})],
         "invert": True}
    m = Marking.from_dict(d)
    assert m.columns == ["PHIT", "FACIES"]  # position columns and ZONE are in every sample table
    again = Marking.from_dict(m.to_dict())
    assert again.to_dict() == m.to_dict() and again.invert
    sel = Selection.from_dict({"mode": "exclude", "marking": d, "label": "outliers"})
    assert Selection.from_dict(sel.to_dict()).to_dict() == sel.to_dict()
    with pytest.raises(ValueError, match="mode"):
        Selection.from_dict({"mode": "drop", "marking": d})


# ------------------------------------------------------- selection rules in a filter
def test_filter_selection_rules_keep_or_drop_marked_samples():
    p = make_stats_project()
    base = Filter.from_dict({"zones": ["Upper", "Middle", "Lower"]})
    everything = p.samples(["PHIT"], base)
    mk = {"groups": [group("range:PHIT", PHIT_HIGH)]}
    keep = p.samples(["VSH"], Filter.from_dict({"zones": ["Upper", "Middle", "Lower"], "selections": [{"mode": "keep", "marking": mk}]}))
    drop = p.samples(["VSH"], Filter.from_dict({"zones": ["Upper", "Middle", "Lower"], "selections": [{"mode": "exclude", "marking": mk}]}))
    n_high = int((everything["PHIT"] >= 0.18).sum())
    assert len(keep) == n_high and 0 < n_high < len(everything)
    assert len(keep) + len(drop) == len(everything)  # a partition, also for samples without a value
    assert list(keep.columns) == ["WELL", "MD", "X", "Y", "TVDSS", "ZONE", "DMD", "W", "VSH"]  # PHIT only served the rule
    assert Filter.from_dict({"selections": [{"mode": "keep", "marking": mk}]}).extra_columns == ["PHIT"]
    # rules combine with AND, and with the rest of the filter
    wells = {"groups": [group("wells", {"kind": "wells", "wells": ["W1", "W3"]})]}
    both = p.samples(["PHIT"], Filter.from_dict({"selections": [{"mode": "keep", "marking": mk}, {"mode": "keep", "marking": wells}]}))
    assert set(both["WELL"].astype(str)) == {"W1", "W3"} and (both["PHIT"] >= 0.18).all()
    # a rule without brushes changes nothing
    assert len(p.samples(["PHIT"], Filter.from_dict({"selections": [{"mode": "keep", "marking": {"groups": []}}]}))) == len(p.samples(["PHIT"]))


def test_selection_rules_see_curves_after_curve_specific_exclusions():
    p = make_horizontal_project()
    p.exclusions = [Exclusion("H-1", 2500.0, 2600.0, "bad PHIT", curves=["PHIT"])]
    mk = {"groups": [group("range:PHIT", {"kind": "range", "curve": "PHIT", "min": 0.2})]}
    kept = p.samples([], Filter.from_dict({"selections": [{"mode": "keep", "marking": mk}]}))
    assert kept["MD"].min() > 2300 and not ((kept["MD"] >= 2500) & (kept["MD"] <= 2600)).any()
    ignoring = p.samples([], Filter.from_dict({"applyExclusions": False, "selections": [{"mode": "keep", "marking": mk}]}))
    assert len(ignoring) == len(kept) + 101


# --------------------------------------------------------------------- endpoint
@pytest.fixture
def api():
    a = Api()
    a.set_project(make_stats_project())
    return a


def test_marking_intervals_counts_and_runs_inside_the_filter(api):
    flt = {"zones": ["Middle"]}
    mk = {"groups": [group("range:PHIT", {"kind": "range", "curve": "PHIT", "min": 0.15})]}
    res = call(api, "marking_intervals", marking=mk, filter=flt)
    s = api.project.samples(["PHIT"], Filter.from_dict(flt))
    expect = s[s["PHIT"] >= 0.15]
    assert res["nMarked"] == len(expect) and res["nPass"] == len(s) and res["nWells"] == 4
    assert res["mdMarked"] == pytest.approx(expect["DMD"].sum())
    assert [w["name"] for w in res["wells"]] == list(api.project.wells)
    for w in res["wells"]:
        runs = runs_of(w)
        assert runs.shape == (1, 2) and w["nRuns"] == 1  # the lower half of Middle: PHIT rises with depth
        md = expect.loc[expect["WELL"] == w["name"], "MD"].to_numpy()
        assert runs[0, 0] < md.min() and md.max() < runs[0, 1]
        # no sample outside the run is marked: the run ends before the next zone's first sample
        other = s.loc[(s["WELL"] == w["name"]) & (s["PHIT"] < 0.15), "MD"].to_numpy()
        assert not ((other > runs[0, 0]) & (other < runs[0, 1])).any()
    # the marking is evaluated inside the filter: a well outside it has no runs
    one = call(api, "marking_intervals", marking=mk, filter={"zones": ["Middle"], "wells": ["W2"]})
    assert [w["nMarked"] > 0 for w in one["wells"]] == [False, True, False, False] and one["nWells"] == 1
    assert [w["name"] for w in call(api, "marking_intervals", marking=mk, wells=["W3"])["wells"]] == ["W3"]


def test_marking_intervals_reentry_resolution_and_wells_on_a_lateral():
    a = Api()
    a.set_project(make_horizontal_project())
    # three windows along the lateral, by map position (X grows along it)
    windows = [{"kind": "range", "curve": "X", "min": lo, "max": lo + 100} for lo in (400, 520, 900)]
    mk = {"groups": [group("x", *windows)]}
    res = call(a, "marking_intervals", marking=mk)
    (w,) = res["wells"]
    runs = runs_of(w)
    assert runs.shape == (3, 2) and res["nRuns"] == 3 and res["nMarked"] == 3 * 100
    assert np.allclose(runs[:, 1] - runs[:, 0], 100.0)  # 100 samples at 1 m: 99 m plus half a sample each side
    merged = call(a, "marking_intervals", marking=mk, resolution=50)
    assert runs_of(merged["wells"][0]).shape == (2, 2) and merged["nMarked"] == res["nMarked"]
    # a map lasso is a polygon over X, Y; intersected with a depth-interval brush from the log viewer
    lasso = {"kind": "polygon", "x": "X", "y": "Y", "points": [[300, -5], [700, -5], [700, 5], [300, 5]]}
    depth = {"kind": "intervals", "intervals": [{"well": "H-1", "mdMin": 2650, "mdMax": 2700}]}
    both = call(a, "marking_intervals", marking={"groups": [group("map", lasso), group("depth", depth)]})
    assert both["nMarked"] == 51
    inverted = call(a, "marking_intervals", marking={"groups": [group("map", lasso)], "invert": True})
    assert inverted["nMarked"] + call(a, "marking_intervals", marking={"groups": [group("map", lasso)]})["nMarked"] == inverted["nPass"]


def test_marking_intervals_empty_and_invalid_input(api):
    empty = call(api, "marking_intervals")
    assert empty["nMarked"] == 0 and empty["nPass"] > 0 and all(w["nRuns"] == 0 for w in empty["wells"])
    assert "unknown curve" in fail(api, "marking_intervals", marking={"groups": [group("r", {"kind": "range", "curve": "NOPE", "min": 0})]})
    assert "Invalid marking" in fail(api, "marking_intervals", marking={"groups": [group("r", {"kind": "range", "curve": "PHIT"})]})
    assert "Invalid filter" in fail(api, "marking_intervals", filter={"selections": [{"mode": "sideways"}]})
    assert "resolution" in fail(api, "marking_intervals", resolution="fine")
    nothing = call(api, "marking_intervals", marking={"groups": [group("r", {"kind": "range", "curve": "PHIT", "min": 5})]})
    assert nothing["nMarked"] == 0 and nothing["nWells"] == 0


def test_marked_subset_of_a_histogram_is_the_same_endpoint_with_a_keep_rule(api):
    flt = {"zones": ["Upper", "Middle", "Lower"]}
    whole = call(api, "histogram", curve="KLOGH", filter=flt, groupBy="zone")
    mk = {"groups": [group("range:PHIT", PHIT_HIGH)]}
    part = call(api, "histogram", curve="KLOGH", groupBy="zone", log=whole["log"], bins=len(whole["edges"]) - 1,
                range=[whole["edges"][0], whole["edges"][-1]], filter={**flt, "selections": [{"mode": "keep", "marking": mk}]})
    assert np.allclose(part["edges"], whole["edges"])
    marked = call(api, "marking_intervals", marking=mk, filter=flt)
    assert part["overall"]["stats"]["n"] == marked["nMarked"]
    # bin by bin the marked part never exceeds the whole, and its weight is the marked metres
    assert all(m <= w + 1e-9 for m, w in zip(part["overall"]["weights"], whole["overall"]["weights"]))
    assert sum(part["overall"]["weights"]) == pytest.approx(marked["mdMarked"])
    # statistics and the zone table follow the same rule
    stats = call(api, "statistics", curves=["PHIT"], filter={**flt, "selections": [{"mode": "keep", "marking": mk}]})
    assert stats["overall"]["stats"]["PHIT"]["min"] >= 0.18
    assert "unknown curve" in fail(api, "histogram", curve="PHIT", filter={"selections": [{"mode": "keep", "marking": {"groups": [group("r", {"kind": "range", "curve": "NOPE", "min": 0})]}}]})


def test_table_rows_evaluates_well_clauses_on_the_long_table(api):
    s = api.project.samples(["PHIT"])
    mk = Marking.from_dict({"groups": [group("wells", {"kind": "wells", "wells": ["W2", "W4"]})]})
    m = mk.mask(table_rows(s, {z.name: z.code for z in api.project.zones}))
    assert set(s.loc[m, "WELL"].astype(str)) == {"W2", "W4"} and m.sum() == (s["WELL"].isin(["W2", "W4"])).sum()


def test_crossplot_takes_a_depth_axis_and_a_box_on_it_marks_by_depth(api):
    """The dock's depth plot: a curve against TVDSS (or MD), brushed like any crossplot."""
    flt = {"zones": ["Middle"]}
    res = call(api, "crossplot", x="PHIT", y="TVDSS", filter=flt)
    assert res["x"]["curve"] == "PHIT" and res["y"] == {"curve": "TVDSS", "unit": "m", "log": False}
    nd = res["points"]["y"]["$nd"]
    tvdss = np.frombuffer(base64.b64decode(nd["b64"]), dtype="<f4")
    s = api.project.samples(["PHIT"], Filter.from_dict(flt)).dropna(subset=["PHIT"])
    assert res["nTotal"] == len(s) and tvdss.min() >= s["TVDSS"].min() - 1e-3 and tvdss.max() <= s["TVDSS"].max() + 1e-3
    assert call(api, "crossplot", x="MD", y="PHIT", filter=flt)["x"]["curve"] == "MD"
    assert "Unknown curve" in fail(api, "crossplot", x="PHIT", y="DEPTH")
    # a box drawn on that plot: the upper half of the depth range, any porosity
    mid = float((s["TVDSS"].min() + s["TVDSS"].max()) / 2)
    box = {"kind": "polygon", "x": "PHIT", "y": "TVDSS", "points": [[0, 0], [1, 0], [1, mid], [0, mid]]}
    marked = call(api, "marking_intervals", marking={"groups": [group("xy:PHIT|TVDSS", box)]}, filter=flt)
    assert marked["nMarked"] == int((s["TVDSS"] <= mid).sum()) > 0
