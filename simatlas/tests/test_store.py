import numpy as np
import pandas as pd
import pytest

from simatlas import store
from simatlas.grid import affine_fit, cell_corners


def box_grid(nx=3, ny=2, nz=2, dx=10.0, dy=20.0, dz=5.0, z0=1000.0):
    coord = np.zeros((ny + 1, nx + 1, 6), np.float32)
    jj, ii = np.meshgrid(np.arange(ny + 1), np.arange(nx + 1), indexing="ij")
    coord[..., 0] = coord[..., 3] = ii * dx
    coord[..., 1] = coord[..., 4] = jj * dy
    coord[..., 2], coord[..., 5] = z0, z0 + nz * dz
    zc = np.zeros((nz, ny, nx, 8), np.float32)
    for k in range(nz):
        zc[k, ..., :4] = z0 + k * dz
        zc[k, ..., 4:] = z0 + (k + 1) * dz
    act = np.ones((nz, ny, nx), np.uint8)
    return coord, zc, act


def test_roundtrip(tmp_path):
    coord, zc, act = box_grid()
    act[0, 0, 0] = 0
    p = store.create_project(tmp_path / "t.simatlas", "T")
    store.write_grid(p, coord, zc, act)
    full = np.arange(act.size, dtype=np.float32).reshape(act.shape)
    store.write_static(p, "PORO", full)  # full-grid array is reduced to active cells
    dates = pd.date_range("2020-01-01", periods=3, freq="YS")
    dyn = np.arange(3 * 11, dtype=np.float32).reshape(3, 11)
    summ = pd.DataFrame({"DATE": dates, "FOPR": [1.0, 2.0, 3.0], "WOPR:A": [0.5, 1.0, 1.5]})
    store.write_run(p, "base", dates=dates, dynamic={"PRESSURE": dyn}, summary=summ, units={"FOPR": "SM3/DAY"})
    prj = store.open_project(p)
    g = prj.grid
    assert g.nactive == 11 and (g.nx, g.ny, g.nz) == (3, 2, 2)
    assert list(g.layer_offsets) == [0, 5, 11]
    assert prj.static("PORO")[0] == 1.0  # cell 0 inactive
    r = prj.run("base")
    assert r.nsteps == 3 and r.days[-1] == 731
    np.testing.assert_array_equal(r.dynamic("PRESSURE", -1), dyn[-1])
    assert r.vector("WOPR:A")[-1] == 1.5 and r.units["FOPR"] == "SM3/DAY"
    i, j, k = g.ijk(np.array([0, 5]))
    assert (i[0], j[0], k[0]) == (1, 0, 0) and (i[1], j[1], k[1]) == (0, 0, 1)
    c = g.corners(np.array([0]))[0]
    np.testing.assert_allclose(c[0], [10, 0, 1000])
    np.testing.assert_allclose(c[7], [20, 20, 1005])
    np.testing.assert_allclose(g.centres[0], [15, 10, 1002.5])
    assert affine_fit(g.pillar_xy(0)) == pytest.approx([0, 0, 10, 0, 0, 20])
    assert r.wells.empty


def test_inclined_pillar_corner():
    coord, zc, _ = box_grid(nx=1, ny=1, nz=1)
    coord[..., 3] += 10.0  # pillars lean +x by 10 over the full depth (z 1000 -> 1005)
    c = cell_corners(coord, zc, np.array([0]), 1, 1)[0]
    np.testing.assert_allclose(c[4][0], 10.0)  # bottom corner sits at the pillar bottom
    np.testing.assert_allclose(c[0][0], 0.0)


def test_bad_shapes(tmp_path):
    coord, zc, act = box_grid()
    p = store.create_project(tmp_path / "b.simatlas")
    with pytest.raises(store.StoreError):
        store.write_grid(p, coord[:-1], zc, act)
    store.write_grid(p, coord, zc, act)
    with pytest.raises(store.StoreError):
        store.write_static(p, "X", np.zeros(5))


def test_synthetic_xs(xs_store):
    prj = store.open_project(xs_store)
    g = prj.grid
    assert g.nactive > 1000 and len(prj.runs) == 3
    for r in prj.runs.values():
        assert r.nsteps == 12
        p = r.dynamic_array("PRESSURE")
        assert p.shape == (12, g.nactive) and np.isfinite(p).all()
        s = r.dynamic("SWAT", -1) + r.dynamic("SGAS", -1) + r.dynamic("SOIL", -1)
        np.testing.assert_allclose(s, 1.0, atol=1e-5)
        c = r.connections
        assert (c["active"] >= 0).all() and c["active"].max() < g.nactive
        assert r.vector("FOPT")[-1] > 0 and r.has_vector("FOPRH")
        # field rate = sum of well rates
        w = [v for v in r.vector_names() if v.startswith("WOPR:")]
        np.testing.assert_allclose(sum(r.vector(v) for v in w), r.vector("FOPR"), rtol=1e-4)
