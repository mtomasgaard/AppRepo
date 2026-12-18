"""Performance work must not change results: the columnar sample store against the
well-by-well table it replaced, and its invalidation (docs/performance.md)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from logatlas.api import Api
from logatlas.io.project import load_project
from logatlas.analysis.zones import _zone_geometry, well_zone_table
from logatlas.model import Exclusion, Filter, Project

sys.path.insert(0, str(Path(__file__).resolve().parent))
from perf_reference import reference_samples, reference_zone_geometry  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
DROGON = REPO / "data" / "drogon"


def _marking(kind: str) -> dict:
    if kind == "range":
        return {"groups": [{"key": "r", "include": [{"kind": "range", "curve": "PHIT", "min": 0.2}], "exclude": []}]}
    if kind == "polygon":
        return {"groups": [{"key": "p", "include": [{"kind": "polygon", "x": "PHIT", "y": "KLOGH", "logY": True,
                                                       "points": [[0.15, 1], [0.35, 1], [0.35, 3000], [0.15, 3000]]}],
                            "exclude": [{"kind": "range", "curve": "TVDSS", "max": 1600}]}], "invert": True}
    return {"groups": [{"key": "w", "include": [{"kind": "wells", "wells": ["55_33-A-4", "55_33-1"]},
                                                 {"kind": "intervals", "intervals": [{"well": "55_33-2", "mdMin": 1700, "mdMax": 1800}]}],
                        "exclude": []}]}


FILTERS = [
    {},
    {"zones": ["Therys"]},
    {"zones": ["Valysar", "Volon"], "cutoffs": [{"curve": "VSH", "max": 0.5}, {"curve": "INCL", "max": 60}]},
    {"wells": ["55_33-A-4", "55_33-2"], "weighting": "tvd"},
    {"weighting": "equal", "discrete": {"FACIES": [1, 2]}, "tvdssRange": [1600, 1700]},
    {"mdRange": [1700, 2500], "applyExclusions": False},
    {"wells": []},
    {"selections": [{"mode": "keep", "marking": _marking("range")}]},
    {"selections": [{"mode": "exclude", "marking": _marking("polygon")}], "zones": ["Therys"]},
    {"selections": [{"mode": "keep", "marking": _marking("wells")}], "cutoffs": [{"curve": "SW", "min": 0.1}]},
]


@pytest.fixture(scope="module")
def drogon() -> Project:
    if not (DROGON / "project.json").is_file():
        pytest.skip("data/drogon not present")
    api = Api()
    api.set_project(load_project(DROGON))
    p = api.project
    p.exclusions = [Exclusion("55_33-A-4", 1700.0, 1720.0, "bad hole"), Exclusion("55_33-2", 1650.0, 1700.0, "", ["PHIT", "KLOGH"])]
    return p


@pytest.mark.parametrize("fd", FILTERS)
@pytest.mark.parametrize("curves", [["PHIT", "KLOGH"], ["SW", "FACIES", "NOT_A_CURVE"], [], None])
def test_store_equals_reference_drogon(drogon, fd, curves):
    flt = Filter.from_dict(fd)
    for dropna in (None, "any"):
        new = drogon.samples(curves, flt, dropna=dropna)
        old = reference_samples(drogon, curves, flt, dropna=dropna)
        pd.testing.assert_frame_equal(new, old, check_dtype=True, check_categorical=True)


def test_store_invalidation(drogon):
    flt = Filter.from_dict({"zones": ["Therys"]})
    before = drogon.samples(["PHIT"], flt)
    s0 = drogon.sample_store()
    assert drogon.sample_store() is s0  # reused while nothing changed
    w = next(iter(drogon.wells.values()))
    # replacing a well's DataFrame is detected without touch()
    old_df = w.data
    w.data = old_df.copy()
    w.data["PHIT"] = 0.123
    assert drogon.sample_store() is not s0
    changed = drogon.samples(["PHIT"], flt)
    pd.testing.assert_frame_equal(changed, reference_samples(drogon, ["PHIT"], flt))
    # an in-place column change needs touch(); then it is seen
    s1 = drogon.sample_store()
    w.data["PHIT"] = 0.321
    drogon.touch()
    assert drogon.sample_store() is not s1
    assert np.allclose(drogon.samples(["PHIT"], Filter(wells=[w.name]))["PHIT"].dropna(), 0.321)
    w.data = old_df
    pd.testing.assert_frame_equal(drogon.samples(["PHIT"], flt), before)


def test_zonation_and_geometry_changes_reach_the_store(tmp_path):
    if not (DROGON / "project.json").is_file():
        pytest.skip("data/drogon not present")
    api = Api()
    api.set_project(load_project(DROGON))
    p = api.project
    a = p.samples([], Filter.from_dict({"zones": ["Therys"]}))
    r = json.loads(api.call("set_zonation", json.dumps({"source": "curve", "curve": "Zone", "exclude": ["Above"]})))
    assert r["ok"], r
    b = p.samples([], Filter.from_dict({"zones": ["Below"]}))
    assert len(b) > 0 and len(a) > 0
    pd.testing.assert_frame_equal(b, reference_samples(p, [], Filter.from_dict({"zones": ["Below"]})))
    incl0 = p.samples(["INCL"], Filter(weighting="tvd"))
    r = json.loads(api.call("set_position_uncertainty", json.dumps({"inclinationDeg": 1.0})))
    assert r["ok"], r
    pd.testing.assert_frame_equal(p.samples(["TVDUNC"], Filter()), reference_samples(p, ["TVDUNC"], Filter()))
    pd.testing.assert_frame_equal(p.samples(["INCL"], Filter(weighting="tvd")), incl0)


def test_store_memory_bound(drogon, monkeypatch):
    monkeypatch.setenv("LOGATLAS_STORE_MB", "0.2")
    drogon.touch()
    store = drogon.sample_store()
    for c in ("PHIT", "KLOGH", "SW", "VSH"):
        assert store.column(c) is drogon._columns.cols[c]  # the project's one copy: adopted, outside the budget
    assert not store._lru
    # columns that are not views of that copy are concatenated into the bounded LRU
    monkeypatch.delitem(drogon.__dict__, "_columns")
    drogon.touch()
    store = drogon.sample_store()
    for c in ("PHIT", "KLOGH", "SW", "VSH"):
        store.column(c)
    assert len(store._lru) == 1  # only the most recent curve is kept under a tiny budget
    pd.testing.assert_frame_equal(drogon.samples(["PHIT", "SW"], Filter()), reference_samples(drogon, ["PHIT", "SW"], Filter()))
    drogon.touch()


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("synth") / "S"
    subprocess.run([sys.executable, str(REPO / "scripts/make_synthetic_field.py"), "--tier", "S", "--out", str(out), "--jobs", "1"],
                   check=True, capture_output=True)
    return out


def test_store_equals_reference_synthetic(synthetic):
    api = Api()
    api.set_project(load_project(synthetic))
    p = api.project
    zones = [z.name for z in p.zones]
    p.exclusions = [Exclusion(next(iter(p.wells)), 2500.0, 2600.0)]
    for fd in ({}, {"zones": zones[:2], "cutoffs": [{"curve": "VSH", "max": 0.4}]}, {"weighting": "tvd", "zones": zones[3:]},
               {"selections": [{"mode": "keep", "marking": {"groups": [{"key": "r", "include": [
                   {"kind": "range", "curve": "PHIT", "min": 0.15}], "exclude": []}]}}]}):
        flt = Filter.from_dict(fd)
        pd.testing.assert_frame_equal(p.samples(["PHIT", "GR", "KLOGH"], flt, "any"), reference_samples(p, ["PHIT", "GR", "KLOGH"], flt, "any"))
        pd.testing.assert_frame_equal(p.samples(None, flt), reference_samples(p, None, flt))


@pytest.mark.parametrize("fd", [{}, {"zones": ["Therys"]}, {"wells": ["55_33-A-4", "55_33-2"], "zones": ["Valysar", "Volon"]}, {"wells": []}])
def test_zone_geometry_equals_reference(drogon, fd):
    flt = Filter.from_dict(fd)
    for incl in (60.0, 30.0):
        pd.testing.assert_frame_equal(_zone_geometry(drogon, flt, incl), reference_zone_geometry(drogon, flt, incl))
    pd.testing.assert_frame_equal(drogon.zone_intervals(wells=flt.wells), drogon._zone_intervals(wells=flt.wells))


def test_zone_geometry_synthetic_equals_reference(synthetic):
    api = Api()
    api.set_project(load_project(synthetic))
    p = api.project
    for fd in ({}, {"zones": [z.name for z in p.zones][2:5]}):
        flt = Filter.from_dict(fd)
        pd.testing.assert_frame_equal(_zone_geometry(p, flt), reference_zone_geometry(p, flt))
    t = well_zone_table(p, ["PHIT"], Filter())
    assert len(t) and t["PHIT__n"].sum() > 0


def test_selection_cache_follows_exclusions_and_filters(drogon):
    flt = Filter.from_dict({"zones": ["Therys"], "cutoffs": [{"curve": "PHIT", "min": 0.1}]})
    saved = list(drogon.exclusions)
    try:
        a = drogon.samples(["PHIT"], flt)
        pd.testing.assert_frame_equal(drogon.samples(["PHIT"], flt), a)  # from the remembered rows
        well = a["WELL"].iloc[0]
        lo, hi = float(a["MD"].iloc[0]), float(a["MD"].iloc[10])
        drogon.exclusions = saved + [Exclusion(well, lo, hi)]
        b = drogon.samples(["PHIT"], flt)
        assert len(b) == len(a) - 11
        pd.testing.assert_frame_equal(b, reference_samples(drogon, ["PHIT"], flt))
        drogon.exclusions = saved + [Exclusion(well, lo, hi, "", ["PHIT"])]  # blanking fails the PHIT cutoff
        pd.testing.assert_frame_equal(drogon.samples(["PHIT"], flt), reference_samples(drogon, ["PHIT"], flt))
        # polygons longer than numpy's print threshold must not share a cache entry
        pts = [[0.1 + 1e-4 * i, 1.0] for i in range(1500)] + [[0.3, 2000.0], [0.1, 2000.0]]

        def lasso(points):
            return Filter.from_dict({"selections": [{"mode": "keep", "marking": {"groups": [{"key": "x", "include": [
                {"kind": "polygon", "x": "PHIT", "y": "KLOGH", "points": points}], "exclude": []}]}}]})

        f1, f2 = lasso(pts), lasso(pts[:-1] + [[0.2, 2000.0]])
        pd.testing.assert_frame_equal(drogon.samples(["PHIT"], f1), reference_samples(drogon, ["PHIT"], f1))
        pd.testing.assert_frame_equal(drogon.samples(["PHIT"], f2), reference_samples(drogon, ["PHIT"], f2))
    finally:
        drogon.exclusions = saved


def test_rebuild_keeps_what_did_not_change():
    """A data edit (set_exclusions) rebuilds the store; unchanged depths and positions keep their
    sample thickness and grid-cell locations, an in-place change is seen."""
    if not (DROGON / "project.json").is_file():
        pytest.skip("data/drogon not present")
    from logatlas.grid.wells import locate_rows

    api = Api()
    api.call("open_sample", json.dumps({"id": "drogon"}))
    p = api.project
    s0 = p.sample_store()
    grid = None
    if json.loads(api.call("grid_load", "{}"))["ok"]:
        grid = p.grid
        cells0 = locate_rows(grid, p, np.arange(s0.n))
    w = next(iter(p.wells.values()))
    w.data.loc[w.data.index[:5], "PHIT"] = 0.777  # an in-place edit, then a data-quality edit
    assert json.loads(api.call("set_exclusions", json.dumps({"exclusions": []})))["ok"]
    s1 = p.sample_store()
    assert s1 is not s0 and s1.column("DMD") is s0.column("DMD") and s1.same_positions(s0)
    assert (p.samples(["PHIT"], Filter(wells=[w.name]))["PHIT"].iloc[:5] == 0.777).all()
    if grid is not None:
        assert grid.__dict__["_row_cells"][1] is not None
        np.testing.assert_array_equal(locate_rows(grid, p, np.arange(s1.n)), cells0)
        assert grid.__dict__["_row_cells"][0] is s1


def test_concurrent_first_requests_compute_once(drogon):
    import threading
    import time

    calls = []

    def slow():
        calls.append(1)
        time.sleep(0.2)
        return object()

    out = []
    threads = [threading.Thread(target=lambda: out.append(drogon.memo(("t", 1), slow))) for _ in range(4)]
    threads += [threading.Thread(target=lambda: out.append(drogon.derived(("t", 2), slow))) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 2 and len({id(o) for o in out}) == 2


def test_a_large_project_is_closed_before_the_next_is_read(monkeypatch, tmp_path):
    if not (DROGON / "project.json").is_file():
        pytest.skip("data/drogon not present")
    import logatlas.api.endpoints_project as ep

    api = Api()
    assert json.loads(api.call("open_project", json.dumps({"path": str(DROGON)})))["ok"]
    monkeypatch.setattr(ep, "CLOSE_BEFORE_OPEN_SAMPLES", 0)  # Drogon counts as large now
    (tmp_path / "empty").mkdir()
    env = json.loads(api.call("open_project", json.dumps({"path": str(tmp_path / "empty")})))
    assert not env["ok"] and "previous project was closed" in env["error"]["message"]
    assert api.project is None
    assert json.loads(api.call("open_project", json.dumps({"path": str(DROGON)})))["ok"]
    assert json.loads(api.call("open_project", json.dumps({"path": str(DROGON)})))["ok"]  # re-open works


def test_idw_frame_weights_once_and_in_chunks_only_when_huge(monkeypatch):
    from logatlas.analysis import spatial

    rng = np.random.default_rng(5)
    px, py, top, base = rng.uniform(0, 5000, (4, 300))
    qx, qy = rng.uniform(0, 5000, (2, 4000))
    new = spatial._idw_surfaces(px, py, [top, base], qx, qy)
    np.testing.assert_array_equal(new[0], spatial._idw_surface(px, py, top, qx, qy))
    np.testing.assert_array_equal(new[1], spatial._idw_surface(px, py, base, qx, qy))
    monkeypatch.setattr(spatial, "IDW_MATRIX_BYTES", 300 * 8 * 100)  # force chunks of 25 rows
    chunked = spatial._idw_surfaces(px, py, [top, base], qx, qy)
    np.testing.assert_allclose(chunked[0], new[0], rtol=1e-13, atol=0)
    np.testing.assert_allclose(chunked[1], new[1], rtol=1e-13, atol=0)
