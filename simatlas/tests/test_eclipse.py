import numpy as np
import pytest

resfo = pytest.importorskip("resfo")

from simatlas import store  # noqa: E402
from simatlas.io import eclipse  # noqa: E402


def test_vector_names():
    assert eclipse.vector_name("FOPR", ":+:+:+:+", 0, 10, 10) == "FOPR"
    assert eclipse.vector_name("WOPR", "OP_1", 0, 10, 10) == "WOPR:OP_1"
    assert eclipse.vector_name("WOPR", ":+:+:+:+", 0, 10, 10) is None
    assert eclipse.vector_name("BPR", "", 1 + 2 + 3 * 10 + 4 * 100, 10, 10) == "BPR:3,4,5"
    assert eclipse.vector_name("ROIP", "", 2, 10, 10) == "ROIP:2"
    assert eclipse.vector_name("TIME", "", 0, 10, 10) is None


def test_egrid_zcorn_order(tmp_path):
    nx, ny, nz = 2, 3, 2
    coord = np.zeros((ny + 1, nx + 1, 6), np.float32)
    jj, ii = np.meshgrid(np.arange(ny + 1), np.arange(nx + 1), indexing="ij")
    coord[..., 0] = coord[..., 3] = ii * 10
    coord[..., 1] = coord[..., 4] = jj * 10
    coord[..., 5] = 100
    # Eclipse ZCORN layout: k, top/bottom, j, j-side, i, i-side
    z = np.zeros((nz, 2, ny, 2, nx, 2), np.float32)
    for k in range(nz):
        for tb in range(2):
            z[k, tb] = 1000 + 10 * k + 5 * tb + np.arange(nx)[None, None, :, None] * 0.1 + np.arange(ny)[:, None, None, None] * 0.01
    act = np.ones(nx * ny * nz, np.int32)
    act[3] = 0
    f = tmp_path / "C.EGRID"
    resfo.write(str(f), [(k.ljust(8), v) for k, v in [
        ("FILEHEAD", np.zeros(100, np.int32)), ("GRIDHEAD", np.array([1, nx, ny, nz] + [0] * 96, np.int32)),
        ("COORD", coord.reshape(-1)), ("ZCORN", z.reshape(-1)), ("ACTNUM", act), ("ENDGRID", np.array([], np.int32)),
    ]])
    c, zc, a = eclipse.read_egrid(f)
    assert zc.shape == (nz, ny, nx, 8) and a.sum() == nx * ny * nz - 1
    # cell (i=1, j=2, k=1): top corners 1010 + 0.1 + 0.02, bottom +5
    np.testing.assert_allclose(zc[1, 2, 1, :4], 1010.12, atol=1e-3)
    np.testing.assert_allclose(zc[1, 2, 1, 4:], 1015.12, atol=1e-3)


def test_reek(reek_store):
    prj = store.open_project(reek_store)
    g = prj.grid
    assert (g.nx, g.ny, g.nz, g.nactive) == (40, 64, 14, 35817)
    r = prj.run()
    assert r.nsteps == 4 and r.dates[0] == "2000-01-01"
    assert sorted(r.well_names()) == ["OP_1", "OP_2", "OP_3", "OP_4", "OP_5", "WI_1", "WI_2", "WI_3"]
    assert set(r.wells.query("well == 'WI_1'")["type"]) == {"winj"}
    # first OP_1 connection is (29, 28, 1) 1-based in the deck
    c = r.connections.query("well == 'OP_1' and step == 1").sort_values("order").iloc[0]
    assert (c.i, c.j, c.k) == (28, 27, 0)
    assert r.vector("FOPT")[-1] == pytest.approx(sum(r.vector(f"WOPT:OP_{n}")[-1] for n in range(1, 6)), rel=1e-4)
    so = r.dynamic("SOIL", -1)
    np.testing.assert_allclose(so + r.dynamic("SWAT", -1) + r.dynamic("SGAS", -1), 1.0, atol=1e-3)  # SWAT + SGAS from the simulator reach 1 + 1.3e-4
    bb = g.bbox
    assert 456000 < bb["xmin"] < 457000 and 5.926e6 < bb["ymin"] < 5.927e6  # MAPAXES applied


def test_reek_rft_and_connection_rates(reek_store):
    prj = store.open_project(reek_store)
    r = prj.run()
    rft = r.rft
    assert len(rft) > 50 and set(rft["well"]) >= {"OP_1", "WI_1"}
    one = rft[(rft["well"] == "OP_1")].sort_values("depth")
    assert (one.i.iloc[0], one.j.iloc[0], one.k.iloc[0]) == (28, 27, 0)  # 1-based (29, 28, 1) in the file
    assert one["pressure"].is_monotonic_increasing  # hydrostatic gradient along the well
    # XCON connection rates add up to the well rates at a report step
    c = r.connections
    assert {"orat", "wrat", "grat"} <= set(c.columns)
    from simatlas.analysis.summary import value_at, report_ms

    ms = float(report_ms(r)[1])
    s = c[(c.well == "OP_1") & (c.step == 1)]
    assert s["orat"].sum() == pytest.approx(value_at(r, "WOPR:OP_1", ms), rel=1e-3)
    assert c[(c.well == "WI_1") & (c.step == 1)]["wrat"].sum() < 0  # injection is negative


def test_convert_ensemble_fmu_layout(tmp_path):
    """Realisations found by glob in an FMU-style tree, numbered from their realization-N folder."""
    from simatlas import samples
    from simatlas.io import eclipse
    from simatlas.store import Project

    raw = samples.cache_dir() / "raw" / "reek"
    if not (raw / "2_R001_REEK-0.EGRID").exists():
        pytest.skip("raw Reek files not in cache (python scripts/fetch_reek.py)")
    for real in (0, 3):
        d = tmp_path / f"realization-{real}" / "iter-0" / "eclipse" / "model"
        d.mkdir(parents=True)
        for f in raw.glob("2_R001_REEK-0.*"):
            (d / f"REEK.{f.suffix[1:]}").symlink_to(f)
    pattern = str(tmp_path / "realization-*" / "iter-0" / "eclipse" / "model" / "REEK.DATA")
    assert [n for n, _ in eclipse.ensemble_cases(pattern)] == [0, 3]
    out = eclipse.convert_ensemble(pattern, tmp_path / "ens.simatlas", ensemble="pred", name="Reek ens")
    p = Project(out)
    assert p.ensembles() == {"pred": ["pred-r000", "pred-r003"]}
    r = p.run("pred-r003")
    assert r.ensemble == "pred" and r.realization == 3 and r.name == "pred r3"
    assert r.rft is not None and len(r.rft)
