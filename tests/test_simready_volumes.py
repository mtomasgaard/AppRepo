"""Cell volumes, the fraction of a cell above a contact, and in-place volumetrics against
closed-form answers on box grids; bulk volumes against xtgeo on the sample grids."""

from __future__ import annotations

import numpy as np
import pytest

xtgeo = pytest.importorskip("xtgeo")

from helpers_saturation import CONTACTS, call, fail, make_api  # noqa: E402
from logatlas.grid.model import GridModel, GridZone, load_grid  # noqa: E402
from logatlas.model import Project  # noqa: E402
from logatlas.samples import get_sample  # noqa: E402
from logatlas.saturation.contacts import ContactModel  # noqa: E402
from logatlas.saturation.gridapply import apply_to_grid  # noqa: E402
from logatlas.saturation.model import SaturationModel  # noqa: E402
from logatlas.saturation.physics import SCF_PER_SM3, STB_PER_SM3  # noqa: E402
from logatlas.simready import volumetrics as vol  # noqa: E402
from logatlas.simready.geometry import bulk_volumes, fraction_above, hexahedron_volumes, points_in_polygon  # noqa: E402

NX, NY, NZ = 5, 4, 6
DX, DY, DZ = 100.0, 50.0, 10.0
Z0 = 2000.0
PHI, NTG, SW = 0.25, 0.8, 0.3
ZONES = [GridZone("Upper", 0, 2, 0), GridZone("Lower", 2, 6, 1)]


def box(zones=ZONES) -> GridModel:
    xg = xtgeo.create_box_grid((NX, NY, NZ), origin=(0.0, 0.0, Z0), increment=(DX, DY, DZ))
    grid = GridModel(xg, zones=list(zones), zone_source="manifest", name="box")
    grid.add_property("PORO", np.full(grid.dims, PHI))
    grid.add_property("NTG", np.full(grid.dims, NTG))
    grid.add_property("SW", np.full(grid.dims, SW))
    return grid


def contacts(**fluids) -> ContactModel:
    return ContactModel.from_dict({"default": {**CONTACTS["default"], "bo": 1.25, "bg": 0.005, **fluids}})


# ------------------------------------------------------------------- geometry
def unit_cube():
    x = np.array([0, 1, 0, 1, 0, 1, 0, 1], dtype=float)
    y = np.array([0, 0, 1, 1, 0, 0, 1, 1], dtype=float)
    z = np.array([0, 0, 0, 0, 1, 1, 1, 1], dtype=float)
    return x, y, z


def test_hexahedron_volume_closed_forms():
    x, y, z = unit_cube()
    assert hexahedron_volumes(x * 3, y * 4, z * 5) == pytest.approx(60.0)
    # sheared (parallelepiped): volume unchanged; large map coordinates cost no precision
    assert hexahedron_volumes(x * 3 + 0.7 * z + 4.5e5, y * 4 - 0.3 * z + 6.5e6, z * 5 + 2000) == pytest.approx(60.0, rel=1e-12)
    # wedge: flat top, bottom dipping in x so thickness goes from 1 to 3: area * mean thickness
    assert hexahedron_volumes(x * 2, y * 2, np.where(z > 0, 1 + 2 * x, 0.0)) == pytest.approx(2 * 2 * 2.0)
    # frustum of a pyramid (planar faces): h/3 (A1 + A2 + sqrt(A1 A2)) with squares of side 2 and 4, height 3
    side = 1 + z  # half-width 1 at the top, 2 at the bottom
    assert hexahedron_volumes((2 * x - 1) * side, (2 * y - 1) * side, 3 * z) == pytest.approx(28.0)
    # pinched-out cell and mirrored (left-handed) cell
    assert hexahedron_volumes(x, y, z * 0.0) == pytest.approx(0.0)
    assert hexahedron_volumes(x, -y, z) == pytest.approx(1.0)
    # twisted top face (bilinear, not planar): equals the mean thickness times the area for vertical pillars
    zt = np.array([0.0, 0.4, 0.4, 0.0])
    assert hexahedron_volumes(x, y, np.concatenate([zt, np.full(4, 2.0)])) == pytest.approx(2.0 - zt.mean())


def test_box_grid_bulk_volumes():
    grid = box()
    np.testing.assert_allclose(bulk_volumes(grid), DX * DY * DZ)
    assert bulk_volumes(grid) is bulk_volumes(grid)  # computed once per grid


@pytest.mark.parametrize("sample", ["drogon", "volve"])
def test_bulk_volumes_agree_with_xtgeo_on_the_sample_grids(sample):
    s = get_sample(sample)
    if s is None or not s["hasGrid"]:
        pytest.skip("sample grid not present")
    import json
    import os

    manifest = json.load(open(os.path.join(s["path"], "project.json"), encoding="utf-8"))
    grid = load_grid({"geometry": os.path.join(s["path"], manifest["grid"]["geometry"]), "properties": []})
    mine = bulk_volumes(grid)
    theirs = np.ma.filled(grid.xgrid.get_bulk_volume(asmasked=False, precision=4).values, np.nan)
    a = grid.active
    assert mine[a].sum() == pytest.approx(theirs[a].sum(), rel=1e-6)
    rel = np.abs(mine[a] - theirs[a]) / np.maximum(theirs[a], 1e-9)
    big = theirs[a] > 1.0
    assert np.percentile(rel[big], 99) < 5e-3  # cell by cell, except strongly distorted cells at faults
    assert (mine[a] >= 0).all()


def test_fraction_above_flat_and_tilted_cells():
    grid = box()
    f = fraction_above(grid, 2025.0)
    np.testing.assert_allclose(f[0, 0, :], [1, 1, 0.5, 0, 0, 0])
    np.testing.assert_allclose(fraction_above(grid, 2025.0, "centre")[0, 0, :], [1, 1, 0, 0, 0, 0])
    np.testing.assert_allclose(fraction_above(grid, 2024.9, "centre")[0, 0, 2], 0.0)  # centre at 2025 is not above 2024.9
    assert fraction_above(grid, np.nan).sum() == 0  # no contact: nothing is above it
    per_cell = np.full(grid.dims, 2010.0)
    per_cell[1:] = 2040.0
    f = fraction_above(grid, per_cell)
    assert f[0].sum() == NY * 1.0 and f[1].sum() == NY * 4.0
    # tilt the grid 10 m per cell in I: cell (0,0,0) top goes 2000 -> 2010, 10 m thick
    grid.Z = grid.Z + (grid.X / DX * 10.0).astype(np.float32)
    f = fraction_above(grid, 2005.0)
    assert f[0, 0, 0] == pytest.approx(0.125, abs=2e-3)  # triangle (5 m x half the cell) over the 10 m parallelogram
    assert fraction_above(grid, 2010.0)[0, 0, 0] == pytest.approx(0.5, abs=2e-3)
    assert fraction_above(grid, 2020.0)[0, 0, 0] == 1.0 and fraction_above(grid, 2000.0)[0, 0, 0] == 0.0


def test_points_in_polygon():
    square = [[0, 0], [10, 0], [10, 10], [0, 10]]
    x = np.array([5.0, -1.0, 9.99, 10.01, 5.0])
    y = np.array([5.0, 5.0, 0.01, 5.0, 11.0])
    assert list(points_in_polygon(x, y, np.array(square))) == [True, False, True, False, False]
    with pytest.raises(ValueError):
        points_in_polygon(x, y, np.array([[0, 0], [1, 1]]))


# ---------------------------------------------------------------- volumetrics
def test_volumes_without_a_contact_cut_match_the_closed_form():
    grid = box()
    v = vol.volumetrics(grid, contacts(fwl=2100.0), "PORO", "NTG", "SW", group_by=[])
    bulk = NX * NY * NZ * DX * DY * DZ
    t = v["totals"]
    assert t["bulk"] == pytest.approx(bulk) and t["grv"] == pytest.approx(bulk)
    assert t["nrv"] == pytest.approx(bulk * NTG) and t["pv"] == pytest.approx(bulk * NTG * PHI)
    assert t["hcpv"] == pytest.approx(bulk * NTG * PHI * (1 - SW), rel=1e-6)
    assert t["stoiip"] == pytest.approx(t["hcpv"] / 1.25) and t["hcpvGas"] == 0 and t["giip"] == 0
    assert v["rows"] == [{"keys": {}, "nCells": NX * NY * NZ, **{q: t[q] for q in vol.QUANTITIES}}]
    assert v["units"]["stoiip"] == "Sm3" and v["units"]["stbPerSm3"] == pytest.approx(STB_PER_SM3)
    assert t["stoiip"] * STB_PER_SM3 == pytest.approx(t["hcpv"] / 1.25 / 0.158987294928)
    assert SCF_PER_SM3 == pytest.approx(35.3147, abs=1e-4)
    # constant N/G and no N/G
    assert vol.volumetrics(grid, contacts(fwl=2100.0), "PORO", 0.5, "SW", group_by=[])["totals"]["nrv"] == pytest.approx(bulk * 0.5)
    assert vol.volumetrics(grid, contacts(fwl=2100.0), "PORO", None, None, group_by=[])["totals"]["nrv"] == pytest.approx(bulk)


def test_contact_cutting_through_cells_partial_and_centre_rules():
    grid = box()
    area = NX * NY * DX * DY
    owc = 2033.0  # 3 m into layer 3 (2030 - 2040)
    cm = contacts(fwl=owc)
    part = vol.volumetrics(grid, cm, "PORO", "NTG", "SW", contact_rule="partial")
    assert part["totals"]["grv"] == pytest.approx(area * 33.0)
    assert part["totals"]["pv"] == pytest.approx(area * 33.0 * NTG * PHI)
    by_zone = {r["keys"]["zone"]: r for r in part["rows"]}
    assert by_zone["Upper"]["grv"] == pytest.approx(area * 20.0) and by_zone["Lower"]["grv"] == pytest.approx(area * 13.0)
    # a plain Sw property is the saturation of the part above the contact: HCPV = PV above contact x (1 - Sw)
    assert part["swKind"] == "aboveContact"
    assert part["totals"]["hcpv"] == pytest.approx(area * 33.0 * NTG * PHI * (1 - SW), rel=1e-6)
    # read as a whole-cell average instead, the cut layer counts with its full pore volume (4 layers)
    avg = vol.volumetrics(grid, cm, "PORO", "NTG", "SW", sw_kind="cellAverage")
    assert avg["totals"]["hcpv"] == pytest.approx(area * 40.0 * NTG * PHI * (1 - SW), rel=1e-6)
    assert avg["totals"]["pv"] == part["totals"]["pv"]
    centre = vol.volumetrics(grid, cm, "PORO", "NTG", "SW", contact_rule="centre")
    assert centre["totals"]["grv"] == pytest.approx(area * 30.0)  # the cut layer's centre (2035) is below the contact
    assert centre["totals"]["hcpv"] == pytest.approx(area * 30.0 * NTG * PHI * (1 - SW), rel=1e-6)
    # an OWC above the FWL is the counting depth
    with_owc = vol.volumetrics(grid, contacts(fwl=2050.0, owc=owc), "PORO", "NTG", "SW")
    assert with_owc["totals"]["grv"] == pytest.approx(area * 33.0)
    # no free-water level: nothing above contact, and the result says so
    none = vol.volumetrics(grid, ContactModel.from_dict({}), "PORO", "NTG", "SW")
    assert none["totals"]["grv"] == 0 and none["totals"]["hcpv"] == 0 and "no free-water level" in none["notes"][0]


def test_cell_average_sw_gives_the_exact_hydrocarbon_volume_across_the_contact():
    """With Sw from the saturation-height model (cell averages), HCPV = sum(bulk * phi * (1 - Sw))
    equals the integral of the function over the column - no contact rule involved."""
    grid = box()
    fwl = 2033.0
    cm = contacts(fwl=fwl)
    model = SaturationModel.from_dict({"function": "sw_height", "rockType": {"by": "all"},
                                       "groups": [{"code": 0, "label": "All", "params": {"a": 0.9, "b": -0.5, "swirr": 0.1}}]})
    res = apply_to_grid(grid, cm, model, "PORO")
    grid.add_property("SW_SHF", res["sw"], meta={"method": "saturation-height function", "integration": "cell"})
    v = vol.volumetrics(grid, cm, "PORO", "NTG", "SW_SHF", group_by=[])
    assert v["swKind"] == "cellAverage"  # recognised from the property's provenance
    # treating the cell average as an above-contact value would count the water leg of the cut cell twice
    twice = vol.volumetrics(grid, cm, "PORO", "NTG", "SW_SHF", group_by=[], sw_kind="aboveContact")
    assert twice["totals"]["hcpv"] < v["totals"]["hcpv"]
    # closed form: Sw* = min(1, 0.9 h^-0.5); entry height he = 0.81 m; integral of (1 - Sw) from he to H = 33 m
    he, H = 0.81, fwl - Z0
    integral = (1 - 0.1) * ((H - he) - 0.9 * 2 * (np.sqrt(H) - np.sqrt(he)))
    area = NX * NY * DX * DY
    assert v["totals"]["hcpv"] == pytest.approx(area * NTG * PHI * integral, rel=2e-3)
    assert v["totals"]["stoiip"] == pytest.approx(v["totals"]["hcpv"] / 1.25)


def test_gas_cap_split_and_fluid_factors():
    grid = box()
    area = NX * NY * DX * DY
    cm = contacts(fwl=2050.0, goc=2015.0, rs=120.0, rv=0.0002)
    v = vol.volumetrics(grid, cm, "PORO", "NTG", "SW", group_by=[])
    pore = NTG * PHI * (1 - SW) * area
    t = v["totals"]
    assert t["hcpv"] == pytest.approx(pore * 50.0, rel=1e-6)
    assert t["hcpvGas"] == pytest.approx(pore * 15.0, rel=1e-6) and t["hcpvOil"] == pytest.approx(pore * 35.0, rel=1e-6)
    assert t["stoiip"] == pytest.approx(pore * 35.0 / 1.25, rel=1e-6)
    assert t["giipFree"] == pytest.approx(pore * 15.0 / 0.005, rel=1e-6)
    assert t["giipSolution"] == pytest.approx(t["stoiip"] * 120.0) and t["giip"] == pytest.approx(t["giipFree"] + t["giipSolution"])
    assert t["condensate"] == pytest.approx(t["giipFree"] * 0.0002)
    # centre rule: the layer holding the GOC (centre 2015... at the GOC) counts as oil
    c = vol.volumetrics(grid, cm, "PORO", "NTG", "SW", group_by=[], contact_rule="centre")["totals"]
    assert c["hcpvGas"] == pytest.approx(pore * 10.0, rel=1e-6)
    # an explicit gas-saturation property overrides the geometric split
    sg = np.zeros(grid.dims)
    sg[:, :, 0] = 1 - SW
    grid.add_property("SG", sg)
    s = vol.volumetrics(grid, cm, "PORO", "NTG", "SW", "SG", group_by=[])["totals"]
    assert s["hcpvGas"] == pytest.approx(pore * 10.0, rel=1e-6)
    # a gas-water system: all hydrocarbon is gas
    gw = vol.volumetrics(grid, contacts(fwl=2050.0, hydrocarbon="gas"), "PORO", "NTG", "SW", group_by=[])["totals"]
    assert gw["hcpvOil"] == pytest.approx(0.0, abs=1e-6) and gw["giipFree"] == pytest.approx(pore * 50.0 / 0.005, rel=1e-6)


def test_grouping_regions_polygon_and_mask():
    grid = box()
    seg = np.ones(grid.dims)
    seg[3:] = 2
    grid.add_property("SEGMENT", seg, discrete=True, codes={1: "West", 2: "East"})
    cm = ContactModel.from_dict({
        "regionBy": "property", "property": "SEGMENT", "default": {**CONTACTS["default"], "fwl": 2100.0, "bo": 1.25},
        "regions": [{"name": "East block", "codes": [2], "fwl": 2030.0, "bo": 1.5}],
    })
    v = vol.volumetrics(grid, cm, "PORO", "NTG", "SW", group_by=["region", "zone"])
    rows = {(r["keys"]["region"], r["keys"]["zone"]): r for r in v["rows"]}
    cell = DX * DY * DZ
    assert set(rows) == {("Default", "Upper"), ("Default", "Lower"), ("East block", "Upper"), ("East block", "Lower")}
    assert rows[("Default", "Lower")]["grv"] == pytest.approx(3 * NY * 4 * cell)
    assert rows[("East block", "Lower")]["grv"] == pytest.approx(2 * NY * 1 * cell)  # only layer 3 is above 2030
    east = rows[("East block", "Upper")]
    assert east["stoiip"] == pytest.approx(east["hcpv"] / 1.5) and rows[("Default", "Upper")]["stoiip"] == pytest.approx(
        rows[("Default", "Upper")]["hcpv"] / 1.25)
    assert sum(r["grv"] for r in v["rows"]) == pytest.approx(v["totals"]["grv"])
    assert [r["name"] for r in v["regions"]] == ["Default", "East block"]
    by_seg = vol.volumetrics(grid, cm, "PORO", "NTG", "SW", group_by=["SEGMENT"])
    assert [r["keys"]["SEGMENT"] for r in by_seg["rows"]] == ["West", "East"]
    # polygon: the two western columns of cells
    poly = [[-1, -1], [2 * DX - 1, -1], [2 * DX - 1, NY * DY + 1], [-1, NY * DY + 1]]
    p = vol.volumetrics(grid, cm, "PORO", "NTG", "SW", group_by=[], polygon=poly)
    assert p["totals"]["nCells"] == 2 * NY * NZ and p["totals"]["bulk"] == pytest.approx(2 * NY * NZ * cell)
    mask = np.zeros(grid.dims)
    mask[0] = 1
    grid.add_property("KEEP", mask, discrete=True)
    assert vol.volumetrics(grid, cm, "PORO", "NTG", "SW", group_by=[], mask="KEEP")["totals"]["nCells"] == NY * NZ


def test_realisations_statistics():
    grid = box()
    cm = contacts(fwl=2100.0)
    rng = np.random.default_rng(0)
    cases = []
    for i in range(20):
        grid.add_property(f"PORO_{i}", np.full(grid.dims, PHI * (1 + 0.1 * rng.standard_normal())))
        cases.append({"label": f"r{i}", "porosity": f"PORO_{i}"})
    r = vol.realisations(grid, cm, {"porosity": "PORO", "ntg": "NTG", "sw": "SW"}, cases, group_by=[])
    x = np.array([c["totals"]["stoiip"] for c in r["cases"]])
    st = r["statistics"]["stoiip"]
    assert st["n"] == 20 and st["mean"] == pytest.approx(x.mean()) and st["std"] == pytest.approx(x.std(ddof=1))
    assert st["p10"] < st["p50"] < st["p90"] and st["lowP90"] == st["p10"] and st["highP10"] == st["p90"]
    assert r["statistics"]["grv"]["std"] == pytest.approx(0.0, abs=1e-6)  # geometry does not vary
    assert r["cases"][3]["properties"] == {"porosity": "PORO_3", "ntg": "NTG", "sw": "SW", "sg": None}


def test_volumetrics_endpoint(tmp_path):
    project = Project("p")
    project.grid = box()
    api = make_api(project, tmp_path)
    call(api, "sat_set_contacts", contacts={"default": {**CONTACTS["default"], "fwl": 2033.0}})
    v = call(api, "simready_volumetrics", porosity="PORO", ntg="NTG", sw="SW", groupBy=["zone"])
    area = NX * NY * DX * DY
    assert v["totals"]["grv"] == pytest.approx(area * 33.0) and [r["keys"]["zone"] for r in v["rows"]] == ["Upper", "Lower"]
    assert v["realisations"] is None and v["contactRule"] == "partial"
    # a contact override shows its effect without saving anything
    deeper = call(api, "simready_volumetrics", porosity="PORO", ntg="NTG", sw="SW",
                  contacts={"default": {**CONTACTS["default"], "fwl": 2043.0}})
    assert deeper["totals"]["grv"] == pytest.approx(area * 43.0)
    assert call(api, "sat_setup")["contacts"]["default"]["fwl"] == 2033.0
    r = call(api, "simready_volumetrics", porosity="PORO", sw="SW", realisations=[{"ntg": 0.5}, {"ntg": 1.0}])
    assert [c["totals"]["nrv"] for c in r["realisations"]["cases"]] == pytest.approx([area * 33.0 * 0.5, area * 33.0])
    assert "no property" in fail(api, "simready_volumetrics", porosity="NOPE")
    assert "contactRule" in fail(api, "simready_volumetrics", porosity="PORO", contactRule="half")
    assert "not a discrete property" in fail(api, "simready_volumetrics", porosity="PORO", groupBy=["NTG"])
