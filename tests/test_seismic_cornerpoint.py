"""Corner-point grids -> traces (design.md 3.1, methods.md 3.1a): vertical lines through inclined pillars and
faults, lattice resampling, the vertical-pillar approximation, outside nodes, the cell map in Earth, xtgeo."""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pytest

import logatlas.seismic as seis
from logatlas.seismic import gridmap

DROGON = Path(__file__).resolve().parents[1] / "data" / "drogon" / "grid" / "geogrid.roff"
WAV = seis.Wavelet.ricker(30.0)


def inclined_grid(ni=6, nj=4, nk=5, dx=50.0, dy=40.0, sx=0.4, sy=-0.2, throw=12.0, i_f=3, h=6.0, bx=0.05,
                  cy=-0.03, origin=(500.0, 800.0), z1=900.0, z2=1200.0):
    """Parallel inclined pillars (x moves sx, y moves sy per metre of depth), planar interfaces
    ``z = 1000 + h k + bx (x - ox) + cy (y - oy)``, the columns ``i >= i_f`` thrown down by ``throw`` (a fault
    along pillar line ``i_f``; negative = reverse). Returns coords, zcorn, the planes and ``truth(x, y, z)``:
    the cell ``(i, j, k)`` containing a point (column boundaries at depth z = the pillar lattice at z, exact
    for parallel pillars), or None."""
    X0 = origin[0] + np.arange(ni + 1) * dx
    Y0 = origin[1] + np.arange(nj + 1) * dy
    PX, PY = np.meshgrid(X0, Y0, indexing="ij")
    coords = np.stack([PX, PY, np.full_like(PX, z1), PX + (z2 - z1) * sx, PY + (z2 - z1) * sy, np.full_like(PX, z2)], -1)

    def plane(k, x, y, east):
        return 1000.0 + h * k + bx * (x - origin[0]) + cy * (y - origin[1]) + (throw if east else 0.0)

    zc = np.empty((ni + 1, nj + 1, nk + 1, 4))
    for v in range(4):
        east = (np.arange(ni + 1)[:, None] - 1 + (v % 2)) >= i_f  # values 1, 3: the cells east of the pillar
        for k in range(nk + 1):
            a = (1000.0 + h * k + np.where(east, throw, 0.0) + bx * (PX - z1 * sx - origin[0])
                 + cy * (PY - z1 * sy - origin[1]))
            zc[:, :, k, v] = a / (1.0 - bx * sx - cy * sy)  # where the pillar meets the plane

    def truth(x, y, z):
        i = int(np.searchsorted(X0 + (z - z1) * sx, x)) - 1
        j = int(np.searchsorted(Y0 + (z - z1) * sy, y)) - 1
        if not (0 <= i < ni and 0 <= j < nj):
            return None
        d = [plane(k, x, y, i >= i_f) for k in range(nk + 1)]
        if z < d[0] or z > d[-1]:
            return None
        return i, j, max(int(np.searchsorted(d, z)) - 1, 0)

    def truth_flat(x, y, z):
        """``truth`` for one line (x, y) at many depths z, as the flat cell index ``(i nj + j) nk + k`` (-1: none)."""
        i = np.searchsorted(X0, x - (z - z1) * sx, side="left") - 1
        j = np.searchsorted(Y0, y - (z - z1) * sy, side="left") - 1
        east = i >= i_f
        d = np.stack([plane(k, x, y, False) + np.where(east, throw, 0.0) for k in range(nk + 1)])  # (nk + 1, nz)
        k = np.maximum((d < z).sum(axis=0) - 1, 0)
        ok = (i >= 0) & (i < ni) & (j >= 0) & (j < nj) & (z >= d[0]) & (z <= d[-1])
        return np.where(ok, (i * nj + j) * nk + k, -1)

    truth.flat = truth_flat
    return coords, zc, plane, truth


def decode(c, nj, nk):
    return None if c < 0 else (int(c // nk // nj), int((c // nk) % nj), int(c % nk))


def engine_cell(zi, cell, z):
    """The engine's cell index at depths z along one line (-1 outside the grid: above, below, a gap)."""
    if np.isnan(zi[0]):
        return np.full(z.shape, -1)
    last = int(np.flatnonzero(np.isfinite(zi))[-1])
    s = np.clip(np.searchsorted(zi[:last + 1], z, side="right") - 1, 0, cell.size - 1)
    return np.where((z >= zi[0]) & (z <= zi[last]), cell[s], -1)


GRIDS = {  # inclined_grid keyword sets: faults normal / reverse, steep pillars, the lead's check, a fault gap
    "normal": dict(throw=12.0, sx=0.4, sy=-0.2), "reverse": dict(throw=-12.0, sx=0.4, sy=-0.2),
    "reverse_steep": dict(throw=-25.0, sx=-0.6, sy=0.3), "no_fault": dict(throw=0.0, sx=0.8, sy=0.5),
    "thick_layers": dict(ni=8, nj=6, nk=5, dx=100.0, dy=100.0, sx=0.3, sy=0.15, throw=0.0, h=40.0, bx=0.08,
                         cy=-0.05, origin=(0.0, 0.0), z1=900.0, z2=1900.0),
    "gap": dict(throw=40.0, sx=0.4, sy=-0.2)}


@pytest.mark.parametrize("name", list(GRIDS))
def test_vertical_lines_exact_through_inclined_pillars_and_faults(name):
    """Every vertical line is cut exactly where it meets an interface (on the plane of the block it is in, to
    1e-9 m: a normal fault's missing section, a reverse fault's repeated one) and where it leaves a column
    through a side surface (the pillar lattice at that depth) - inside a layer, entering or leaving through
    a fault plane or the grid's side, passing through a column without crossing any of its interfaces; each
    piece has the true cell. Measured as the fraction of the lines' length (dense sampling, 0.05 m) in a wrong
    cell: 0 on every grid. Before step 6 the column switch inside a layer was placed at the next interface:
    4.0 % of the length inside the 'thick_layers' grid (the lead's check), 0.5-1.0 % here. A line through
    a fault gap (throw 40 m > the 30 m grid) passes from 'above' to 'below' at the exact depth where it crosses
    the fault plane: one zero-thickness missing segment there, on exactly the lines where that is true."""
    kw = GRIDS[name]
    nk, nj = kw.get("nk", 5), kw.get("nj", 4)
    coords, zc, plane, truth = inclined_grid(**kw)
    rng = np.random.default_rng(1)
    o = kw.get("origin", (500.0, 800.0))
    if name == "thick_layers":
        x, y = rng.uniform(-50, 850, 3000), rng.uniform(-50, 650, 3000)
        zs = np.linspace(850.0, 1900.0, 21001)
    else:  # the grid and 40-60 m around it
        x, y = rng.uniform(o[0] - 60, o[0] + 360, 3000), rng.uniform(o[1] - 40, o[1] + 200, 3000)
        zs = np.linspace(940.0, 1130.0, 3801)
    zi, cell, rep = gridmap.vertical_lines(coords, zc, x, y)
    wrong = 0.0
    lines = 0
    for n in range(x.size):
        t = truth.flat(x[n], y[n], zs)
        if (t < 0).all() and np.isnan(zi[n, 0]):
            continue
        lines += 1
        wrong += (engine_cell(zi[n], cell[n], zs) != t).mean()
        for z in zi[n][np.isfinite(zi[n])]:  # each boundary: on a horizon plane, or where the true column changes
            d = min(abs(z - plane(k, x[n], y[n], e)) for k in range(nk + 1) for e in (False, True))
            if d > 1e-9:
                a, b = truth(x[n], y[n], z - 1e-6), truth(x[n], y[n], z + 1e-6)
                assert a is None or b is None or a[:2] != b[:2], (n, z)
    assert lines > 1000 and wrong == 0.0, wrong / lines
    assert rep["column_switches"] > 0 and rep["exits_through_a_side"] > 0
    assert rep["cells_without_an_interface_crossing"] > 0
    g = np.nonzero(np.isfinite(zi[:, 0]) & (zi[:, 0] == zi[:, -1]))[0]
    assert rep["fault_gap_lines"] == g.size
    if name != "gap":
        assert g.size == 0
        return
    # the depth where the line crosses the fault plane (pillar line i = 3 at depth z: x = X0[3] + (z - z1) sx);
    # a gap line: there, above the east wall's top and below the west wall's base, inside the grid in y
    zf = 900.0 + (x - (o[0] + 3 * 50.0)) / 0.4
    yf = y + 0.2 * (zf - 900.0)
    expect = ((zf < plane(0, x, y, True)) & (zf > plane(nk, x, y, False)) & (yf > o[1]) & (yf < o[1] + nj * 40.0)
              & (zf > 900.0))
    assert g.size > 10 and np.array_equal(g, np.nonzero(expect)[0])
    assert np.abs(zi[g, 0] - zf[g]).max() < 1e-6
    assert (cell[g] == -1).all()


def test_vertical_lines_give_freed_work_memory_back(monkeypatch):
    """Review (step 6): the threaded vertical-line pass frees many medium-sized work arrays that glibc keeps
    for the rest of the process (Drogon: 2 GB, the demo's later peaks 1.7 GB higher); the pass ends by giving
    them back (``malloc_trim`` where the C library has it, nothing elsewhere) and its output is unchanged."""
    import sys

    coords, zc, plane, truth = inclined_grid(**GRIDS["normal"])
    rng = np.random.default_rng(2)
    x, y = rng.uniform(440, 860, 200), rng.uniform(760, 1000, 200)
    calls = []
    real = gridmap._release_freed_memory
    monkeypatch.setattr(gridmap, "_release_freed_memory", lambda: calls.append(1) or real())
    zi, cell, rep = gridmap.vertical_lines(coords, zc, x, y)
    assert calls == [1]
    monkeypatch.setattr(gridmap, "_release_freed_memory", lambda: False)
    zi2, cell2, _ = gridmap.vertical_lines(coords, zc, x, y)
    assert np.array_equal(zi, zi2, equal_nan=True) and np.array_equal(cell, cell2)
    if not sys.platform.startswith("linux"):
        assert real() is False


def test_vertical_pillars_exact_equals_vertical_mode_and_lattice_equals_refine():
    """With vertical pillars the map-view column is exact: pillars='exact' (vertical lines) gives the same
    segments and depths as 'vertical' (bilinear corner depths of the column, the original from_zcorn), and a
    lattice through the refine positions gives what refine gives. 'auto' picks 'vertical' (no warning)."""
    coords, zc, plane, truth = inclined_grid(sx=0.0, sy=0.0)
    with warnings.catch_warnings():
        warnings.simplefilter("error", seis.SeismicWarning)
        gv = seis.TraceGeometry.from_zcorn(coords, zc, refine=(2, 3))
    assert gv.report["pillars"] == "vertical" and gv.cell is None and gv.report["pillar_deviation_max_m"] == 0.0
    ge = seis.TraceGeometry.from_zcorn(coords, zc, refine=(2, 3), pillars="exact")
    nj, nk = 4, 5
    assert ge.nk == gv.nk == nk and np.abs(ge.zi - gv.zi).max() < 1e-9
    k = np.arange(nk)
    assert np.array_equal(ge.cell, ((gv.ci * nj + gv.cj)[..., None]) * nk + k)
    lat = seis.Lattice(gv.x[0, 0], gv.y[0, 0], 90.0, 25.0, 40.0 / 3, 12, 12)
    assert np.abs(lat.xy()[0] - gv.x).max() < 1e-9 and np.abs(lat.xy()[1] - gv.y).max() < 1e-9
    gl = seis.TraceGeometry.from_zcorn(coords, zc, lattice=lat)
    assert gl.report["pillars"] == "vertical" and np.abs(gl.zi - gv.zi).max() < 1e-9
    assert np.array_equal(gl.ci, gv.ci) and np.array_equal(gl.cj, gv.cj) and not gl.outside.any()
    assert gl.dx == 25.0 and gl.lattice is lat
    # the same model in 1d: identical traces
    vp = np.random.default_rng(2).uniform(2500, 3500, (6, 4, 5))
    kw = dict(above=(2400, 1100, 2.3), below=(3600, 1900, 2.5), v_overburden=2000.0)
    a = seis.synthesize(seis.Earth(gv, vp, vp / 1.8, vp / 1300, **kw), WAV, dt=0.004, stacks=[(5, 25)])
    b = seis.synthesize(seis.Earth(ge, vp, vp / 1.8, vp / 1300, **kw), WAV, dt=0.004, stacks=[(5, 25)])
    assert a.t.size == b.t.size and np.abs(a.data - b.data).max() < 1e-6 * np.abs(a.data).max()


def test_inclined_pillars_lattice_vs_refine_and_vertical_mode_error():
    """Inclined parallel pillars, faulted: refine nodes and a lattice through the same positions give the same
    exact geometry; pillars='vertical' takes each trace's column at the mean depth - its interface depths are
    then off by up to |slope| x depth range x interface dip, and it warns (deviation 0.45 x 50 m > dx / 4)."""
    coords, zc, plane, truth = inclined_grid(sx=0.4, sy=-0.2)
    g = seis.TraceGeometry.from_zcorn(coords, zc, refine=(2, 2))
    assert g.report["pillars"] == "exact" and g.cell is not None and g.nlay == 5
    span = zc.reshape(zc.shape[0], zc.shape[1], -1)
    dev = np.hypot(0.4, 0.2) * (span.max(-1) - span.min(-1)).max()  # largest depth range on one pillar
    assert abs(g.report["pillar_deviation_max_m"] - dev) < 1e-9 * dev
    # parallel pillars on a regular lattice: the refine positions at the mean depth form a lattice
    lat = seis.Lattice(g.x[0, 0], g.y[0, 0], 90.0, 25.0, 20.0, 12, 8)
    gl = seis.TraceGeometry.from_zcorn(coords, zc, lattice=lat)
    assert np.abs(lat.xy()[0] - g.x).max() < 1e-9
    assert gl.nk == g.nk and np.nanmax(np.abs(gl.zi - g.zi)) < 1e-9 and np.array_equal(gl.cell, g.cell)
    with pytest.warns(seis.SeismicWarning, match="pillars='exact'"):
        gv = seis.TraceGeometry.from_zcorn(coords, zc, lattice=lat, pillars="vertical")
    # the vertical-mode error on an unfaulted grid: the interface depth under (x, y) vs the column's
    coords0, zc0, plane0, _ = inclined_grid(sx=0.4, sy=-0.2, throw=0.0)
    gv0 = quiet(seis.TraceGeometry.from_zcorn, coords0, zc0, lattice=lat, pillars="vertical")
    ge0 = seis.TraceGeometry.from_zcorn(coords0, zc0, lattice=lat)
    ok = ~gv0.outside & ~ge0.outside
    exact = np.stack([plane0(k, gl.x, gl.y, False) for k in range(6)], -1)
    assert np.abs(ge0.zi[ok] - exact[ok]).max() < 1e-9
    err = np.abs(gv0.zi[ok] - exact[ok]).max()
    assert 0.1 < err < 2.0  # planes dip 0.05 / 0.03: the column's corners sit up to ~15 m away laterally
    assert gv.cell is None


def quiet(fn, *a, **k):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", seis.SeismicWarning)
        return fn(*a, **k)


def test_lattice_round_trips_and_covering():
    lat = seis.Lattice(1000.0, 2000.0, 30.0, 12.5, 25.0, 7, 5, right_handed=False)
    x, y = lat.xy()
    i, j = lat.ij(x, y)
    assert np.abs(i - np.arange(7)[:, None]).max() < 1e-9 and np.abs(j - np.arange(5)[None, :]).max() < 1e-9
    ei, ej = lat.axes
    assert abs(ei @ ej) < 1e-15 and ei[0] * ej[1] - ei[1] * ej[0] < 0  # left-handed: j clockwise from i
    assert abs(np.hypot(x[1, 0] - x[0, 0], y[1, 0] - y[0, 0]) - 12.5) < 1e-9
    assert abs(np.degrees(np.arctan2(x[1, 0] - x[0, 0], y[1, 0] - y[0, 0])) - 30.0) < 1e-9
    r = lat.refined(2)
    assert (r.nx, r.ny, r.dx, r.dy) == (13, 9, 6.25, 12.5) and np.allclose(r.xy()[0][::2, ::2], x)
    rh = seis.Lattice(0.0, 0.0, 90.0, 1.0, 1.0, 2, 2)
    assert np.array_equal(rh.xy()[0], [[0, 0], [1, 1]]) and np.array_equal(rh.xy()[1], [[0, 1], [0, 1]])
    # covering: every corner point of every interface lies inside the lattice's extent
    coords, zc, *_ = inclined_grid()
    cov = seis.Lattice.covering(coords, zc, 10.0)
    assert cov.right_handed and abs(cov.azimuth - 90.0) < 1e-9
    X, Y = gridmap.pillar_xy(coords[:, :, None, None, :], zc)
    a, b = cov.ij(X, Y)
    assert a.min() > -1e-9 and b.min() > -1e-9 and a.max() < cov.nx - 1 + 1e-9 and b.max() < cov.ny - 1 + 1e-9
    assert a.max() > cov.nx - 2 and b.max() > cov.ny - 2  # and not much more


def test_outside_nodes_are_empty_and_reported():
    """Nodes beyond the grid's footprint have NaN depths: empty traces, zero output, ``geometry.outside``,
    counted in the report as assumed (no warning)."""
    coords, zc, *_ = inclined_grid(sx=0.0, sy=0.0, throw=0.0)
    lat = seis.Lattice(400.0, 700.0, 90.0, 20.0, 20.0, 25, 18)  # 100 m beyond the grid on every side
    g = seis.TraceGeometry.from_zcorn(coords, zc, lattice=lat)
    assert g.outside.sum() > 0 and np.all(np.isnan(g.zi[g.outside]))
    vp = np.full((6, 4, 5), 3000.0)
    vp[:, :, 2] = 3400.0
    e = seis.Earth(g, vp, vp / 1.8, np.full(vp.shape, 2.3), v_overburden=2000.0)
    with warnings.catch_warnings():
        warnings.simplefilter("error", seis.SeismicWarning)
        out = seis.synthesize(e, WAV, dt=0.004)
    assert np.all(out.data[0, g.outside] == 0) and np.abs(out.data[0, ~g.outside]).max() > 0.02
    assert out.report["counts"]["outside_traces"] == int(g.outside.sum())
    assert any("outside the grid" in a for a in out.report["assumed"])


def test_earth_cell_map_gathers_each_segment_and_thin_missing_cells_need_no_fill():
    """With a cell map, segment s takes the properties of cell ``cell[s]``; an inactive (or NaN) cell of zero
    thickness needs no fill (it is merged), a thick one does; the unchanged-trace skip compares the cells
    each trace samples."""
    coords, zc, *_ = inclined_grid(sx=1.5, sy=0.0, throw=0.0)
    g = seis.TraceGeometry.from_zcorn(coords, zc, refine=(2, 1))
    ni, nj, nk = 6, 4, 5
    vp = 2500.0 + 10.0 * np.arange(ni * nj * nk, dtype=float).reshape(ni, nj, nk)
    e = seis.Earth(g, vp, vp / 2, np.full(vp.shape, 2.3), v_overburden=2000.0)
    lay = e.layers(())
    cm = g.cell.reshape(-1, g.nk)
    ok = cm >= 0
    assert np.array_equal(lay.vp[:, 1:-1][ok], vp.reshape(-1)[cm[ok]])
    assert (g.cell // nk != (g.ci * nj + g.cj)[..., None]).any()  # some segments sample a neighbouring column
    # a pinched-out (zero-thickness) inactive layer needs no fill
    zc2 = zc.copy()
    zc2[:, :, 3, :] = zc2[:, :, 2, :]
    g2 = seis.TraceGeometry.from_zcorn(coords, zc2, refine=(2, 1))
    act = np.ones((ni, nj, nk), bool)
    act[:, :, 2] = False
    vp2 = vp.copy()
    vp2[:, :, 2] = np.nan
    e2 = seis.Earth(g2, vp2, vp / 2, np.full(vp.shape, 2.3), v_overburden=2000.0, active=act)
    e2.layers(())
    act[2, 1, 3] = False  # a thick inactive cell: the fill rule is asked for
    with pytest.raises(ValueError, match="fill="):
        seis.Earth(g2, vp2, vp / 2, np.full(vp.shape, 2.3), v_overburden=2000.0, active=act).layers(())
    # change detection through the cell map: one cell changes -> exactly the traces that sample it
    vb = np.stack([vp, vp])
    vb[1, 2, 1, 3] += 50.0
    eb = seis.Earth(g, vb, vp / 2, np.full(vp.shape, 2.3), v_overburden=2000.0, step_axis=0)
    ch = eb.changed_traces((1,), (0,))
    target = (2 * nj + 1) * nk + 3
    assert np.array_equal(ch, (cm == target).any(axis=1)) and 0 < ch.sum() < ch.size


@pytest.mark.skipif(not DROGON.exists(), reason="Drogon sample grid not present")
def test_from_xtgeo_drogon_reads_pillars_actnum_and_chooses_exact():
    """The Drogon sample grid: 92 x 146 x 67, ACTNUM (every inactive cell has zero thickness), pillars that
    move up to 322 m horizontally over the grid's depth range (median 32 m): 'auto' follows the vertical
    lines. A small lattice crop is resampled; no thick segment is inactive, so fill=None works."""
    pytest.importorskip("xtgeo")
    coords, zc = seis.geometry.xtgeo_arrays(str(DROGON))
    full = seis.Lattice.covering(coords, zc, 50.0)
    fx, fy = full.xy()
    lat = seis.Lattice(float(fx[60, 100]), float(fy[60, 100]), full.azimuth, 50.0, 50.0, 12, 10, full.right_handed)
    g = seis.TraceGeometry.from_xtgeo(str(DROGON), lattice=lat)
    assert g.active.shape == (92, 146, 67) and g.active.sum() == 653764
    assert g.report["pillars"] == "exact" and 320 < g.report["pillar_deviation_max_m"] < 324
    assert 31 < g.report["pillar_deviation_median_m"] < 33
    ok = ~g.outside
    assert ok.sum() > 100
    vp = np.full((92, 146, 67), 3000.0)
    vp[..., ::2] = 3300.0
    e = seis.Earth(g, vp, vp / 1.9, np.full(vp.shape, 2.3), active=g.active, v_overburden=2000.0)
    lay = e.layers(())
    assert lay.valid[ok.ravel()].all() and lay.filled == 0
