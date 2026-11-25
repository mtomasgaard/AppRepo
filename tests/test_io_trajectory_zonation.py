"""Trajectory maths and zonation logic."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from logatlas.io import load_project
from logatlas.io.trajectory import Trajectory, from_control_points, minimum_curvature, simplify_path, vertical
from logatlas.io.zonation import (
    base_of, stratigraphic_order, strip_top, zone_names_from_logs, zones_from_log, zones_from_picks,
)


def test_minimum_curvature_quarter_circle():
    # build from vertical to horizontal (east) over 100 m: a quarter circle of radius 200/pi
    t = minimum_curvature([0, 100], [0, 90], [90, 90], x0=1000.0, y0=2000.0, kb=10.0)
    r = 100 / (math.pi / 2)
    assert t.x[-1] == pytest.approx(1000 + r, abs=1e-6)
    assert t.y[-1] == pytest.approx(2000, abs=1e-6)
    assert t.tvdss[-1] == pytest.approx(r - 10, abs=1e-6)
    assert t.tvdss[0] == pytest.approx(-10)


def test_minimum_curvature_straight_slant_and_vertical_start():
    # survey starting below MD 0: vertical to the first station, then a 30 deg slant to the north
    t = minimum_curvature([100, 200], [30, 30], [0, 0], 0.0, 0.0, 25.0)
    assert t.md[0] == 0
    i = np.searchsorted(t.md, 200)
    # 0-100 m: average of 0 and 30 deg by minimum curvature (arc), 100-200: straight
    dl = math.radians(30)
    rf = 2 / dl * math.tan(dl / 2)
    tvd_arc = 50 * (1 + math.cos(dl)) * rf
    north_arc = 50 * math.sin(dl) * rf
    assert t.tvdss[i] == pytest.approx(tvd_arc + 100 * math.cos(dl) - 25, abs=1e-6)
    assert t.y[i] == pytest.approx(north_arc + 100 * math.sin(dl), abs=1e-6)


def test_trajectory_interpolation_and_extrapolation():
    t = Trajectory(np.array([0, 100]), np.array([0, 0]), np.array([0, 0]), np.array([-10, 90]), "position table")
    x, y, z = t.interpolate(np.array([50, 150]))
    np.testing.assert_allclose(z, [40, 140])
    v = vertical(5, 6, 20)
    _, _, z = v.interpolate(np.array([100.0]))
    assert z[0] == pytest.approx(80) and v.approximate


def test_control_points_drop_inconsistent_pick():
    # second pick would need 500 m of lateral movement in 10 m of hole -> dropped
    t = from_control_points(np.array([100, 110, 200]), np.array([0, 500, 0]), np.array([0, 0, 0]),
                            np.array([75, 85, 175]), 0, 0, 25)
    assert t.method == "approximated from picks"
    assert 110 not in t.md.tolist()
    assert t.max_inclination() == pytest.approx(0, abs=1e-6)


def test_simplify_keeps_flags_and_ends():
    x = np.linspace(0, 100, 101)
    keep = np.zeros(101, dtype=bool)
    keep[40] = True
    idx = simplify_path(x, np.zeros(101), np.zeros(101), 0.1, keep)
    assert idx.tolist() == [0, 40, 100]


def test_pick_names():
    assert strip_top("Hugin Fm. Top") == "Hugin Fm."
    assert strip_top("TopVolantis") == "Volantis"
    assert strip_top("Topaz") == "Topaz"
    assert base_of("Hugin Fm. Base") == "Hugin Fm."
    assert base_of("BaseVolantis") == "Volantis"
    assert base_of("Basement") is None


def _picks(rows):
    return pd.DataFrame(rows, columns=["well", "name", "md"])


def test_order_with_partial_picks():
    p = _picks([("W1", "A", 10), ("W1", "B", 20), ("W1", "D", 40),
                ("W2", "B", 15), ("W2", "C", 25), ("W2", "D", 35),
                ("W3", "A", 5), ("W3", "C", 30)])
    assert stratigraphic_order(p) == ["A", "B", "C", "D"]


def test_coincident_picks_start_deepest_zone():
    p = _picks([("W1", "A", 10), ("W1", "B", 10), ("W1", "C", 20), ("W2", "A", 5), ("W2", "B", 8), ("W2", "C", 12)])
    order = stratigraphic_order(p)
    assert order == ["A", "B", "C"]
    codes = zones_from_picks(np.array([5, 10, 15, 25]), p[p.well == "W1"], order)
    assert codes.tolist() == [-1, 1, 1, 2]


def test_base_pick_ends_zone_and_repeats():
    p = _picks([("W", "A", 10), ("W", "A Base", 20), ("W", "B", 30), ("W", "A", 40)])
    order = stratigraphic_order(p)
    assert order == ["A", "B"]
    codes = zones_from_picks(np.array([5, 15, 25, 35, 45]), p, order)
    assert codes.tolist() == [-1, 0, -1, 1, 0]  # base ends A; well climbs back into A at 40


def test_cyclic_relations_do_not_crash():
    p = _picks([("W1", "A", 10), ("W1", "B", 20), ("W2", "B", 10), ("W2", "A", 20)])
    assert sorted(stratigraphic_order(p)) == ["A", "B"]


def test_zone_log_mapping():
    codes = {0: "Above", 1: "Upper", 2: "Lower", 9: "Below"}
    order = zone_names_from_logs([codes, {1: "Upper", 3: "Extra"}], exclude=["Above", "Below"])
    assert order == ["Upper", "Lower", "Extra"]
    z = zones_from_log(np.array([0, 1, 2, 9, np.nan]), codes, order)
    assert z.tolist() == [-1, 0, 1, -1, -1]


def test_zone_switches_at_first_sample_at_or_below_pick(tmp_path):
    (tmp_path / "wells").mkdir()
    (tmp_path / "wells" / "W.csv").write_text("MD,GR\n" + "".join(f"{m},{m}\n" for m in range(100, 111)))
    (tmp_path / "tops.csv").write_text("well,pick,md\nW,Upper Top,102.5\nW,Lower Top,106\n")
    (tmp_path / "project.json").write_text('{"focusZones": ["Lower", "Nope"]}')
    p = load_project(tmp_path)
    z = p.wells["W"].data["ZONE"].tolist()
    assert z == [-1, -1, -1, 0, 0, 0, 1, 1, 1, 1, 1]
    zi = p.zone_intervals()
    assert zi.loc[zi.zone == "Upper", "top_md"].item() == pytest.approx(102.5)
    assert p.meta["focusZones"] == ["Lower"]
    assert any("Nope" in w for w in p.meta["warnings"])


def test_picks_only_well_and_survey_well(tmp_path):
    (tmp_path / "tops.csv").write_text(
        "well,pick,md,tvdss,x,y\nP,A Top,1000,975,10,20\nP,B Top,1100,1070,30,20\n"
        "S,A Top,500,,,\nS,B Top,600,,,\n")
    (tmp_path / "wellheads.csv").write_text("well,x,y,kb\nP,10,20,25\nS,0,0,30\n")
    (tmp_path / "trajectories").mkdir()
    (tmp_path / "trajectories" / "S.csv").write_text("md,inc,azi\n0,0,0\n1000,0,0\n")
    p = load_project(tmp_path)
    w = p.wells["P"]
    assert w.meta["trajectory"] == "approximated from picks"
    d = w.data
    assert d["MD"].iloc[0] == 1000 and d["MD"].iloc[-1] == 1100
    assert np.all(np.diff(d["MD"]) <= 1.0 + 1e-9)
    assert set(d["ZONE"]) == {0, 1}
    s = p.wells["S"]
    assert s.meta["trajectory"] == "survey (minimum curvature)"
    # picks without coordinates get them from the trajectory
    assert s.tops[0].tvdss == pytest.approx(470) and s.tops[0].x == pytest.approx(0)
