"""Applying a saturation-height model to a grid: analytic checks on box grids (cell-centre and
cell-average Sw, cells cut by FWL / OWC / GOC, regions, rock types, coarse cells) and the endpoints."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

xtgeo = pytest.importorskip("xtgeo")

from helpers_saturation import (  # noqa: E402
    CONTACTS, G, J_BAR, RHO_G, RHO_O, RHO_W, SIGMA_GW, SIGMA_OW, call, decode, fail, make_api,
)
from logatlas.grid.model import GridModel, GridZone  # noqa: E402
from logatlas.model import CurveMeta, Project, Well, Zone  # noqa: E402
from logatlas.saturation.contacts import ContactModel  # noqa: E402
from logatlas.saturation.gridapply import apply_to_grid, saturation_core  # noqa: E402
from logatlas.saturation.model import SaturationModel  # noqa: E402
from logatlas.simready.geometry import bulk_volumes  # noqa: E402

A, B, SWIRR = 0.30, -0.45, 0.05
PHI, PERM = 0.20, 100.0
MODEL = {"function": "leverett_j", "rockType": {"by": "all"},
         "groups": [{"code": 0, "label": "All", "params": {"a": A, "b": B, "swirr": SWIRR}}]}
Z0, DZ = 2070.0, 10.0  # six 10 m layers: 2070 - 2130


def box(nz=6, dz=DZ, z0=Z0, nx=4, ny=3, zones=None) -> GridModel:
    xg = xtgeo.create_box_grid((nx, ny, nz), origin=(0.0, 0.0, z0), increment=(100.0, 100.0, dz))
    grid = GridModel(xg, zones=zones or [], zone_source="manifest" if zones else "none", name="box")
    grid.add_property("PORO", np.full(grid.dims, PHI))
    grid.add_property("PERMX", np.full(grid.dims, PERM))
    return grid


def sw_truth(z, fwl, phi=PHI, perm=PERM, goc=None, params=(A, B, SWIRR)):
    """Hand-written Sw at depth z: oil leg below the GOC, gas-water buoyancy and tension above it."""
    z = np.asarray(z, dtype=float)
    a, b, swirr = params
    h = fwl - z
    pc = (RHO_W - RHO_O) * G * h / 1e5
    sigma = np.full(z.shape, SIGMA_OW)
    if goc is not None:
        gas = z < goc
        pc = np.where(gas, ((RHO_W - RHO_O) * (fwl - goc) + (RHO_W - RHO_G) * (goc - z)) * G / 1e5, pc)
        sigma = np.where(gas, SIGMA_GW, SIGMA_OW)
    with np.errstate(invalid="ignore", divide="ignore"):
        j = J_BAR * pc * np.sqrt(perm / phi) / sigma
        sw = swirr + (1 - swirr) * np.minimum(1.0, a * np.where(j > 0, j, np.nan) ** b)
    return np.where(h > 0, sw, 1.0)


def mean_sw(z_top, z_bot, fwl, n=200001, **kw):
    """Brute-force average of the truth over a depth interval."""
    z = np.linspace(z_top, z_bot, n)
    return float(np.trapezoid(sw_truth(z, fwl, **kw), z) / (z_bot - z_top))


def contacts(fwl, gas_cap="gasWater", **extra) -> ContactModel:
    """The hand-written truth above uses the gas-water convention in the gas cap; say so explicitly."""
    return ContactModel.from_dict({"gasCapSw": gas_cap, "default": {**CONTACTS["default"], "fwl": fwl, **extra}})


def test_cell_centre_value_is_the_function_at_the_centre():
    grid = box()
    fwl = 2096.0
    res = apply_to_grid(grid, contacts(fwl), SaturationModel.from_dict(MODEL), "PORO", "PERMX", integration="centre")
    centres = Z0 + DZ * (np.arange(6) + 0.5)
    np.testing.assert_allclose(res["sw"][0, 0, :], sw_truth(centres, fwl), rtol=1e-6)
    np.testing.assert_allclose(res["height"][1, 2, :], fwl - centres, rtol=1e-6)
    np.testing.assert_allclose(res["pc"][0, 0, :], np.maximum(fwl - centres, 0) * (RHO_W - RHO_O) * G / 1e5, rtol=1e-6)
    assert (res["sw"][:, :, 3:] == 1.0).all() and (res["sg"] == 0).all()


def test_closed_form_average_far_above_the_contact():
    # layer 0 spans h = 86 - 96 m above FWL 2166, well above the entry height: the mean of a h^b has a closed form
    grid = box()
    fwl = 2166.0
    res = apply_to_grid(grid, contacts(fwl), SaturationModel.from_dict(MODEL), "PORO", "PERMX")
    c = J_BAR * (RHO_W - RHO_O) * G / 1e5 * np.sqrt(PERM / PHI) / SIGMA_OW  # J = c * h
    h0, h1 = fwl - (Z0 + DZ), fwl - Z0
    swn = A * c**B * (h1 ** (B + 1) - h0 ** (B + 1)) / ((B + 1) * (h1 - h0))
    assert res["sw"][0, 0, 0] == pytest.approx(SWIRR + (1 - SWIRR) * swn, rel=1e-6)


def test_cell_average_matches_the_integral_also_across_the_contact():
    grid = box()
    fwl = 2096.0  # inside layer 2 (2090 - 2100): 6 m of it above the FWL
    m = SaturationModel.from_dict(MODEL)
    res = apply_to_grid(grid, contacts(fwl), m, "PORO", "PERMX")
    exact = np.array([mean_sw(Z0 + DZ * k, Z0 + DZ * (k + 1), fwl) for k in range(6)])
    got = res["sw"][0, 0, :]
    np.testing.assert_allclose(got[:2], exact[:2], atol=2e-5)  # smooth part of the curve
    assert got[2] == pytest.approx(exact[2], abs=6e-3)  # the cell holding FWL and the entry kink
    assert (got[3:] == 1.0).all()
    # more quadrature points close the remaining gap; the water part of the cell is exact by construction
    fine = apply_to_grid(grid, contacts(fwl), m, "PORO", "PERMX", n_points=12)["sw"][0, 0, 2]
    assert abs(fine - exact[2]) < 0.5 * abs(got[2] - exact[2]) and abs(fine - exact[2]) < 5e-4
    assert got[2] > 0.4  # at least the 40 % of the cell below the FWL is water
    # the centre value of that cell is a poor stand-in for its average
    centre = apply_to_grid(grid, contacts(fwl), m, "PORO", "PERMX", integration="centre")["sw"][0, 0, 2]
    assert abs(centre - exact[2]) > 0.1


def test_owc_forces_water_between_owc_and_fwl():
    grid = box()
    fwl, owc = 2096.0, 2093.0
    res = apply_to_grid(grid, contacts(fwl, owc=owc), SaturationModel.from_dict(MODEL), "PORO", "PERMX")
    # layer 2: 3 m above the OWC (heights 3 - 6 m above the FWL), 7 m of water
    expect = 0.7 + 0.3 * mean_sw(2090.0, owc, fwl)
    assert res["sw"][0, 0, 2] == pytest.approx(expect, abs=1e-4)


def test_gas_cap_gives_gas_saturation_and_a_pc_kink_at_the_goc():
    grid = box()
    fwl, goc = 2096.0, 2084.0  # GOC inside layer 1 (2080 - 2090)
    res = apply_to_grid(grid, contacts(fwl, goc=goc), SaturationModel.from_dict(MODEL), "PORO", "PERMX")
    gas_part = 0.4 * (1 - mean_sw(2080.0, goc, fwl, goc=goc))
    oil_part = 0.6 * (1 - mean_sw(goc, 2090.0, fwl, goc=goc))
    assert res["sg"][0, 0, 1] == pytest.approx(gas_part, abs=2e-5)
    assert 1 - res["sw"][0, 0, 1] == pytest.approx(gas_part + oil_part, abs=2e-5)
    assert res["sg"][0, 0, 0] == pytest.approx(1 - res["sw"][0, 0, 0])  # all hydrocarbon in the top layer is gas
    assert (res["sg"][:, :, 2:] == 0).all()
    assert res["sw"][0, 0, 0] == pytest.approx(mean_sw(2070.0, 2080.0, fwl, goc=goc), abs=2e-5)


def test_dipping_cell_is_averaged_over_its_whole_volume():
    fwl = 2096.0
    m = SaturationModel.from_dict(MODEL)
    cm = contacts(fwl)
    # one 8 m thick cell dipping 12 m from corner to corner, its deep side reaching below the FWL
    tops = np.array([2080.0, 2084.0, 2088.0, 2092.0])  # corners (i,j), (i+1,j), (i,j+1), (i+1,j+1): top = 2080 + 4u + 8v
    zc = np.concatenate([tops, tops + 8.0])[None, :]
    args = (np.zeros(1, dtype=int), np.zeros(1, dtype=int), np.array([PHI]), np.array([PERM]))
    sw, _ = saturation_core(cm, m, zc, *args, "cell")
    u = (np.arange(60) + 0.5) / 60
    exact = np.mean([mean_sw(2080 + 4 * a + 8 * b, 2088 + 4 * a + 8 * b, fwl, n=4001) for a in u for b in u])
    assert sw[0] == pytest.approx(exact, abs=3e-3)
    # neither the centre value nor the average of the four corner columns is a substitute
    centre, _ = saturation_core(cm, m, zc, *args, "centre")
    corners = np.mean([mean_sw(t, t + 8.0, fwl) for t in tops])
    assert abs(centre[0] - exact) > 0.05 and abs(corners - exact) > 0.02
    # a dipping cell wholly above the contact (smooth Sw): the 2 x 2 line pattern is already accurate
    high = zc - 40.0
    sw_high, _ = saturation_core(cm, m, high, *args, "cell")
    u = (np.arange(20) + 0.5) / 20
    exact_high = np.mean([mean_sw(2040 + 4 * a + 8 * b, 2048 + 4 * a + 8 * b, fwl, n=2001) for a in u for b in u])
    assert sw_high[0] == pytest.approx(exact_high, abs=1e-4)


def test_non_reservoir_and_undefined_cells():
    grid = box()
    phi = np.full(grid.dims, PHI)
    phi[0, 0, 0] = 0.0
    phi[1, 0, 0] = np.nan
    perm = np.full(grid.dims, PERM)
    perm[2, 0, 0] = 0.0
    grid.add_property("PORO", phi)
    grid.add_property("PERMX", perm)
    res = apply_to_grid(grid, contacts(2096.0), SaturationModel.from_dict(MODEL), "PORO", "PERMX")
    assert res["sw"][0, 0, 0] == 1.0 and res["sw"][2, 0, 0] == 1.0  # no porosity / no permeability: water
    assert np.isnan(res["sw"][1, 0, 0])  # undefined input stays undefined
    assert res["sw"][3, 0, 0] < 0.5


def test_regions_by_zone_and_property_use_their_own_contacts():
    zones = [GridZone("Upper", 0, 3, 0), GridZone("Lower", 3, 6, 1)]
    grid = box(zones=zones)
    cm = ContactModel.from_dict({"regionBy": "zone", "default": {**CONTACTS["default"], "fwl": 2096.0},
                                 "regions": [{"name": "Lower", "zones": ["Lower"], "fwl": 2140.0}]})
    res = apply_to_grid(grid, cm, SaturationModel.from_dict(MODEL), "PORO", "PERMX")
    centres = Z0 + DZ * (np.arange(6) + 0.5)
    np.testing.assert_allclose(res["height"][0, 0, :3], 2096.0 - centres[:3], rtol=1e-6)
    np.testing.assert_allclose(res["height"][0, 0, 3:], 2140.0 - centres[3:], rtol=1e-6)
    assert res["sw"][0, 0, 4] == pytest.approx(mean_sw(2110.0, 2120.0, 2140.0), abs=2e-5)  # oil below the upper FWL
    seg = np.ones(grid.dims)
    seg[2:] = 2
    grid.add_property("SEGMENT", seg, discrete=True)
    cm = ContactModel.from_dict({"regionBy": "property", "property": "SEGMENT", "default": {**CONTACTS["default"], "fwl": 2096.0},
                                 "regions": [{"name": "East", "codes": [2], "fwl": 2076.0}]})
    res = apply_to_grid(grid, cm, SaturationModel.from_dict(MODEL), "PORO", "PERMX")
    assert res["sw"][0, 0, 1] < 0.5 and res["sw"][3, 0, 1] == 1.0  # east block: layer 1 is below its FWL
    assert (res["region"][2:] == 1).all() and (res["region"][:2] == 0).all()
    no_fwl = ContactModel.from_dict({"regionBy": "property", "property": "SEGMENT", "default": CONTACTS["default"] | {"fwl": None},
                                     "regions": [{"name": "East", "codes": [2], "fwl": 2076.0}]})
    with pytest.raises(ValueError, match="free-water level"):
        apply_to_grid(grid, no_fwl, SaturationModel.from_dict(MODEL), "PORO", "PERMX")


def test_rock_types_on_the_grid():
    zones = [GridZone("Upper", 0, 3, 0), GridZone("Lower", 3, 6, 1)]
    grid = box(zones=zones)
    fac = np.ones(grid.dims)
    fac[:2] = 2
    fac[3] = 9  # a code the model has no function for
    grid.add_property("FACIES", fac, discrete=True, curve="FACIES")
    good, poor = (0.30, -0.45, 0.05), (0.55, -0.30, 0.15)
    by_curve = SaturationModel.from_dict({
        "function": "leverett_j", "rockType": {"by": "curve", "curve": "FACIES"},
        "groups": [{"code": 1, "label": "good", "params": dict(zip("a b swirr".split(), good))},
                   {"code": 2, "label": "poor", "params": dict(zip("a b swirr".split(), poor))}],
    })
    fwl = 2166.0
    res = apply_to_grid(grid, contacts(fwl), by_curve, "PORO", "PERMX")  # property found through its linked curve
    assert res["sw"][2, 0, 0] == pytest.approx(mean_sw(2070, 2080, fwl, params=good), abs=2e-5)
    assert res["sw"][0, 0, 0] == pytest.approx(mean_sw(2070, 2080, fwl, params=poor), abs=2e-5)
    assert np.isnan(res["sw"][3, 0, 0])  # no function and no fallback: left undefined, never guessed
    with_fallback = SaturationModel.from_dict({**by_curve.to_dict(), "fallback": dict(zip("a b swirr".split(), good))})
    assert apply_to_grid(grid, contacts(fwl), with_fallback, "PORO", "PERMX")["sw"][3, 0, 0] == pytest.approx(res["sw"][2, 0, 0])
    by_zone = SaturationModel.from_dict({
        "function": "leverett_j", "rockType": {"by": "zone"},
        "groups": [{"code": 0, "label": "Upper", "params": dict(zip("a b swirr".split(), good))},
                   {"code": 1, "label": "Lower", "params": dict(zip("a b swirr".split(), poor))}],
    })
    res = apply_to_grid(grid, contacts(fwl), by_zone, "PORO", "PERMX")
    assert res["sw"][0, 0, 0] == pytest.approx(mean_sw(2070, 2080, fwl, params=good), abs=2e-5)
    assert res["sw"][0, 0, 5] == pytest.approx(mean_sw(2120, 2130, fwl, params=poor), abs=2e-5)
    perm = np.full(grid.dims, PERM)
    perm[0] = 2.0
    grid.add_property("PERMX", perm)
    by_perm = SaturationModel.from_dict({
        "function": "leverett_j", "rockType": {"by": "permClass", "edges": [10.0]},
        "groups": [{"code": 0, "label": "tight", "params": dict(zip("a b swirr".split(), poor))},
                   {"code": 1, "label": "good", "params": dict(zip("a b swirr".split(), good))}],
    })
    res = apply_to_grid(grid, contacts(fwl), by_perm, "PORO", "PERMX")
    assert res["sw"][0, 0, 0] == pytest.approx(mean_sw(2070, 2080, fwl, perm=2.0, params=poor), abs=2e-5)
    assert res["sw"][1, 0, 0] == pytest.approx(mean_sw(2070, 2080, fwl, params=good), abs=2e-5)


def test_hydrocarbon_volume_does_not_depend_on_cell_thickness_with_cell_averaging():
    """A 60 m column cut into 60 cells or into 3: the cell-average Sw preserves the hydrocarbon
    pore volume, the cell-centre Sw does not when cells are coarse against the transition zone."""
    fwl = 2096.0
    m = SaturationModel.from_dict(MODEL)

    def hcpv(nz: int, integration: str) -> float:
        grid = box(nz=nz, dz=60.0 / nz, nx=1, ny=1)
        sw = apply_to_grid(grid, contacts(fwl), m, "PORO", "PERMX", integration=integration)["sw"]
        return float((bulk_volumes(grid) * PHI * (1 - sw)).sum())

    exact = 100.0 * 100.0 * PHI * (1 - mean_sw(2070.0, 2130.0, fwl)) * 60.0
    fine, coarse = hcpv(60, "cell"), hcpv(3, "cell")
    assert fine == pytest.approx(exact, rel=1e-3) and coarse == pytest.approx(exact, rel=5e-3)
    assert hcpv(60, "centre") == pytest.approx(exact, rel=5e-3)  # thin cells: either rule works
    assert abs(hcpv(3, "centre") / exact - 1) > 0.05  # 20 m cells: the centre rule is off by more than 5 %


def test_swl_output_is_the_function_high_above_the_contact_and_never_above_sw():
    grid = box()
    fwl = 2096.0
    res = apply_to_grid(grid, contacts(fwl), SaturationModel.from_dict(MODEL), "PORO", "PERMX", swl_height=300.0)
    expect = float(sw_truth(np.array([fwl - 300.0]), fwl)[0])
    assert res["swl"][0, 0, 0] == pytest.approx(expect, rel=1e-6)
    assert (res["swl"] <= res["sw"] + 1e-7).all()
    low = apply_to_grid(grid, contacts(fwl), SaturationModel.from_dict(MODEL), "PORO", "PERMX", swl_height=5.0)
    assert low["swl"][0, 0, 0] == pytest.approx(low["sw"][0, 0, 0])  # capped by the cell's own Sw


# ----------------------------------------------------------------- endpoints
def project_with_grid(tmp_path, grid: GridModel) -> tuple:
    z = np.arange(2071.125, 2129.0, 0.25)  # no sample on a cell boundary
    sw = sw_truth(z, 2096.0)
    df = pd.DataFrame({"MD": z + 20.0, "X": 150.0, "Y": 150.0, "TVDSS": z, "ZONE": 0, "PHIT": PHI, "KLOGH": PERM, "SW": sw})
    project = Project("box", wells=[Well("W1", 150.0, 150.0, 20.0, df)],
                      curves=[CurveMeta("PHIT", "porosity"), CurveMeta("KLOGH", "perm"), CurveMeta("SW", "sw")],
                      zones=[Zone(0, "Res")])
    project.update_geometry_curves()
    project.grid = grid
    return make_api(project, tmp_path), project


def test_preview_apply_and_wells_endpoints(tmp_path):
    grid = box()
    api, project = project_with_grid(tmp_path, grid)
    cm = {"default": {**CONTACTS["default"], "fwl": 2096.0}}
    assert "No saturation-height model" in fail(api, "sat_grid_preview", k=1, contacts=cm)
    fit = call(api, "sat_fit", contacts=cm, fit={"swirr": 0.05})
    p = fit["groups"][0]["params"]
    assert p["a"] == pytest.approx(A, rel=0.02) and p["b"] == pytest.approx(B, abs=0.01)
    model = fit["model"]
    layer = call(api, "sat_grid_preview", k=2, model=model, contacts=cm, porosity="PORO", permeability="PERMX")
    assert layer["kind"] == "layer" and layer["n"] == 12 and decode(layer["quads"]).shape == (12, 4, 2)
    np.testing.assert_allclose(decode(layer["values"]), mean_sw(2080.0, 2090.0, 2096.0), atol=2e-3)
    assert layer["summary"]["nCells"] == 12 and layer["summary"]["nAboveFwl"] == 12
    sec = call(api, "sat_grid_preview", section={"axis": "I", "index": 2}, model=model, contacts=cm,
               porosity="PORO", permeability="PERMX", output="height")
    quads = decode(sec["quads"])
    assert sec["kind"] == "section" and quads.shape == (3 * 6, 4, 2) and sec["length"] == pytest.approx(300.0)
    first = quads[(decode(sec["along"]) == 1) & (decode(sec["k"]) == 1)][0]
    np.testing.assert_allclose(first, [[0, 2070], [100, 2070], [100, 2080], [0, 2080]])
    np.testing.assert_allclose(decode(sec["values"])[decode(sec["k"]) == 1], 2096.0 - 2075.0)
    assert "either a layer" in fail(api, "sat_grid_preview", model=model, contacts=cm)
    assert "output must be" in fail(api, "sat_grid_preview", k=1, model=model, contacts=cm, output="swx")
    # nothing was registered by the previews
    assert set(grid.props) == {"PORO", "PERMX"}
    call(api, "sat_set_contacts", contacts=cm)
    call(api, "sat_set_model", model=model)
    done = call(api, "sat_grid_apply", porosity="PORO", permeability="PERMX",
                outputs={"shc": "SHC", "height": "HAFWL", "pc": "PC", "swl": "SWL"}, swlHeight=250)
    assert done["created"] == ["SW_SHF", "SHC", "HAFWL", "PC", "SWL"] and done["summary"]["nUndefined"] == 0
    sw = grid.props["SW_SHF"]
    assert sw.curve == "SW" and sw.origin == "computed"
    assert sw.meta["function"] == "leverett_j" and sw.meta["integration"] == "cell" and sw.meta["contacts"]["default"]["fwl"] == 2096.0
    np.testing.assert_allclose(grid.props["SHC"].values, 1 - sw.values, atol=1e-6)
    assert {p["name"] for p in done["grid"]["properties"]} >= {"SW_SHF", "SHC", "HAFWL", "PC", "SWL"}
    assert "swlHeight" in fail(api, "sat_grid_apply", outputs={"swl": "SWL2"})
    # the well: log, function and grid saturations agree cell by cell
    wells = call(api, "sat_grid_wells", porosity="PORO", permeability="PERMX")
    assert wells["nCells"] == 6 and wells["nCellsWithLog"] == 6 and wells["sameRockType"]["nCells"] == 6
    for key in ("function", "grid", "gridVsFunction"):
        assert wells["overall"][key]["rmse"] < 5e-3, key
    np.testing.assert_allclose(decode(wells["cells"]["swLog"]), decode(wells["cells"]["swGrid"]), atol=8e-3)
    assert wells["byWell"][0]["well"] == "W1" and wells["byWell"][0]["nCells"] == 6
    # a model that needs permeability says so when the grid has none
    grid.remove_property("PERMX")
    assert "needs a grid permeability property" in fail(api, "sat_grid_apply")


def test_default_porosity_follows_the_basis_of_the_sw_curve(tmp_path):
    """F7: an Archie Sw (total-porosity basis) is paired with total porosity by default, even when the grid
    models effective porosity; mismatches are reported."""
    grid = box()
    api, project = project_with_grid(tmp_path, grid)
    df = project.wells["W1"].data
    df["PHIE"] = 0.8 * df["PHIT"]
    project.curves = {"PHIE": CurveMeta("PHIE", "porosity", description="Effective porosity"),
                      "PHIT": CurveMeta("PHIT", "porosity", description="Total porosity"),
                      "KLOGH": project.curves["KLOGH"],
                      "SW": CurveMeta("SW", "sw", description="Water saturation, Archie a=1 m=2 n=2")}
    grid.add_property("PHIF", grid.props["PORO"].values * 0.8, curve="PHIE")  # the grid models effective porosity
    api.invalidate()
    d = call(api, "sat_setup")["defaults"]["curves"]
    assert d["porosity"] == "PHIT" and d["porosityBasis"] == {"sw": "total", "porosity": "total"}
    assert d["porosityCurves"] == ["PHIT", "PHIE"]
    fit = call(api, "sat_fit", porosityCurve="PHIE", contacts={"default": {**CONTACTS["default"], "fwl": 2096.0}})
    assert any("total-porosity basis" in w for w in fit["warnings"])
    ok = call(api, "sat_fit", contacts={"default": {**CONTACTS["default"], "fwl": 2096.0}})
    assert ok["warnings"] == [] and ok["model"]["source"]["porosityCurve"] == "PHIT"
    applied = call(api, "sat_grid_preview", k=1, model=ok["model"], contacts={"default": {**CONTACTS["default"], "fwl": 2096.0}},
                   porosity="PHIF", permeability="PERMX")
    assert any("Grid porosity PHIF is effective porosity" in w for w in applied["warnings"])
    # an Sw whose description says nothing keeps the old rule (the grid-linked porosity first)
    project.curves["SW"] = CurveMeta("SW", "sw")
    api.invalidate()
    assert call(api, "sat_setup")["defaults"]["curves"]["porosity"] == "PHIE"


def test_blocked_sw_is_pore_volume_weighted(tmp_path):
    """Half a cell is tight water-bearing rock, half is good oil sand: the blocked Sw must be the
    pore-volume average (close to the sand's Sw), not the thickness average (close to 0.5)."""
    grid = box()
    api, project = project_with_grid(tmp_path, grid)
    df = project.wells["W1"].data
    tight = (df["TVDSS"] >= 2080.0) & (df["TVDSS"] < 2085.0)
    df.loc[tight, "PHIT"] = 0.02
    df.loc[tight, "KLOGH"] = 0.001
    df.loc[tight, "SW"] = 1.0
    api.invalidate()
    cm = {"default": {**CONTACTS["default"], "fwl": 2096.0}}
    wells = call(api, "sat_grid_wells", model=MODEL, contacts=cm, porosity="PORO", permeability="PERMX")
    cell = decode(wells["cells"]["k"]) == 2
    sw_log = float(decode(wells["cells"]["swLog"])[cell][0])
    sand = float(df.loc[(df["TVDSS"] >= 2085.0) & (df["TVDSS"] < 2090.0), "SW"].mean())
    expect = (0.02 * 1.0 + PHI * sand) / (0.02 + PHI)
    assert sw_log == pytest.approx(expect, abs=5e-3) and sw_log < 0.5 * (1.0 + sand) - 0.2
    # hydrocarbon pore thickness of the blocked log equals that of the samples
    phi_log = float(decode(wells["cells"]["porosityLog"])[cell][0])
    assert phi_log * (1 - sw_log) == pytest.approx(0.5 * PHI * (1 - sand), rel=2e-2)
