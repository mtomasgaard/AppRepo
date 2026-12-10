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

    return coords, zc, plane, truth


def decode(c, nj, nk):
    return None if c < 0 else (int(c // nk // nj), int((c // nk) % nj), int(c % nk))


@pytest.mark.parametrize("throw, sx, sy, allowed, segments", [(12.0, 0.4, -0.2, 0, 5), (-12.0, 0.4, -0.2, 1, 7),
                                                               (-25.0, -0.6, 0.3, 1, 5), (0.0, 0.8, 0.5, 0, 5)])
def test_vertical_lines_exact_through_inclined_pillars_and_faults(throw, sx, sy, allowed, segments):
    """Every crossing of a vertical line with an interface is found at its exact depth (on the plane of the
    block the line is in at that depth: a normal fault's missing section and a reverse fault's repeated
    section, 7 segments for 5 layers), and the cell given to each segment is the cell containing the line at
    the segment's mid depth. 3000 random lines; the one miss allowed is a segment that crosses three columns
    at a reverse fault, where the layer of the third column is ambiguous (documented)."""
    ni, nj, nk = 6, 4, 5
    coords, zc, plane, truth = inclined_grid(throw=throw, sx=sx, sy=sy)
    rng = np.random.default_rng(1)
    x, y = rng.uniform(480, 840, 3000), rng.uniform(780, 980, 3000)
    zi, cell, rep = gridmap.vertical_lines(coords, zc, x, y)
    worst = 0.0
    miss = 0
    for n in range(x.size):
        z, c = zi[n], cell[n]
        if np.isnan(z[0]):
            continue
        exp = []
        for east in (False, True):
            for k in range(nk + 1):
                d = plane(k, x[n], y[n], east)
                t = truth(x[n], y[n], d + 1e-7) or truth(x[n], y[n], d - 1e-7)
                if t is not None and (t[0] >= 3) == east:
                    exp.append(d)
        got = np.unique(z)
        assert got.size == len(exp)
        worst = max(worst, float(np.abs(np.sort(exp) - got).max()))
        assert np.all(np.diff(z) >= 0)
        for s in range(c.size):
            if z[s + 1] > z[s]:
                miss += truth(x[n], y[n], 0.5 * (z[s] + z[s + 1])) != decode(c[s], nj, nk)
    assert worst < 1e-9
    assert miss <= allowed
    assert rep["segments_max"] == segments  # 7 for 5 layers: the reverse fault's repeated section
    assert rep["outside"] > 0 and rep["column_switches"] > 0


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
