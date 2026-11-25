"""Regression tests for the expert review of well-data handling (docs/review/well-data-statistics.md).

Each test asserts numeric truth on a synthetic case where the answer is known exactly.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from logatlas.analysis import trends
from logatlas.analysis.zones import unzoned_stretches, well_zone_table, zone_values
from logatlas.io.zonation import unzoned_rank_from_log, zonation_from_picks, zones_from_picks
from logatlas.model import (
    Cutoff, CurveMeta, Filter, Project, Top, Well, Zone, path_geometry, sample_thickness,
)

TOP, TH = 2000.0, 20.0  # zone B: flat beds, 2000-2020 m TVDSS


def _well(name, md, x, z, curves, zone, tops=()):
    df = pd.DataFrame({"MD": md, "X": x, "Y": np.zeros(md.size), "TVDSS": z, "ZONE": zone})
    for k, v in curves.items():
        df[k] = v
    w = Well(name, float(x[0]), 0.0, 0.0, df, list(tops))
    w.data["INCL"], w.data["TVDUNC"] = path_geometry(df.MD, df.X, df.Y, df.TVDSS, wellhead=(w.x, w.y))
    return w


def _zone_of(z, top=TOP):
    return np.where(z < top, 0, np.where(z < top + TH, 1, 2))


def _path(md, md_knots, z_knots, x0=5000.0):
    """A path through (md, tvd) knots in the x-z plane (unit speed along hole)."""
    z = np.interp(md, md_knots, z_knots)
    x = x0 + np.r_[0, np.cumsum(np.sqrt(np.clip(np.diff(md) ** 2 - np.diff(z) ** 2, 0, None)))]
    return x, z


def _phi(z, top=TOP):
    """Porosity set by stratigraphic position only: 0.10 at the top of B .. 0.30 at its base."""
    return np.where(_zone_of(z, top) == 1, 0.10 + 0.2 * (z - top) / TH, 0.05)


def _project(*wells):
    curves = [CurveMeta("PHIT", "porosity"), CurveMeta("VSH", "vsh"), CurveMeta("INCL", "geometry"),
              CurveMeta("TVDUNC", "geometry")]
    return Project("t", wells=wells, curves=curves, zones=[Zone(0, "A"), Zone(1, "B"), Zone(2, "C")])


def _vertical():
    md = np.arange(1950, 2050, 0.5)
    return _well("V", md, np.full(md.size, 5000.0), md.copy(), {"PHIT": _phi(md)}, _zone_of(md))


def _lateral_out_through_top():
    """Lands in B, sails at 2004 m and climbs back out through the top of B."""
    md = np.arange(1900, 3200, 0.5)
    x, z = _path(md, [1900, 2000, 2050, 2950, 3000, 3200], [1900, 1990, 2004, 2004, 1990, 1960])
    return _well("L", md, x, z, {"PHIT": _phi(z)}, _zone_of(z))


# --------------------------------------------------------------------- E1 / M5 / M6
def test_e1_lateral_through_same_boundary_has_no_thickness():
    p = _project(_vertical(), _lateral_out_through_top())
    runs = p.zone_intervals()
    lat = runs[(runs.well == "L") & (runs.zone == "B")].iloc[0]
    assert (lat.entry_side, lat.exit_side, lat.crossing, lat.thickness_status) == ("top", "top", "partial", "partial")
    t = well_zone_table(p, [], Filter(zones=["B"])).set_index("well")
    assert t.loc["V", "tvd_thickness"] == pytest.approx(20.0) and t.loc["V", "complete"]
    assert math.isnan(t.loc["L", "tvd_thickness"]) and not t.loc["L", "complete"]
    assert t.loc["L", "thickness_status"] == "partial"
    assert t.loc["L", "md_thickness"] > 900  # along-hole length is still reported
    assert t.loc["L", "offset"] > 900  # entry and exit are ~930 m apart
    th = zone_values(p, "B", "thickness")
    assert th["well"].tolist() == ["V"] and th["value"].tolist() == pytest.approx([20.0])
    # the lateral never reaches the base: no base depth from it
    assert zone_values(p, "B", "base_depth")["well"].tolist() == ["V"]


def test_e1_m5_dipping_top_posted_at_the_crossing():
    """Top deepens 1 m / 100 m east; the lateral sails at 2006 m and leaves through the top."""
    dip = 0.01

    def zone_of(x, z):
        top = TOP + dip * (x - 5000)
        return np.where(z < top, 0, np.where(z < top + TH, 1, 2))

    md = np.arange(1900, 3300, 0.5)
    x, z = _path(md, [1900, 2000, 2060, 3300], [1900, 1990, 2006, 2006])
    lat = _well("L", md, x, z, {}, zone_of(x, z))
    mv = np.arange(1950, 2050, 0.5)
    vert = _well("V", mv, np.full(mv.size, 5000.0), mv.copy(), {}, zone_of(np.full(mv.size, 5000.0), mv))
    p = _project(vert, lat)
    t = well_zone_table(p, [], Filter(zones=["B"])).set_index("well")
    assert math.isnan(t.loc["L", "tvd_thickness"])  # was 5.13 m "complete"
    top = zone_values(p, "B", "top_depth").set_index("well")
    # the value is posted where the top was crossed, and equals the true top there (within a sample step)
    xt = top.loc["L", "x"]
    assert top.loc["L", "value"] == pytest.approx(TOP + dip * (xt - 5000), abs=0.3)
    assert xt == pytest.approx(t.loc["L", "top_x"])
    assert abs(xt - t.loc["L", "x"]) > 200  # far from the run midpoint used before


def test_e1_high_angle_full_crossing_rejected_low_angle_accepted():
    # crosses B from top to base along a straight line at 70 deg: TVD 20 m over ~55 m horizontally
    md = np.arange(1900, 2100, 0.5)
    incl = math.radians(70)
    z = np.where(md < 1990, md, 1990 + (md - 1990) * math.cos(incl))
    x = 5000 + np.where(md < 1990, 0, (md - 1990) * math.sin(incl))
    steep = _well("S", md, x, z, {}, _zone_of(z))
    p = _project(steep)
    t = well_zone_table(p, [], Filter(zones=["B"])).iloc[0]
    assert t["thickness_status"] == "high_angle" and math.isnan(t["tvd_thickness"])
    assert t["apparent_incl"] == pytest.approx(70.0, abs=0.5)
    assert t["offset"] == pytest.approx(TH * math.tan(incl), abs=0.5)
    t2 = well_zone_table(p, [], Filter(zones=["B"]), max_inclination=75).iloc[0]
    assert t2["thickness_status"] == "ok" and t2["tvd_thickness"] == pytest.approx(TH, abs=0.3)


def test_e1_reentries_never_summed():
    """Down through B, back up into A, down through B again: two valid crossings - ambiguous."""
    md = np.arange(0.0, 200.0, 0.5)
    z = np.interp(md, [0, 60, 100, 200], [1980, 2040, 1980, 2040])  # zig-zag, ~vertical legs
    x = np.full(md.size, 5000.0) + md * 0.01
    w = _well("Z", md, x, z, {}, _zone_of(z))
    t = well_zone_table(_project(w), [], Filter(zones=["B"])).iloc[0]
    assert t["n_runs"] == 3 and t["md_thickness"] == pytest.approx(20 + 20 / 1.5 + 20 / 0.6, abs=1)
    assert t["thickness_status"] == "multiple_crossings" and math.isnan(t["tvd_thickness"])  # was 60 m


def test_climbing_well_is_a_base_to_top_crossing():
    md = np.arange(0.0, 60.0, 0.5)
    z = 2030.0 - md  # straight up through B
    w = _well("U", md, np.full(md.size, 5000.0), z, {}, _zone_of(z))
    r = _project(w).zone_intervals()
    b = r[r.zone == "B"].iloc[0]
    assert b.crossing == "base_to_top" and b.thickness_status == "ok" and b.tvd_thickness == pytest.approx(20, abs=0.6)
    t = well_zone_table(_project(w), [], Filter(zones=["B"])).iloc[0]
    assert t["top_tvdss"] == pytest.approx(TOP, abs=0.3) and t["base_tvdss"] == pytest.approx(TOP + TH, abs=0.3)
    assert t["top_md"] > t["base_md"]  # the base is met first


# --------------------------------------------------------------------------- E2
def test_e2_vertical_trend_excludes_laterals_and_recovers_truth():
    p = _project(_vertical(), _lateral_out_through_top())
    truth = 0.10 + 0.2 * (np.arange(5) + 0.5) / 5
    for weighting in ("md", "tvd", "equal"):
        vt = trends.vertical_trend(p, "PHIT", "B", Filter(weighting=weighting), n_layers=5)
        assert np.allclose(vt["mean"], truth, atol=0.003)
        assert vt["wells"] == ["V"]
        assert vt["excludedWells"][0]["well"] == "L" and "top" in vt["excludedWells"][0]["reason"]
        assert vt["nSamplesUnpositioned"] > 1000
    s = p.samples(["PHIT"], Filter(zones=["B"]))
    pos, runs = trends.zone_positions(p, "B", s, "top")
    assert np.isnan(pos[(s.WELL == "L").to_numpy()]).all()
    assert pos[(s.WELL == "V").to_numpy()].max() == pytest.approx(TH, abs=0.6)


# --------------------------------------------------------------------------- E3
def test_e3_gap_edges_do_not_absorb_the_gap():
    md = np.r_[np.arange(1000, 1010.01, 0.5), np.arange(1110, 1120.01, 0.5)]
    w = sample_thickness(md)
    assert w.max() == pytest.approx(0.5)
    assert w.sum() == pytest.approx(20.5)  # the logged length, not 120 m
    v = np.where(md < 1050, 0.10, 0.30)
    v[md == 1010] = 0.90
    # length-weighted mean of what was logged: one odd sample of 0.5 m
    assert np.dot(w, v) / w.sum() == pytest.approx((0.10 * 10.25 + 0.80 * 0.5 + 0.30 * 10.25) / 20.5)
    # a change of sampling rate is not a gap
    md2 = np.r_[np.arange(0, 10, 0.1524), np.arange(10, 20, 0.5)]
    assert sample_thickness(md2).sum() == pytest.approx(md2[-1] - md2[0], abs=0.4)


# --------------------------------------------------------------------------- E5
def test_e5_net_thickness_is_ntg_times_gross_under_a_filter():
    md = np.arange(2000, 2100.01, 0.5)
    step = np.where(md[1:] < 2050, 0.5, 0.5 * math.cos(math.radians(70)))
    z = 2000 + np.r_[0, np.cumsum(step)]
    x = np.r_[0, np.cumsum(np.sqrt(np.clip(np.diff(md) ** 2 - np.diff(z) ** 2, 0, None)))]
    vsh = np.where((md // 5) % 5 == 0, 0.8, 0.1)  # 80 % net throughout
    zone = np.r_[0, np.ones(md.size - 2, int), 2]  # R between Q above and S below
    w = _well("N", md, x, z, {"VSH": vsh}, zone)
    p = Project("t", wells=[w], curves=[CurveMeta("VSH", "vsh"), CurveMeta("INCL", "geometry")],
                zones=[Zone(0, "Q"), Zone(1, "R"), Zone(2, "S")])
    net = [Cutoff("VSH", max=0.4)]
    full = well_zone_table(p, ["VSH"], Filter(zones=["R"]), net, max_inclination=90).iloc[0]
    low = well_zone_table(p, ["VSH"], Filter(zones=["R"], cutoffs=[Cutoff("INCL", max=60)]), net,
                          max_inclination=90).iloc[0]
    assert full["tvd_thickness"] == pytest.approx(low["tvd_thickness"])
    for row in (full, low):
        assert row["net_tvd_thickness"] == pytest.approx(row["ntg"] * row["tvd_thickness"])
        assert row["ntg"] == pytest.approx(0.8, abs=0.05)
    assert low["net_tvd_thickness"] > 0.9 * full["net_tvd_thickness"]  # was halved (26.7 vs 53.4 m)
    assert low["net_coverage"] == pytest.approx(0.5, abs=0.03)


# --------------------------------------------------------------------------- E6 / M7
ORDER = ["A", "B", "C"]


def _codes(names_md, md):
    picks = pd.DataFrame({"name": [n for n, _ in names_md], "md": [m for _, m in names_md]})
    return [ORDER[c] if c >= 0 else "-" for c in zones_from_picks(np.asarray(md, float), picks, ORDER)]


def test_e6_horizon_named_pick_crossed_upward_returns_to_zone_above():
    # enters B going down at 1000, climbs back through Top B at 1600 into A
    assert _codes([("A", 900), ("B", 1000), ("B", 1600)], [950, 1300, 1700]) == ["A", "B", "A"]


def test_e6_zone_entered_convention_and_fault_repeat_still_work():
    # Volve style: picks named after the zone entered; a climbing well enters A again
    assert _codes([("A", 900), ("B", 1000), ("A", 1600)], [950, 1300, 1700]) == ["A", "B", "A"]
    # repeated section across a fault going down: Top A, Top B, Top A, Top B
    assert _codes([("A", 900), ("B", 1000), ("A", 1100), ("B", 1200)], [950, 1050, 1150, 1250]) == ["A", "B", "A", "B"]


def test_e6_base_pick_leave_and_reenter_from_below():
    picks = [("A", 900), ("B", 1000), ("B Base", 1100), ("B Base", 1300), ("B", 1500)]
    md = [950, 1050, 1200, 1400, 1600]
    assert _codes(picks, md) == ["A", "B", "-", "B", "A"]
    p = pd.DataFrame({"name": [n for n, _ in picks], "md": [m for _, m in picks]})
    codes, rank, _ = zonation_from_picks(np.asarray(md, float), p, ORDER)
    assert rank[2] == pytest.approx(1.5)  # below B
    assert np.isnan(rank[[0, 1, 3, 4]]).all()


def test_e6_upward_exit_falls_back_to_stratigraphic_predecessor():
    # log starts inside B (no record of where the well came from): leaving upward -> A
    assert _codes([("B", 1000), ("B", 1600)], [950, 1300, 1700]) == ["-", "B", "A"]


def test_e6_steep_hole_repeated_pick_is_a_restatement():
    md = np.arange(900, 1800, 10.0)
    picks = pd.DataFrame({"name": ["A", "B", "B"], "md": [900.0, 1000.0, 1600.0]})
    steep = md.copy()  # vertical hole: cannot cross Top B upward
    codes, _, notes = zonation_from_picks(md, picks, ORDER, steep)
    assert (codes[md >= 1000] == 1).all() and "repeated pick" in notes[0]
    flat = np.where(md < 1000, md, 1000 - (md - 1000) * 0.05)  # climbing: an upward exit
    codes, _, notes = zonation_from_picks(md, picks, ORDER, flat)
    assert (codes[md >= 1600] == 0).all() and "upward" in notes[0]


def test_unzoned_rank_from_zone_log_and_classification():
    codes = {0: "Above", 1: "Upper", 2: "Lower", 4: "Below"}
    r = unzoned_rank_from_log(np.array([0, 1, 2, 4, np.nan]), codes, ["Upper", "Lower"])
    assert r[0] == -0.5 and r[3] == 1.5 and np.isnan(r[[1, 2, 4]]).all()


def test_m7_unzoned_stretch_below_base_is_reported():
    md = np.arange(0.0, 100.0, 1.0)
    zone = np.where(md < 20, 0, np.where(md < 40, 1, np.where(md < 70, -1, 1)))
    w = _well("W", md, np.full(md.size, 5000.0), md + 1000, {}, zone)
    w.unzoned_rank = np.where(zone == -1, 1.5, np.nan)
    p = _project(w)
    (rep,) = unzoned_stretches(p)
    assert rep["well"] == "W" and rep["metres"] == pytest.approx(30.0)
    assert rep["intervals"][0]["below"] == "B" and rep["intervals"][0]["mdTop"] == 40.0
    # and the zone runs next to it know their base was crossed
    runs = p.zone_intervals()
    assert runs[runs.zone == "B"]["exit_side"].tolist()[0] == "base"


def test_minor_unrelated_pick_does_not_move_a_zone_boundary():
    md = np.arange(1000, 1010, 1.0)
    zc = np.where(md < 1005, 0, 1)
    w = Well("P", 0, 0, 0, pd.DataFrame({"MD": md, "X": 0.0, "Y": 0.0, "TVDSS": md, "ZONE": zc}),
             [Top("B", 1004.5), Top("Fault F1", 1004.1)])
    p = Project("t", wells=[w], zones=[Zone(0, "A"), Zone(1, "B")])
    iv = p.zone_intervals().set_index("zone")
    assert iv.loc["A", "base_md"] == 1004.5 and iv.loc["B", "top_md"] == 1004.5


# --------------------------------------------------------------------------- M1
def test_m1_filter_summary_reports_weight_dominance():
    import json

    from logatlas.api.core import Api

    p = _project(_vertical(), _lateral_out_through_top())
    api = Api()
    api.set_project(p)

    def call(**params):
        env = json.loads(api.call("filter_summary", json.dumps(params)))
        assert env["ok"], env
        return env["result"]

    s = p.samples(["PHIT", "INCL"], Filter(zones=["B"]))
    w = s["W"].to_numpy()
    lat = (s.WELL == "L").to_numpy()
    md = call(filter={"zones": ["B"]})
    assert md["weighting"] == "md" and md["topWell"]["well"] == "L"
    assert md["topWell"]["share"] == pytest.approx(w[lat].sum() / w.sum())
    assert md["highAngleShare"] == pytest.approx(w[s.INCL.to_numpy() > 60].sum() / w.sum())
    assert md["highAngleShare"] > 0.9 and md["dominanceWarning"] == 0.5
    tvd = call(filter={"zones": ["B"], "weighting": "tvd"})
    assert tvd["topWell"]["well"] == "V" and tvd["highAngleShare"] < 0.35


# --------------------------------------------------------------------------- minor
def test_minor_all_zero_weights_are_not_silently_equal_weights():
    from logatlas.analysis.stats import describe

    d = describe(np.array([0.1, 0.2, 0.3]), np.zeros(3))
    assert d["weight"] == 0.0 and d["n"] == 3 and math.isnan(d["mean"]) and math.isnan(d["p50"])
    assert d["min"] == 0.1 and d["max"] == 0.3


def test_minor_antiparallel_survey_stations_do_not_explode():
    from logatlas.io.trajectory import minimum_curvature

    t = minimum_curvature(np.array([0.0, 1000.0, 1100.0]), np.array([90.0, 90.0, 90.0]), np.array([0.0, 0.0, 180.0]),
                          0.0, 0.0, 0.0)
    assert abs(t.tvdss[-1] - t.tvdss[-2]) < 1e-6  # was a 63.7 m TVD drop for horizontal hole


# --------------------------------------------------------------------------- M2
def test_m2_approximated_path_gets_distance_to_control_term():
    md = np.arange(0.0, 1001.0, 10.0)
    x, y, z = np.zeros(md.size), np.zeros(md.size), md.copy()
    _, base = path_geometry(md, x, y, z)
    _, unc = path_geometry(md, x, y, z, control_md=np.array([0.0, 400.0, 1000.0]))
    # vertical hole: only the depth term (default 5.6e-4) plus 0.1 x distance to the nearest control point
    dist = np.minimum.reduce([np.abs(md - c) for c in (0.0, 400.0, 1000.0)])
    assert unc == pytest.approx(np.hypot(base, 0.1 * dist))
    assert unc[md == 200][0] == pytest.approx(math.hypot(0.00056 * 200, 20.0))
    assert unc[md == 400][0] == pytest.approx(0.00056 * 400)


def test_m2_project_flags_approximate_wells():
    from logatlas.io.trajectory import Trajectory

    md = np.arange(0.0, 501.0, 10.0)
    df = pd.DataFrame({"MD": md, "X": 0.0, "Y": 0.0, "TVDSS": md, "ZONE": -1})
    approx = Well("P", 0.0, 0.0, 0.0, df.copy(), meta={"trajectory": "approximated from picks"})
    surveyed = Well("S", 0.0, 0.0, 0.0, df.copy(), meta={"trajectory": "survey (minimum curvature)"})
    p = Project("t", wells=[approx, surveyed])
    p.meta["trajectories"] = {"P": Trajectory(np.array([0.0, 500.0]), np.zeros(2), np.zeros(2), np.array([0, 500.0]),
                                              "approximated from picks")}
    p.update_geometry_curves()
    a = p.wells["P"].data.set_index("MD")["TVDUNC"]
    s = p.wells["S"].data.set_index("MD")["TVDUNC"]
    assert a[250.0] == pytest.approx(math.hypot(s[250.0], 25.0))
    assert a[500.0] == pytest.approx(s[500.0])
    assert "approximated" in p.curves["TVDUNC"].description
