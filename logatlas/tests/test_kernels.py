"""Compiled kernels (logatlas.kernels, docs/performance.md section 17): bit-identical to the
numpy code they replace, off with LOGATLAS_NUMBA=0, and the app answers every benchmark
scenario identically with them on and off (Drogon, Volve, synthetic tier S)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from logatlas import kernels
from logatlas.api import Api

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import perf_reference as ref  # noqa: E402
from test_perf_equality import _without_timings, load_bench  # noqa: E402

needs_numba = pytest.mark.skipif(not kernels.available(), reason="Numba not installed or LOGATLAS_NUMBA=0")


# ------------------------------------------------------------------ Gibbs sampler
def _problem(n: int, seed: int, kind: str):
    r = np.random.default_rng(seed)
    x = np.sort(r.random(n)) * n / 10
    h = np.abs(x[:, None] - x[None, :])
    if kind == "hole":  # damped cosine: negative correlations, so negative Cholesky entries
        c = np.exp(-h / 3) * np.cos(h)
    else:
        c = 0.9 ** h
    c = c + 1e-6 * np.eye(n)
    L = np.linalg.cholesky(c)
    t = r.normal(size=n) * 0.5
    cls = r.integers(0, 3, n)
    lo = np.where(cls == 0, -np.inf, np.where(cls == 1, t, t - 1.0))
    hi = np.where(cls == 0, t, np.where(cls == 1, np.inf, t + 0.3))
    return L, lo, hi


@needs_numba
@pytest.mark.parametrize("n,seed,kind,sweeps", [(1, 1, "exp", 10), (7, 2, "exp", 10), (60, 3, "hole", 20), (150, 4, "exp", 12),
                                                (220, 5, "hole", 10)])
def test_gibbs_sweeps_bit_identical(monkeypatch, n, seed, kind, sweeps):
    from logatlas.modeling import facies as fc

    assert kernels.require("gibbs_sweeps") is not None
    L, lo, hi = _problem(n, seed, kind)
    d_ref, d_new, d_off = {}, {}, {}
    y_ref = ref.reference_sample_truncated(L, lo, hi, np.random.default_rng(seed), sweeps, d_ref)
    rng = np.random.default_rng(seed)
    y_new = fc.sample_truncated(L, lo, hi, rng, sweeps, d_new)
    monkeypatch.setenv("LOGATLAS_NUMBA", "0")
    assert kernels.get("gibbs_sweeps") is None
    rng_off = np.random.default_rng(seed)
    y_off = fc.sample_truncated(L, lo, hi, rng_off, sweeps, d_off)
    assert y_new.tobytes() == y_ref.tobytes() == y_off.tobytes()
    assert d_new == d_ref == d_off
    assert rng.random() == rng_off.random()  # the generator is left in the same state


@needs_numba
def test_gibbs_kernel_on_non_finite_input():
    """NaN and infinite values take the exact (NaN-aware) loop: same numbers as numpy, NaN included."""
    from logatlas.modeling import facies as fc

    k = kernels.require("gibbs_sweeps")
    L, lo, hi = _problem(40, 9, "hole")
    lo[5], hi[11] = np.nan, np.nan
    lo[20], hi[20] = -np.inf, -np.inf
    for chain in range(2):
        a = ref.ReferenceChain(L, lo, hi, np.random.default_rng(chain))
        b = fc._Chain(L, lo, hi, np.random.default_rng(chain))
        with np.errstate(invalid="ignore"):
            for _ in range(3):
                a.sweep()
            b.sweeps(3, k)
        assert np.array_equal(np.array(a.trace), np.array(b.trace), equal_nan=True)


@needs_numba
def test_truncated_normal_scalar_identical():
    """The compiled draw against facies._truncated_normal on edge and tail values."""
    from logatlas.modeling import facies as fc

    k = kernels.require("gibbs_sweeps")
    vals = [-np.inf, -40.0, -8.5, -1.0, -1e-9, 0.0, 1e-9, 0.3, 2.0, 9.0, 38.0, np.inf]
    us = [0.0, 1e-15, 1e-6, 0.25, 0.5, 0.75, 1 - 1e-9, 1.0]
    for a in vals:
        for b in vals:
            for u in us:
                for w0, d in ((0.0, 1.0), (-0.7, 1.0), (0.4, -2.0)):
                    # one variable: y = d w, bounds (a - y + d w) / d, widened to contain w (as the sweep does)
                    lt = np.array([[d]])
                    with np.errstate(invalid="ignore"):
                        base = d * w0 - d * w0
                        x1, x2 = (a - base) / d, (b - base) / d
                    lower, upper = (x1, x2) if d > 0 else (x2, x1)
                    want = fc._truncated_normal(min(lower, w0), max(upper, w0), u)
                    w, y = np.array([w0]), np.array([d * w0])
                    k(lt, np.array([a]), np.array([b]), w, y, np.array([[u]]), np.empty((1, 1)))
                    assert w[0] == want or (np.isnan(w[0]) and np.isnan(want)), (a, b, u, w0, d, w[0], want)


def test_kernels_switch(monkeypatch):
    monkeypatch.setenv("LOGATLAS_NUMBA", "0")
    assert not kernels.wanted() and kernels.get("gibbs_sweeps") is None and kernels.require("gibbs_sweeps") is None
    st = kernels.status()
    assert st["wanted"] is False
    monkeypatch.setenv("LOGATLAS_NUMBA", "1")
    assert kernels.wanted()


def test_run_parallel_order_and_errors():
    assert kernels.run_parallel([lambda i=i: i * i for i in range(5)]) == [0, 1, 4, 9, 16]

    def boom():
        raise ValueError("x")

    with pytest.raises(ValueError):
        kernels.run_parallel([lambda: 1, boom])


_CONCURRENT = """
import threading, numpy as np, numba
from logatlas import kernels
vol, idw, cells = kernels.require("volumes"), kernels.require("idw"), kernels.require("cells")
n = 200_000
r = np.random.default_rng(0)
X, Y, Z = (r.random((n, 8)).astype(np.float32) for _ in range(3))
qx, qy, px, py = r.random(4000), r.random(4000), r.random(300), r.random(300)
def volumes():
    for _ in range(4):
        vol["hexahedron_volumes"](X, Y, Z, np.empty(n))
def weights():
    for _ in range(4):
        idw["weights"](qx, qy, px, py, np.empty((4000, 300)), np.empty(4000))
ts = [threading.Thread(target=f) for f in (volumes, weights, volumes, weights)]
[t.start() for t in ts]
[t.join() for t in ts]
print("done", numba.threading_layer())
"""


@needs_numba
def test_parallel_kernels_from_several_threads_on_the_fallback_threading_layer():
    """Requests arrive on several threads. Numba's ``workqueue`` layer (what is left when neither
    TBB nor an OpenMP runtime loads on a machine) ends the process when two parallel kernels run
    at once, so they run one at a time (``kernels.one_at_a_time``)."""
    import os

    env = {**os.environ, "NUMBA_THREADING_LAYER": "workqueue", "PYTHONPATH": str(REPO)}
    out = subprocess.run([sys.executable, "-c", _CONCURRENT], env=env, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0 and "done workqueue" in out.stdout, out.stderr[-2000:]


@needs_numba
def test_a_kernel_that_cannot_be_built_turns_only_itself_off(monkeypatch):
    """A kernel module that fails to import (e.g. a C symbol missing on some machine) must not
    take the other kernels, the warm-up or a request with it: the numpy code answers."""
    monkeypatch.setitem(kernels._MODULES, "broken", "no_such_module")
    assert kernels.require("broken") is None and "broken" in kernels.status()["failed"]
    assert kernels.get("broken") is None
    assert kernels.require("volumes") is not None
    assert kernels.wait_ready() is False  # not all are ready, and nothing raised
    kernels.warm_up(background=False)
    monkeypatch.delitem(kernels._failed, "broken")


# ------------------------------------------------------------------ the app, kernels on and off
@pytest.fixture(scope="module")
def tier_s(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("synth") / "S"
    subprocess.run([sys.executable, str(REPO / "scripts/make_synthetic_field.py"), "--tier", "S", "--out", str(out), "--jobs", "1"],
                   check=True, capture_output=True)
    return out


def scenario_answers(bench, source: dict) -> dict[str, str]:
    api = Api()
    api.call("open_sample" if "id" in source else "open_project", json.dumps(source))
    api.call("grid_load", "{}")
    summary = json.loads(api.call("project_summary", "{}"))["result"]

    def call(method, params):
        env = json.loads(api.call(method, json.dumps(params)))
        return bench.Reply(method, env["ok"], env.get("ms"), 0.0, 0, None, env.get("result"))

    ctx = bench.build_context(summary, call)
    out = {}
    for sc in bench.SCENARIOS:
        if sc.mutates or (sc.needs_grid and not ctx["grid"]):
            continue
        for v in (0, 1):
            prev = []
            for wave in sc.waves(ctx, v):
                replies = []
                for i, (method, params) in enumerate(bench.resolve(wave, prev)):
                    text = api.call(method, json.dumps(params))
                    out[f"{sc.name}/{v}/{len(prev)}/{i}/{method}"] = _without_timings(text)
                    env = json.loads(text)
                    replies.append(bench.Reply(method, env["ok"], None, 0.0, 0, None, env.get("result")))
                prev.append(replies)
    return out


@needs_numba
@pytest.mark.parametrize("which", ["drogon", "volve", "S"])
def test_scenarios_identical_kernels_on_and_off(monkeypatch, which, request):
    from logatlas.samples import data_dir

    if which == "S":
        source = {"path": str(request.getfixturevalue("tier_s"))}
    else:
        if not (data_dir() / which / "project.json").is_file():
            pytest.skip(f"data/{which} not present")
        source = {"id": which}
    bench = load_bench()
    kernels.warm_up(background=False)
    on = scenario_answers(bench, source)
    monkeypatch.setenv("LOGATLAS_NUMBA", "0")
    off = scenario_answers(bench, source)
    assert on.keys() == off.keys()
    differ = [k for k in on if on[k] != off[k]]
    assert not differ, f"{len(differ)} of {len(on)} responses differ, e.g. {differ[:5]}"


# ------------------------------------------------------------------ cell location
def _grid_api(source: dict):
    from logatlas.api.endpoints_grid import _grid

    api = Api()
    api.call("open_sample" if "id" in source else "open_project", json.dumps(source))
    assert json.loads(api.call("grid_load", "{}"))["ok"]
    return api, _grid(api)


@needs_numba
@pytest.mark.parametrize("which", ["drogon", "volve", "S"])
def test_locator_same_cells_as_xtgeo(which, request):
    """Every sample, random points in the grid's box, and points on faces / edges / corners."""
    import xtgeo._internal as xi

    from logatlas.grid import wells as gw
    from logatlas.samples import data_dir

    if which == "S":
        source = {"path": str(request.getfixturevalue("tier_s"))}
    elif (data_dir() / which / "grid").is_dir():
        source = {"id": which}
    else:
        pytest.skip(f"no grid for {which}")
    fns = kernels.require("cells")
    api, model = _grid_api(source)
    store = api.project.sample_store()
    x, y, z = (np.asarray(store.column(c), dtype=np.float64) for c in ("X", "Y", "TVDSS"))
    near = gw._inside_bounds(model, x, y, z)
    pts = np.column_stack([x[near], y[near], z[near]])
    rng = np.random.default_rng(3)
    lo = np.array([np.nanmin(model.X) + model.origin[0], np.nanmin(model.Y) + model.origin[1], np.nanmin(model.Z)])
    hi = np.array([np.nanmax(model.X) + model.origin[0], np.nanmax(model.Y) + model.origin[1], np.nanmax(model.Z)])
    pts = np.vstack([pts, lo + rng.random((5000, 3)) * (hi - lo)])
    new = gw.locate(model, pts[:, 0], pts[:, 1], pts[:, 2])
    old = ref.reference_locate(model, pts[:, 0], pts[:, 1], pts[:, 2])
    assert np.array_equal(new, old), f"{int((new != old).any(axis=1).sum())} of {len(pts)} points in other cells"
    # on faces, edges and corners a point is in several cells: the compiled locator's cell is one
    # that xtgeo's own test says contains it, and "in no cell" agrees with xtgeo
    xg = model.xgrid
    coords, zcorn = np.ascontiguousarray(xg._coordsv), np.ascontiguousarray(xg._zcornsv)
    gcpp = xg._get_grid_cpp()
    cn = np.empty((8, 3))
    face = []
    for _ in range(300):
        i, j, k = (int(rng.integers(d)) for d in (xg.ncol, xg.nrow, xg.nlay))
        fns["corners"](coords, zcorn, i, j, k, cn)
        ref_corners = np.asarray(gcpp.get_cell_corners_from_ijk(i, j, k).to_numpy()).reshape(8, 3)
        assert np.array_equal(cn, ref_corners, equal_nan=True)  # the corners bit for bit as xtgeo's
        c = cn.copy()
        face += [c[rng.integers(8)], c[[0, 1, 2, 3]].mean(0), c[[0, 1, 4, 5]].mean(0), (c[0] + c[4]) / 2]
    face = np.array(face)
    new = gw.locate(model, face[:, 0], face[:, 1], face[:, 2])
    old = ref.reference_locate(model, face[:, 0], face[:, 1], face[:, 2])
    assert np.array_equal(new[:, 0] < 0, old[:, 0] < 0)
    for p, c in zip(face, new):
        if c[0] >= 0:
            corners = xi.grid3d.CellCorners(np.asarray(gcpp.get_cell_corners_from_ijk(*map(int, c)).to_numpy()).ravel().copy())
            assert xi.grid3d.is_point_in_cell(xi.xyz.Point(*map(float, p)), corners, xi.geometry.Optimized)


@needs_numba
def test_cell_locations_kept_on_disk(tmp_path, monkeypatch, request):
    import os

    from logatlas.grid import wells as gw

    monkeypatch.setenv("LOGATLAS_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("LOGATLAS_PRELOCATE", "0")  # the test runs it itself
    kernels.require("cells")
    src = {"path": str(request.getfixturevalue("tier_s"))}
    api, model = _grid_api(src)
    store = api.project.sample_store()
    monkeypatch.setenv("LOGATLAS_PRELOCATE", "1")
    assert gw.prelocate(model, api.project)
    first = model.__dict__["_row_cells"][1].copy()
    assert len(list((tmp_path / "cache" / "cells").glob("*.npy"))) == 1
    monkeypatch.setenv("LOGATLAS_PRELOCATE", "0")
    api2, model2 = _grid_api(src)
    cells = gw._cell_cache_load(model2, api2.project.sample_store())
    assert cells is not None and np.array_equal(cells, first)  # a hit equals locating
    assert np.array_equal(gw.locate_rows(model2, api2.project, np.arange(store.n)).astype(np.int32), first)
    os.utime(model2.geometry_file, ns=(1, 1))  # the grid file changed: a miss
    assert gw._cell_cache_load(model2, api2.project.sample_store()) is None
    for f in (tmp_path / "cache" / "cells").glob("*.npy"):
        f.write_bytes(b"garbage")  # a damaged entry: a miss, never an error
    assert gw._cell_cache_load(model, store) is None


# ------------------------------------------------------------------ bulk volumes, IDW weights
@needs_numba
@pytest.mark.parametrize("which", ["drogon", "volve", "S"])
def test_bulk_volumes_bit_identical(monkeypatch, which, request):
    from logatlas.samples import data_dir
    from logatlas.simready import geometry

    if which == "S":
        source = {"path": str(request.getfixturevalue("tier_s"))}
    elif (data_dir() / which / "grid").is_dir():
        source = {"id": which}
    else:
        pytest.skip(f"no grid for {which}")
    monkeypatch.setenv("LOGATLAS_PRELOCATE", "0")
    kernels.require("volumes")
    _, model = _grid_api(source)
    new = geometry.bulk_volumes(model).copy()
    geometry._BULK.pop(model, None)
    monkeypatch.setenv("LOGATLAS_NUMBA", "0")
    old = geometry.bulk_volumes(model)
    assert new.tobytes() == old.tobytes()
    # the part above a contact: scalar and per-cell depths, both rules
    z = model.Z
    zmid = float(np.nanmedian(z))
    depths = [zmid, float(np.nanpercentile(z, 20)), np.full(model.dims, zmid) + np.random.default_rng(0).normal(0, 5, model.dims)]
    for depth in depths:
        for rule in ("partial", "centre"):
            monkeypatch.setenv("LOGATLAS_NUMBA", "1")
            a = geometry.fraction_above(model, depth, rule)
            monkeypatch.setenv("LOGATLAS_NUMBA", "0")
            b = geometry.fraction_above(model, depth, rule)
            assert a.tobytes() == b.tobytes(), rule


@needs_numba
@pytest.mark.parametrize("n,m", [(1, 1), (5, 7), (40, 8), (300, 129), (77, 1000), (10, 4100)])
def test_idw_weights_bit_identical(monkeypatch, n, m):
    from logatlas.analysis import spatial

    rs = kernels.require("idw")["row_sum"]
    r = np.random.default_rng(n * 1000 + m)
    px, py = r.random(m) * 5000, r.random(m) * 5000
    qx, qy = r.random(n) * 5000, r.random(n) * 5000
    qx[0], qy[0] = px[0], py[0]  # a query on a reference well (distance below 1 m)
    vals = [r.normal(size=m) * 50 + 2000, r.normal(size=m) * 50 + 2100]
    new = spatial._idw_surfaces(px, py, vals, qx, qy)
    monkeypatch.setenv("LOGATLAS_NUMBA", "0")
    old = spatial._idw_surfaces(px, py, vals, qx, qy)
    for a, b in zip(new, old):
        assert a.tobytes() == b.tobytes()
    # the row sums against numpy's reduction for many lengths
    for k in list(range(0, 300)) + [511, 1024, 1025, 4097, 9000]:
        a = r.random(k) * 10 ** r.uniform(-3, 3, k)
        assert rs(a) == a.sum(), k
