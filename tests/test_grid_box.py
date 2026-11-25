"""Exact checks of the grid module on small synthetic shoebox grids (xtgeo.create_box_grid)."""

from __future__ import annotations

import json
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

xtgeo = pytest.importorskip("xtgeo")

from logatlas.api.core import Api  # noqa: E402
from logatlas.grid import GridError, GridModel, GridProp, GridZone, load_grid  # noqa: E402
from logatlas.grid import geometry as geo  # noqa: E402
from logatlas.grid import wells as gw  # noqa: E402
from logatlas.grid.model import resolve_zones  # noqa: E402
from logatlas.model import CurveMeta, Filter, Project, Well, Zone  # noqa: E402

NX, NY, NZ = 4, 3, 5
X0, Y0, Z0 = 1000.0, 2000.0, 1500.0
DX, DY, DZ = 10.0, 20.0, 2.0


def box(nx=NX, ny=NY, nz=NZ):
    return xtgeo.create_box_grid((nx, ny, nz), origin=(X0, Y0, Z0), increment=(DX, DY, DZ))


def kvalues(nx=NX, ny=NY, nz=NZ) -> np.ndarray:
    """Continuous test property: value = 10 * I + K (0-based)."""
    i, _, k = np.indices((nx, ny, nz))
    return (10.0 * i + k).astype(np.float32)


def model_with(props=(), zones=None, xgrid=None) -> GridModel:
    return GridModel(xgrid or box(), list(props), zones or [], "manifest" if zones else "none", name="box")


def project(wells=()) -> Project:
    return Project(
        "box",
        wells=wells,
        curves=[CurveMeta("PHIT", "porosity"), CurveMeta("FAC", "facies", kind="discrete", codes={1: "a", 2: "b"})],
        zones=[Zone(0, "Upper"), Zone(1, "Lower")],
    )


ZONES = [GridZone("Upper", 0, 2, 0), GridZone("Lower", 2, 5, 1)]


# ---------------------------------------------------------------- geometry
def test_corner_order_and_origin():
    m = model_with()
    assert m.origin == (X0, Y0)
    # cell (1, 2, 3): corners 0..3 top face at (i,j), (i+1,j), (i,j+1), (i+1,j+1)
    np.testing.assert_allclose(m.X[1, 2, 3], [10, 20, 10, 20, 10, 20, 10, 20])
    np.testing.assert_allclose(m.Y[1, 2, 3], [40, 40, 60, 60, 40, 40, 60, 60])
    np.testing.assert_allclose(m.Z[1, 2, 3], [1506] * 4 + [1508] * 4)
    np.testing.assert_allclose(m.dz, DZ)
    s = m.summary()
    assert s["dimensions"] == [NX, NY, NZ] and s["nActive"] == NX * NY * NZ
    assert s["bounds"] == {"xmin": 1000, "xmax": 1040, "ymin": 2000, "ymax": 2060, "zmin": 1500, "zmax": 1510}
    assert s["cellSize"] == {"dx": 10, "dy": 20, "dz": 2}
    json.dumps(s)


def test_layer_single_k_and_range():
    p = GridProp("V", kvalues())
    m = model_with([p])
    r = geo.layer_map(m, p, 3, 4)  # layer K=4 (0-based 3)
    assert r["values"].size == NX * NY
    np.testing.assert_allclose(r["values"], 10 * (r["ij"][:, 0] - 1) + 3)
    # quad of column I=2, J=3 (1-based) in ring order
    q = r["quads"][(r["ij"][:, 0] == 2) & (r["ij"][:, 1] == 3)][0]
    np.testing.assert_allclose(q, [[10, 40], [20, 40], [20, 60], [10, 60]])
    # dz-weighted mean over K=2..5 (0-based 1..4) with equal dz is the mean of 1..4 = 2.5
    r = geo.layer_map(m, p, 1, 5)
    np.testing.assert_allclose(r["values"], 10 * (r["ij"][:, 0] - 1) + 2.5)


def test_layer_weighting_mode_isochore_top_with_inactive():
    v = kvalues()
    fac = np.ones((NX, NY, NZ), np.float32)
    fac[:, :, 3:] = 2  # 2 layers of code 2, 3 of code 1
    g = box()
    act = np.ones((NX, NY, NZ), np.int32)
    act[0, 0, 0] = 0  # first cell of column (0,0) inactive
    act[1, 1, :] = 0  # whole column inactive
    g.set_actnum(xtgeo.GridProperty(g, values=act, discrete=True))
    m = model_with([GridProp("V", v), GridProp("F", fac, discrete=True)], xgrid=g)
    mode = geo.layer_map(m, m.prop("F"), 0, 5)
    assert mode["values"].size == NX * NY - 1  # inactive column omitted
    assert set(mode["values"].tolist()) == {1.0}
    sel = (mode["ij"][:, 0] == 1) & (mode["ij"][:, 1] == 1)
    assert mode["values"][sel][0] == 1  # 2 x code1 vs 2 x code2 -> tie resolves to the smaller code
    iso = geo.layer_map(m, None, 0, 5, "isochore")
    np.testing.assert_allclose(iso["values"][sel], 8.0)
    np.testing.assert_allclose(iso["values"][~sel], 10.0)
    top = geo.layer_map(m, None, 0, 5, "top")
    np.testing.assert_allclose(top["values"][sel], 1502.0)  # first active cell is K=2
    np.testing.assert_allclose(top["values"][~sel], 1500.0)
    mean = geo.layer_map(m, m.prop("V"), 0, 5)
    np.testing.assert_allclose(mean["values"][sel], 2.5)  # mean of k=1..4 (k=0 inactive)
    with pytest.raises(GridError):
        geo.layer_map(m, None, 0, 5, "mean")


@pytest.mark.parametrize("dims", [(4, 3, 5), (1, 1, 1), (7, 2, 3)])
def test_full_box_face_count(dims):
    nx, ny, nz = dims
    m = model_with(xgrid=box(*dims))
    sel = geo.selection_mask(m, (0, nz), (0, nx), (0, ny))
    mesh = geo.shell_mesh(m, sel)
    expected = 2 * (nx * ny + ny * nz + nx * nz)
    assert mesh["nFaces"] == expected
    assert mesh["nTriangles"] == 2 * expected
    assert mesh["vertices"].shape == (4 * expected, 3)
    assert mesh["indices"].max() == 4 * expected - 1
    # all vertices lie on the box surface
    v = mesh["vertices"]
    assert v[:, 0].min() == 0 and v[:, 0].max() == nx * DX and v[:, 2].min() == Z0


def test_face_count_with_holes_and_peeling():
    g = box()
    act = np.ones((NX, NY, NZ), np.int32)
    act[1, 1, 2] = 0  # interior cell -> 6 extra inner faces
    act[0, 0, 0] = 0  # corner cell -> 3 outer faces removed, 3 inner added
    g.set_actnum(xtgeo.GridProperty(g, values=act, discrete=True))
    m = model_with([GridProp("V", kvalues())], xgrid=g)
    full = 2 * (NX * NY + NY * NZ + NX * NZ)
    sel = geo.selection_mask(m, (0, NZ), (0, NX), (0, NY))
    assert geo.count_faces(sel) == full + 6
    # K slab 2..3: a 4x3x2 box minus the interior cell (which sits on its bottom layer) -> 5 extra faces
    sel = geo.selection_mask(m, (1, 3), (0, NX), (0, NY))
    assert geo.count_faces(sel) == 2 * (NX * NY + NY * 2 + NX * 2) + 5 - 1
    # threshold on V = 10*i + k: keep i == 0 -> one I-slab 1 x 3 x 5 minus its corner cell
    # (that cell had 4 outer faces; removing it exposes 2 neighbours' faces -> -2)
    sel = geo.selection_mask(m, (0, NZ), (0, NX), (0, NY), m.prop("V"), (None, 9))
    assert sel.sum() == NY * NZ - 1
    assert geo.count_faces(sel) == 2 * (NY + NY * NZ + NZ) - 2
    mesh = geo.shell_mesh(m, sel, m.prop("V"))
    assert mesh["values"].shape == (mesh["nFaces"],)
    assert mesh["valueRange"] == [0.0, 4.0]
    with pytest.raises(GridError, match="triangles"):
        geo.shell_mesh(m, sel, max_triangles=10)


def test_mesh_face_cells_and_kinds():
    m = model_with(xgrid=box(2, 1, 1))
    mesh = geo.shell_mesh(m, geo.selection_mask(m, (0, 1), (0, 2), (0, 1)))
    assert mesh["nFaces"] == 10
    kinds = mesh["faceKind"]
    cells = mesh["faceCell"]
    assert sorted(cells[kinds == 2].tolist()) == [0]  # I- face only on cell i=0
    assert sorted(cells[kinds == 3].tolist()) == [1]
    # vertices of the top face of cell 1: z = Z0
    f = np.flatnonzero((kinds == 0) & (cells == 1))[0]
    np.testing.assert_allclose(mesh["vertices"][4 * f : 4 * f + 4, 2], Z0)


def test_outline_box_and_hole():
    m = model_with()
    rings = geo.outline(m, 0, NZ)
    assert len(rings) == 1 and not rings[0]["hole"]
    xy = rings[0]["xy"]
    assert xy.shape == (2 * (NX + NY), 2)
    assert xy[:, 0].min() == X0 and xy[:, 0].max() == X0 + NX * DX
    g = box(5, 5, 2)
    act = np.ones((5, 5, 2), np.int32)
    act[2, 2, :] = 0
    g.set_actnum(xtgeo.GridProperty(g, values=act, discrete=True))
    rings = geo.outline(model_with(xgrid=g), 0, 2)
    assert [r["hole"] for r in rings] == [False, True]
    assert rings[1]["xy"].shape == (4, 2)


# -------------------------------------------------------------------- zones
def test_zone_resolution():
    g = box()
    g.subgrids = {"Upper": range(1, 3), "Lower": range(3, 6)}
    from logatlas.grid.model import _subgrids_of

    subs = _subgrids_of(g, NZ)
    assert [(s.name, s.k0, s.k1) for s in subs] == [("Upper", 0, 2), ("Lower", 2, 5)]
    zones, src = resolve_zones(subs, NZ, project(), None)
    assert src == "subgridNames" and [(z.name, z.code) for z in zones] == [("Upper", 0), ("Lower", 1)]
    g.subgrids = {"s0": range(1, 4), "s1": range(4, 6)}
    zones, src = resolve_zones(_subgrids_of(g, NZ), NZ, project(), None)
    assert src == "subgridOrder" and [(z.name, z.k0, z.k1) for z in zones] == [("Upper", 0, 3), ("Lower", 3, 5)]
    g.subgrids = {"s0": range(1, 6)}
    assert resolve_zones(_subgrids_of(g, NZ), NZ, project(), None) == ([], "none")
    zones, src = resolve_zones([], NZ, project(), [{"zone": "Lower", "k0": 4, "k1": 5}])
    assert src == "manifest" and (zones[0].k0, zones[0].k1, zones[0].code) == (3, 5, 1)
    with pytest.raises(GridError):
        resolve_zones([], NZ, project(), [{"zone": "A", "k0": 1, "k1": 3}, {"zone": "B", "k0": 3, "k1": 5}])
    m = model_with(zones=ZONES)
    assert m.layer_zone.tolist() == [0, 0, 1, 1, 1]
    assert m.k_range(zone="Lower") == (2, 5)
    assert m.k_range(k_range=[2, 3]) == (1, 3)
    assert m.k_range(k=5) == (4, 5)
    with pytest.raises(GridError):
        m.k_range(k_range=[0, 3])


# ------------------------------------------------------------ blocked wells
def vertical_well(name="W1", i=1, j=1, zone_override=None) -> Well:
    """Vertical well through the centre of column (i, j), samples every 0.5 m from
    1498.25 to 1511.75 TVDSS (4 samples per 2 m cell, none on a cell boundary)."""
    z = np.arange(1498.25, 1512.0, 0.5)
    x = X0 + DX * (i + 0.5)
    y = Y0 + DY * (j + 0.5)
    k = np.floor((z - Z0) / DZ)
    zone = np.where((k >= 0) & (k < 2), 0, np.where((k >= 2) & (k < 5), 1, -1))
    if zone_override:
        for idx, code in zone_override.items():
            zone[idx] = code
    fac = np.tile([1, 1, 2, 2], z.size // 4 + 1)[: z.size].astype(float)
    data = pd.DataFrame({
        "MD": z - 1400, "X": np.full(z.size, x), "Y": np.full(z.size, y), "TVDSS": z,
        "ZONE": zone, "PHIT": z - Z0, "FAC": fac,
    })
    return Well(name, x, y, data=data)


def test_blocked_wells_exact():
    w = vertical_well(zone_override={8: 1})  # sample 8 (z=1502.25, K=1 -> Upper) wrongly logged as Lower
    prj = project([w])
    g = box()
    act = np.ones((NX, NY, NZ), np.int32)
    act[1, 1, 4] = 0  # bottom cell of the well's column inactive
    g.set_actnum(xtgeo.GridProperty(g, values=act, discrete=True))
    m = model_with([GridProp("V", kvalues(), curve="PHIT")], zones=ZONES, xgrid=g)
    b = gw.block_wells(m, prj, ["PHIT", "FAC"])
    n = len(w.data)
    assert b.location == {"nSamples": n, "nActive": 16, "nInactive": 4, "nOutside": n - 20, "nNoCoordinates": 0}
    c = b.cells
    assert c["K"].tolist() == [0, 1, 2, 3] and set(c["I"]) == {1} and set(c["J"]) == {1}
    assert c["N"].tolist() == [4, 4, 4, 4]
    # equal DMD inside the well -> plain mean of the 4 samples: cell top + 1.0 m
    np.testing.assert_allclose(c["PHIT"], [1.0, 3.0, 5.0, 7.0], atol=1e-9)
    np.testing.assert_allclose(c["TVDSS"], [1501.0, 1503.0, 1505.0, 1507.0])
    assert c["FAC"].tolist() == [1, 1, 1, 1]  # 2 x code 1, 2 x code 2 per cell -> tie -> smaller code
    assert c["GRID_ZONE"].tolist() == [0, 0, 1, 1]
    agr = b.zone_agreement
    assert agr["n"] == 16 and agr["nAgree"] == 15 and agr["fraction"] == pytest.approx(15 / 16)
    grid_at_cells = m.prop("V").values[c["I"], c["J"], c["K"]]
    np.testing.assert_allclose(grid_at_cells, [10, 11, 12, 13])


def test_blocked_dmd_weighting():
    """Irregular sampling: the blocked value is the DMD-weighted mean, not the sample mean."""
    md = np.array([0.0, 0.2, 0.4, 0.9])  # all four in cell K=0 (z 1500.2 .. 1501.9); 0.5 m step is not a gap
    z = 1500.0 + md + 0.0
    z[0] = 1500.1
    x = X0 + 5.0
    y = Y0 + 10.0
    v = np.array([1.0, 1.0, 1.0, 5.0])
    data = pd.DataFrame({"MD": md, "X": x, "Y": y, "TVDSS": z, "ZONE": 0, "PHIT": v, "FAC": np.nan})
    prj = project([Well("W", x, y, data=data)])
    m = model_with(zones=ZONES)
    c = gw.block_wells(m, prj, ["PHIT"]).cells
    w = np.array([0.1, 0.2, 0.35, 0.25])  # half-intervals to neighbours
    assert c["PHIT"].iloc[0] == pytest.approx(np.sum(w * v) / w.sum())


def test_compare_and_profile_on_box():
    wells = [vertical_well("W1", 1, 1), vertical_well("W2", 3, 2)]
    prj = project(wells)
    v = kvalues()
    m = model_with([GridProp("V", v, curve="PHIT")], zones=ZONES)
    r = gw.compare(m, prj, "PHIT", m.prop("V"), Filter(zones=["Upper"]), bins=10)
    assert r["kind"] == "continuous"
    assert r["populations"]["grid"]["stats"]["n"] == NX * NY * 2
    assert r["populations"]["grid"]["stats"]["mean"] == pytest.approx(np.mean(v[:, :, :2]))
    assert r["populations"]["blocked"]["stats"]["n"] == 4  # 2 wells x 2 Upper cells
    assert r["populations"]["logs"]["stats"]["n"] == 16
    assert r["pairs"]["n"] == 4
    for pop in r["populations"].values():
        assert pop["cdf"][-1] == pytest.approx(1.0)
        assert len(pop["fraction"]) == 10
    assert [z["zone"] for z in r["byZone"]] == ["Upper"]
    # blocked PHIT = 1, 3 ; grid V = 10*i + k -> bias = mean(grid - log)
    expected_bias = np.mean([10 + 0 - 1, 10 + 1 - 3, 30 + 0 - 1, 30 + 1 - 3])
    assert r["pairs"]["bias"] == pytest.approx(expected_bias)
    with pytest.raises(GridError):
        gw.compare(m, prj, "FAC", m.prop("V"), Filter())

    prof = gw.vertical_profile(m, m.prop("V"), 0, NZ, prj)
    np.testing.assert_allclose(prof["mean"], np.arange(NZ) + 10 * np.mean(np.arange(NX)))
    np.testing.assert_allclose(prof["tvdss"], Z0 + DZ * (np.arange(NZ) + 0.5))
    np.testing.assert_allclose(prof["blocked"]["mean"], [1, 3, 5, 7, 9])
    assert prof["blocked"]["n"].tolist() == [2] * NZ
    assert prof["zone"] == ["Upper", "Upper", "Lower", "Lower", "Lower"]

    fac = np.where(np.indices((NX, NY, NZ))[2] < 2, 1.0, 2.0).astype(np.float32)
    m.add_prop(GridProp("F", fac, discrete=True, codes={1: "a", 2: "b"}, curve="FAC"))
    r = gw.compare(m, prj, "FAC", m.prop("F"), Filter())
    assert [c["code"] for c in r["codes"]] == [1, 2]
    assert r["populations"]["grid"]["fraction"] == pytest.approx([0.4, 0.6])
    assert r["pairs"]["n"] == 10
    prof = gw.vertical_profile(m, m.prop("F"), 0, NZ, prj)
    np.testing.assert_allclose(prof["fraction"], [[1, 0], [1, 0], [0, 1], [0, 1], [0, 1]])


def test_weighted_quantiles_match_numpy():
    """One percentile definition everywhere (review M8): Hazen, as in analysis/stats.py."""
    from logatlas.analysis import stats as st

    rng = np.random.default_rng(1)
    v = rng.normal(size=101)
    np.testing.assert_allclose(
        gw.weighted_quantiles(v, np.ones_like(v), [0.1, 0.5, 0.9]), np.percentile(v, [10, 50, 90], method="hazen")
    )
    w = rng.uniform(0.1, 1, v.size)
    d, g = st.describe(v, w), gw.wstats(v, w)
    assert (g["p10"], g["p50"], g["p90"]) == pytest.approx((d["p10"], d["p50"], d["p90"]))


def test_blocking_average_per_curve():
    """Review M3: geometric by default for log-scale curves, selectable per curve, reported."""
    md = np.array([0.0, 0.2, 0.4, 0.6])
    z = 1500.1 + md
    x, y = X0 + 5.0, Y0 + 10.0
    k = np.array([1.0, 10.0, 100.0, 1000.0])
    data = pd.DataFrame({"MD": md, "X": x, "Y": y, "TVDSS": z, "ZONE": 0, "PHIT": k / 1000, "KLOGH": k, "FAC": np.nan})
    prj = project([Well("W", x, y, data=data)])
    prj.curves["KLOGH"] = CurveMeta("KLOGH", family="perm", scale="log")
    m = model_with(zones=ZONES)
    w = np.array([0.1, 0.2, 0.2, 0.1])
    b = gw.block_wells(m, prj, ["PHIT", "KLOGH"])
    assert b.methods == {"PHIT": "arithmetic", "KLOGH": "geometric"}
    assert b.cells["KLOGH"].iloc[0] == pytest.approx(np.exp(np.dot(w, np.log(k)) / w.sum()))
    assert b.cells["PHIT"].iloc[0] == pytest.approx(np.dot(w, k / 1000) / w.sum())
    b = gw.block_wells(m, prj, ["KLOGH"], methods={"KLOGH": "harmonic"})
    assert b.cells["KLOGH"].iloc[0] == pytest.approx(w.sum() / np.dot(w, 1 / k))
    b = gw.block_wells(m, prj, ["KLOGH"], methods={"KLOGH": "arithmetic"})
    assert b.cells["KLOGH"].iloc[0] == pytest.approx(np.dot(w, k) / w.sum())
    with pytest.raises(gw.GridError):
        gw.block_wells(m, prj, ["KLOGH"], methods={"KLOGH": "rms"})


def test_vertical_profile_blocked_side_honours_filter():
    """Review M4: the blocked side of the vertical profile uses the request's filter."""
    wells = [vertical_well("W1", 1, 1), vertical_well("W2", 3, 2)]
    prj = project(wells)
    m = model_with([GridProp("V", kvalues(), curve="PHIT")], zones=ZONES)
    allw = gw.vertical_profile(m, m.prop("V"), 0, NZ, prj)
    one = gw.vertical_profile(m, m.prop("V"), 0, NZ, prj, flt=Filter(wells=["W1"]))
    assert allw["blocked"]["n"].tolist() == [2] * NZ and one["blocked"]["n"].tolist() == [1] * NZ
    shallow = gw.vertical_profile(m, m.prop("V"), 0, NZ, prj, flt=Filter(tvdss_range=(1500.0, 1504.0)))
    assert shallow["blocked"]["n"].tolist() == [2, 2, 0, 0, 0]
    assert one["blocked"]["method"] == "arithmetic"


# ------------------------------------------------------------- files + API
@pytest.fixture
def box_files(tmp_path):
    g = box()
    g.subgrids = {"Upper": range(1, 3), "Lower": range(3, 6)}
    g.to_file(tmp_path / "box.roff", fformat="roff")
    g.to_file(tmp_path / "box.grdecl", fformat="grdecl")
    g.to_file(tmp_path / "box.egrid", fformat="egrid")
    xtgeo.GridProperty(g, values=kvalues().astype(np.float64), name="PHIT").to_file(
        tmp_path / "phit.roff", fformat="roff", name="PHIT"
    )
    xtgeo.GridProperty(g, values=kvalues().astype(np.float64), name="PORO").to_file(
        tmp_path / "poro.grdecl", fformat="grdecl", name="PORO"
    )
    fac = np.where(np.indices((NX, NY, NZ))[2] < 2, 1, 2).astype(np.int32)
    xtgeo.GridProperty(g, values=fac, name="FAC", discrete=True, codes={1: "a", 2: "b"}).to_file(
        tmp_path / "fac.roff", fformat="roff", name="FAC"
    )
    return tmp_path


@pytest.mark.parametrize("geometry", ["box.roff", "box.grdecl", "box.egrid"])
def test_load_formats(box_files, geometry):
    spec = {
        "geometry": str(box_files / geometry),
        "properties": [
            {"name": "PHIT", "file": str(box_files / "phit.roff")},
            {"name": "PORO", "file": str(box_files / "poro.grdecl"), "curve": "PHIT"},
            {"name": "FACIES", "file": str(box_files / "fac.roff"), "curve": "FAC"},  # name differs from file
        ],
    }
    m = load_grid(spec, project())
    assert m.dims == (NX, NY, NZ)
    np.testing.assert_allclose(m.prop("PHIT").values, kvalues())
    np.testing.assert_allclose(m.prop("PORO").values, kvalues())
    assert m.prop("PHIT").curve == "PHIT"  # linked by name
    f = m.prop("FACIES")
    assert f.discrete and f.codes == {1: "a", 2: "b"}
    if geometry == "box.roff":
        assert m.zone_source == "subgridOrder"  # ROFF stores subgrid sizes, not names


def test_load_errors(box_files):
    with pytest.raises(GridError, match="not found"):
        load_grid({"geometry": str(box_files / "nope.roff")})
    bad = box_files / "grid.txt"
    bad.write_text("not a grid")
    with pytest.raises(GridError, match="extension"):
        load_grid({"geometry": str(bad)})
    with pytest.raises(GridError, match="PERMX"):
        load_grid({"geometry": str(box_files / "box.roff"),
                   "properties": [{"name": "PERMX", "file": str(box_files / "poro.grdecl")}]})


def test_endpoints_roundtrip(box_files):
    api = Api()
    prj = project([vertical_well("W1", 1, 1), vertical_well("W2", 3, 2)])
    prj.path = str(box_files)
    prj.meta["grid"] = {"geometry": "box.roff", "properties": [{"name": "PHIT", "file": "phit.roff"},
                                                               {"name": "FAC", "file": "fac.roff"}]}
    api.set_project(prj)

    def call(method, **params):
        env = json.loads(api.call(method, json.dumps(params)))
        return env

    assert call("grid_summary")["result"] is None
    assert "No 3D grid" in call("grid_layer", property="PHIT")["error"]["message"]
    s = call("grid_load")["result"]
    assert s["dimensions"] == [NX, NY, NZ] and s["zoneSource"] == "subgridOrder"
    assert [z["k0"] for z in s["zones"]] == [1, 3] and [z["k1"] for z in s["zones"]] == [2, 5]
    assert {p["name"]: p["curve"] for p in s["properties"]} == {"PHIT": "PHIT", "FAC": "FAC"}
    assert prj.grid is not None
    for method, params in [
        ("grid_layer", {"property": "PHIT", "k": 2}),
        ("grid_layer", {"property": "FAC", "zone": "Lower"}),
        ("grid_layer", {"stat": "isochore"}),
        ("grid_mesh", {"property": "PHIT", "valueRange": [None, 12]}),
        ("grid_mesh", {"iRange": [2, 3], "kRange": [1, 2]}),
        ("grid_outline", {}),
        ("grid_vertical_profile", {"property": "PHIT"}),
        ("grid_vertical_profile", {"property": "FAC", "zone": "Upper"}),
        ("grid_blocked_wells", {}),
        ("grid_compare", {"property": "PHIT", "filter": {"zones": ["Lower"]}}),
        ("grid_compare", {"property": "FAC"}),
    ]:
        env = call(method, **params)
        assert env["ok"], (method, env.get("error"))
    r = call("grid_layer", property="PHIT", k=2)["result"]
    assert r["n"] == NX * NY and r["quads"]["$nd"]["shape"] == [NX * NY, 4, 2] and r["kRange"] == [2, 2]
    r = call("grid_blocked_wells")["result"]
    assert r["nCells"] == 10 and r["zoneAgreement"]["fraction"] == 1.0
    assert r["cells"]["k"]["$nd"]["dtype"] == "i4"
    r = call("grid_mesh", kRange=[1, 1], zone="Upper")
    assert not r["ok"] and r["error"]["kind"] == "user"
    assert call("grid_unload")["ok"] and prj.grid is None


def test_no_xtgeo_import_and_clear_error():
    code = (
        "import sys, json\n"
        "import logatlas.api.endpoints_grid, logatlas.grid\n"
        "assert 'xtgeo' not in sys.modules, 'xtgeo imported eagerly'\n"
        "sys.modules['xtgeo'] = None  # simulate a missing optional dependency\n"
        "from logatlas.api.core import Api\n"
        "from logatlas.model import Project\n"
        "api = Api(); api.set_project(Project('p'))\n"
        "for m in ['grid_load', 'grid_summary', 'grid_layer', 'grid_mesh', 'grid_outline', 'grid_unload']:\n"
        "    env = json.loads(api.call(m, '{}'))\n"
        "    assert not env['ok'] and env['error']['kind'] == 'user', env\n"
        "    assert 'pip install xtgeo' in env['error']['message'], env\n"
        "print('OK')\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "OK"
