"""Trace geometry (design.md 3.1): xtgeo zcorn layout with bilinear refinement, cell tops, clamps."""

from __future__ import annotations

import numpy as np

import logatlas.seismic as seis


def planar_grid(ni=4, nj=3, nk=3, dx=50.0, dy=40.0, origin=(1000.0, 2000.0)):
    """Vertical pillars on a regular lattice; interface k is the plane z = 1500 + 10 k + 0.1 x - 0.05 y
    (with x, y relative to the origin), so bilinear interpolation of corner depths is exact."""
    X = origin[0] + np.arange(ni + 1) * dx
    Y = origin[1] + np.arange(nj + 1) * dy
    PX, PY = np.meshgrid(X, Y, indexing="ij")
    coords = np.stack([PX, PY, np.full_like(PX, 1000.0), PX, PY, np.full_like(PX, 3000.0)], axis=-1)

    def plane(k, x, y):
        return 1500.0 + 10.0 * k + 0.1 * (x - origin[0]) - 0.05 * (y - origin[1])

    zcorn = np.empty((ni + 1, nj + 1, nk + 1, 4))
    for k in range(nk + 1):
        z = plane(k, PX, PY)
        zcorn[:, :, k, :] = z[:, :, None]  # continuous surfaces: all four cells of a pillar agree
    return coords, zcorn, plane


def test_from_zcorn_refined_traces_lie_on_planar_interfaces():
    coords, zcorn, plane = planar_grid()
    g = seis.TraceGeometry.from_zcorn(coords, zcorn, refine=(3, 2))
    assert g.shape == (12, 6) and g.zi.shape == (12, 6, 4)
    for k in range(4):
        assert np.abs(g.zi[..., k] - plane(k, g.x, g.y)).max() < 1e-9
    # positions: column (i, j) holds sub-traces at u = (a + 0.5) / 3, v = (b + 0.5) / 2
    assert np.allclose(g.x[:3, 0], 1000.0 + 50.0 * (np.arange(3) + 0.5) / 3)
    assert np.allclose(g.y[0, :2], 2000.0 + 40.0 * (np.arange(2) + 0.5) / 2)
    assert np.array_equal(g.ci[:, 0], np.repeat(np.arange(4), 3)) and np.array_equal(g.cj[0], np.repeat(np.arange(3), 2))
    assert abs(g.dx - 50.0 / 3) < 1e-9 and abs(g.dy - 20.0) < 1e-9 and abs(g.azimuth - 90.0) < 1e-9


def test_zcorn_corner_convention_and_faults():
    """Value index 0..3 = the cell SW, SE, NW, NE of the pillar: cell (0, 0) uses pillar (0, 0) value 3,
    (1, 0) value 2, (0, 1) value 1, (1, 1) value 0. A fault (zcorn different on the two sides of a
    pillar) stays sharp: each column keeps its own corners."""
    coords, zcorn, _ = planar_grid(ni=2, nj=1, nk=1)
    zcorn[...] = 0.0
    zcorn[:, :, 1, :] = 100.0
    zcorn[0, 0, 0, 3], zcorn[1, 0, 0, 2], zcorn[0, 1, 0, 1], zcorn[1, 1, 0, 0] = 8.0, 16.0, 32.0, 64.0  # cell (0, 0)
    zcorn[1, 0, 0, 3] = zcorn[2, 0, 0, 2] = zcorn[1, 1, 0, 1] = zcorn[2, 1, 0, 0] = 500.0  # cell (1, 0): thrown down
    g = seis.TraceGeometry.from_zcorn(coords, zcorn)
    assert g.zi[0, 0, 0] == (8 + 16 + 32 + 64) / 4 and g.zi[1, 0, 0] == 500.0
    g2 = seis.TraceGeometry.from_zcorn(coords, zcorn, refine=(2, 2))
    sw = g2.zi[0, 0, 0]  # sub-trace nearest the SW corner: weights 9/16, 3/16, 3/16, 1/16
    assert abs(sw - (9 * 8 + 3 * 16 + 3 * 32 + 64) / 16) < 1e-12
    assert np.all(g2.zi[2:, :, 0] == 500.0)  # the other side of the fault is untouched
    # the base (interface 1) was set to 100 everywhere, so cell (1, 0) is inverted -> clamped
    assert g2.report["negative_thickness_cells"] == 4 and np.all(g2.zi[2:, :, 1] == 500.0)


def test_from_cell_tops_reports_gaps_and_keeps_tops():
    top = np.array([[[1000.0, 1010.0, 1020.5]]])
    bot = np.array([[[1010.0, 1020.0, 1030.0]]])  # 0.5 m gap between cell 1 and cell 2
    g = seis.TraceGeometry.from_cell_tops(top, bot, 25.0, 25.0)
    assert np.array_equal(g.zi[0, 0], [1000.0, 1010.0, 1020.5, 1030.0])
    assert g.report["gaps"] == 1 and g.report["overlaps"] == 0 and abs(g.report["largest_gap_or_overlap_m"] - 0.5) < 1e-12


def test_negative_thickness_clamped_by_running_maximum():
    zi = np.array([[[100.0, 110.0, 105.0, 120.0]]])
    g = seis.TraceGeometry.from_interfaces(zi)
    assert np.array_equal(g.zi[0, 0], [100.0, 110.0, 110.0, 120.0])  # the base keeps its depth
    assert g.report["negative_thickness_cells"] == 1 and g.report["most_negative_thickness_m"] == -5.0


def test_refined_lattice_gathers_column_properties():
    """Several traces per column carry that column's cell properties (Earth gathers via ci, cj)."""
    coords, zcorn, _ = planar_grid(ni=2, nj=2, nk=2)
    g = seis.TraceGeometry.from_zcorn(coords, zcorn, refine=(2, 2))
    vp = np.arange(8, dtype=float).reshape(2, 2, 2) * 100 + 2500
    e = seis.Earth(g, vp, vp / 2, np.full(vp.shape, 2.3), v_overburden=2000.0)
    lay = e.layers(())
    assert lay.vp.shape == (16, 4)
    assert np.array_equal(lay.vp[:, 1:3], vp[g.ci.ravel(), g.cj.ravel()])
