"""The property calculator, the readiness checklist and the export of include files."""

from __future__ import annotations

import os

import numpy as np
import pytest

xtgeo = pytest.importorskip("xtgeo")

from helpers_saturation import CONTACTS, call, fail, make_api, make_project  # noqa: E402
from logatlas.grid.model import GridError, GridModel, GridZone  # noqa: E402
from logatlas.model import Filter, Project  # noqa: E402
from logatlas.saturation.contacts import ContactModel  # noqa: E402
from logatlas.saturation.model import SaturationModel  # noqa: E402
from logatlas.simready import checks as ck  # noqa: E402
from logatlas.simready import derive as dv  # noqa: E402
from logatlas.simready import export as ex  # noqa: E402

NX, NY, NZ = 4, 3, 5
ZONES = [GridZone("Upper", 0, 2, 0), GridZone("Lower", 2, 5, 1)]
CM = ContactModel.from_dict({"default": {**CONTACTS["default"], "fwl": 2035.0}})


def box(inactive=True) -> GridModel:
    xg = xtgeo.create_box_grid((NX, NY, NZ), origin=(0.0, 0.0, 2000.0), increment=(100.0, 100.0, 10.0))
    if inactive:
        act = np.ones((NX, NY, NZ), dtype=np.int32)
        act[0, 0, 0] = 0
        xg.set_actnum(xtgeo.GridProperty(xg, name="ACTNUM", values=act, discrete=True))
    grid = GridModel(xg, zones=list(ZONES), zone_source="manifest", name="box")
    i, j, k = np.indices(grid.dims)
    grid.add_property("PORO", 0.10 + 0.02 * k + 0.001 * i)
    fac = np.where(i < 2, 1.0, 2.0)
    grid.add_property("FACIES", fac, discrete=True, codes={1: "Sand", 2: "Silt"})
    return grid


def good_set(grid: GridModel) -> dict:
    """A complete, clean property set on the box grid."""
    phi = grid.props["PORO"].values
    grid.add_property("PERMX", 10.0 ** (-1.0 + 15.0 * phi))
    grid.add_property("PERMZ", 0.1 * 10.0 ** (-1.0 + 15.0 * phi))
    z = grid.centres[..., 2]
    grid.add_property("SW", np.where(z < 2035.0, 0.3, 1.0))
    grid.add_property("SWL", np.full(grid.dims, 0.2))
    grid.add_property("EQLNUM", np.ones(grid.dims), discrete=True)
    grid.add_property("FIPNUM", np.where(np.arange(NZ) < 2, 1.0, 2.0)[None, None, :] * np.ones(grid.dims), discrete=True)
    return {"PORO": "PORO", "PERMX": "PERMX", "PERMZ": "PERMZ", "SWATINIT": "SW", "SWL": "SWL",
            "EQLNUM": "EQLNUM", "FIPNUM": "FIPNUM"}


def item(result: dict, id_: str) -> dict:
    return next(i for i in result["items"] if i["id"] == id_)


# ------------------------------------------------------------------ calculator
def test_linear_poroperm_and_kvkh():
    grid = box()
    phi = grid.props["PORO"].values
    r = dv.derive(grid, "linear", {"source": "PORO", "scale": 2.0, "offset": 0.01, "max": 0.3})
    np.testing.assert_allclose(r["values"][1, 1, :], np.minimum(2 * phi[1, 1, :] + 0.01, 0.3), rtol=1e-6)
    assert r["meta"]["operation"] == "linear" and r["meta"]["scale"] == 2.0
    # one transform per facies; a code without a row uses the default
    r = dv.derive(grid, "poroperm", {"porosity": "PORO", "by": "property", "property": "FACIES",
                                     "table": [{"key": 1, "a": -1.0, "b": 15.0}], "default": {"a": -2.0, "b": 10.0}})
    np.testing.assert_allclose(r["values"][0, 1, 2], 10 ** (-1.0 + 15.0 * phi[0, 1, 2]), rtol=1e-5)
    np.testing.assert_allclose(r["values"][3, 1, 2], 10 ** (-2.0 + 10.0 * phi[3, 1, 2]), rtol=1e-5)
    grid.add_property("PERMX", r["values"], meta=r["meta"])
    # zero porosity gives zero permeability, undefined porosity stays undefined
    p0 = phi.copy()
    p0[1, 1, 1], p0[2, 1, 1] = 0.0, np.nan
    grid.add_property("PORO0", p0)
    k0 = dv.derive(grid, "poroperm", {"porosity": "PORO0", "table": [{"a": -1.0, "b": 15.0}]})["values"]
    assert k0[1, 1, 1] == 0.0 and np.isnan(k0[2, 1, 1])
    # Kv/Kh: one ratio, or one per zone
    kz = dv.derive(grid, "kvkh", {"permeability": "PERMX", "ratio": 0.1})["values"]
    np.testing.assert_allclose(kz, 0.1 * grid.props["PERMX"].values, rtol=1e-6)
    kz = dv.derive(grid, "kvkh", {"permeability": "PERMX", "by": "zone",
                                  "table": [{"key": "Upper", "ratio": 0.5}, {"key": "Lower", "ratio": 0.01}]})["values"]
    kx = grid.props["PERMX"].values
    np.testing.assert_allclose(kz[1, 1, 0], 0.5 * kx[1, 1, 0], rtol=1e-6)
    np.testing.assert_allclose(kz[1, 1, 4], 0.01 * kx[1, 1, 4], rtol=1e-6)
    with pytest.raises(GridError, match="negative"):
        dv.derive(grid, "kvkh", {"permeability": "PERMX", "ratio": -1})
    with pytest.raises(GridError, match="Unknown operation"):
        dv.derive(grid, "eval", {"expr": "__import__('os')"})  # there is no expression language


def test_lookup_cutoff_and_regions():
    grid = box()
    ntg = dv.derive(grid, "lookup", {"by": "property", "property": "FACIES",
                                     "table": [{"key": 1, "value": 0.9}, {"key": 2, "value": 0.4}]})
    assert ntg["values"][0, 0, 1] == pytest.approx(0.9) and ntg["values"][3, 0, 1] == pytest.approx(0.4) and not ntg["discrete"]
    net = dv.derive(grid, "cutoff", {"conditions": [{"property": "PORO", "min": 0.14}], "names": ["Non-net", "Net"]})
    phi = grid.props["PORO"].values
    np.testing.assert_array_equal(net["values"] == 1, phi >= 0.14)
    assert net["discrete"] and net["codes"] == {0: "Non-net", 1: "Net"}
    # ACTNUM-style mask from a minimum pore volume: bulk 1e5 m3 * porosity
    act = dv.derive(grid, "cutoff", {"minPoreVolume": 1.3e4, "porosity": "PORO"})
    np.testing.assert_array_equal(act["values"] == 1, np.nan_to_num(1e5 * phi) >= 1.3e4)
    with pytest.raises(GridError, match="at least one condition"):
        dv.derive(grid, "cutoff", {})
    zones = dv.derive(grid, "regions", {"source": "zones"})
    assert zones["codes"] == {1: "Upper", 2: "Lower"} and (zones["values"][:, :, :2] == 1).all() and (zones["values"][:, :, 2:] == 2).all()
    boxes = dv.derive(grid, "regions", {"source": "boxes", "default": 1, "defaultName": "Main",
                                        "boxes": [{"code": 2, "name": "East", "i": [3, 4]}, {"code": 3, "name": "Deep", "k": [5, 5]}]})
    v = boxes["values"]
    assert v[0, 0, 0] == 1 and v[2, 0, 0] == 2 and v[2, 0, 4] == 3 and boxes["codes"] == {2: "East", 3: "Deep", 1: "Main"}
    poly = dv.derive(grid, "regions", {"source": "polygons", "polygons": [
        {"code": 7, "name": "North", "polygon": [[-1, 150], [401, 150], [401, 301], [-1, 301]]}]})
    assert (poly["values"][:, 2, :] == 7).all() and (poly["values"][:, :1, :] == 1).all()
    grid.add_property("ZONES", zones["values"], discrete=True, codes=zones["codes"])
    cross = dv.derive(grid, "regions", {"source": "cross", "a": "ZONES", "b": "FACIES"})
    assert len(cross["codes"]) == 4 and "Upper / Sand" in cross["codes"].values()
    # equilibration regions from the fluid regions, saturation regions from the saturation model
    cm = ContactModel.from_dict({"regionBy": "zone", "default": CONTACTS["default"],
                                 "regions": [{"name": "Deep block", "zones": ["Lower"], "fwl": 2060.0}]})
    eql = dv.derive(grid, "regions", {"source": "contactRegions"}, contacts=cm)
    assert eql["codes"] == {1: "Default", 2: "Deep block"} and (eql["values"][:, :, 2:] == 2).all()
    model = SaturationModel.from_dict({"function": "sw_height", "rockType": {"by": "curve", "property": "FACIES"},
                                       "groups": [{"code": 2, "label": "Silt", "params": {"a": 1.0, "b": -0.5}},
                                                  {"code": 1, "label": "Sand", "params": {"a": 0.5, "b": -0.5}}]})
    sat = dv.derive(grid, "regions", {"source": "rockTypes"}, saturation_model=model)
    assert sat["codes"] == {1: "Sand", 2: "Silt"} and sat["values"][0, 0, 1] == 1 and sat["values"][3, 0, 1] == 2


def test_poroperm_fit_from_logs_feeds_the_calculator(tmp_path):
    project = make_project(noise=0.0, seed=3)
    r = dv.poroperm_from_logs(project, "PHIT", "KLOGH", Filter(), by="curve", curve="FACIES", method="linear")
    rows = {row["key"]: row for row in r["table"]}
    # the synthetic wells follow log10 K = 0.5 + 9 phi (good sand) and -1 + 10 phi (poor sand), scatter 0.25
    assert rows[1]["b"] == pytest.approx(9.0, abs=1.5) and rows[1]["a"] == pytest.approx(0.5, abs=0.4)
    assert rows[2]["b"] == pytest.approx(10.0, abs=1.5) and rows[2]["n"] > 100
    rma = dv.poroperm_from_logs(project, "PHIT", "KLOGH", Filter(), by="curve", curve="FACIES", method="rma")
    assert {row["key"]: row for row in rma["table"]}[1]["b"] > rows[1]["b"]  # RMA is steeper than y-on-x
    project.grid = box()
    api = make_api(project, tmp_path)
    table = call(api, "simready_poroperm_fit", porosityCurve="PHIT", permeabilityCurve="KLOGH", by="curve",
                 curve="FACIES", method="linear")
    done = call(api, "simready_derive", name="PERMX", operation="poroperm", curve="KLOGH",
                params={"porosity": "PORO", "by": "property", "property": "FACIES", "table": table["table"], "default": table["default"]})
    assert done["created"] == "PERMX" and done["property"]["curve"] == "KLOGH" and done["property"]["origin"] == "computed"
    assert project.grid.props["PERMX"].meta["operation"] == "poroperm"
    assert "Unknown curve" in fail(api, "simready_poroperm_fit", porosityCurve="PHIX", permeabilityCurve="KLOGH")
    assert "discrete property" in fail(api, "simready_derive", name="X", operation="linear", params={"source": "FACIES"})


def test_poroperm_fit_defaults_to_least_squares_and_guards_weak_or_inverted_groups():
    """F6: OLS is the default; a group with an inverted trend takes the pooled fit, a weak RMA its OLS fit."""
    project = make_project(noise=0.0, seed=3)
    rng = np.random.default_rng(5)
    for well in project.wells.values():
        d = well.data
        poor = d["FACIES"] == 2
        d.loc[poor, "KLOGH"] = 10.0 ** (3.0 - 10.0 * d.loc[poor, "PHIT"])  # K falls with porosity in facies 2
        shale = d["FACIES"] == 3  # a faint positive trend buried in scatter
        d.loc[shale, "KLOGH"] = 10.0 ** (-3.0 + 3.0 * d.loc[shale, "PHIT"] + rng.normal(0, 0.3, int(shale.sum())))
    r = dv.poroperm_from_logs(project, "PHIT", "KLOGH", Filter(), by="curve", curve="FACIES")
    assert r["method"] == "linear" and r["minR2"] == 0.3
    rows = {row["key"]: row for row in r["table"]}
    assert rows[1]["fallback"] is None and rows[1]["b"] == rows[1]["fitB"] > 0 and rows[1]["r2"] > 0.3
    assert rows[2]["fitB"] == pytest.approx(-10.0, abs=0.5)  # the group's own fit is reported ...
    assert rows[2]["fallback"] == "pooled" and rows[2]["b"] == r["default"]["b"] and rows[2]["a"] == r["default"]["a"]
    assert "does not increase" in rows[2]["note"]
    # facies 3: weak positive correlation. OLS is kept (close to the group's mean log K) with a note ...
    shale = rows[3]
    assert shale["r2"] < 0.3 and shale["fitB"] > 0
    assert shale["fallback"] is None and shale["b"] == shale["fitB"] and "weak correlation" in shale["note"]
    # ... while RMA's slope there (s_logK / s_phi, whatever r is) is several times steeper and is replaced by OLS
    rma = {row["key"]: row for row in dv.poroperm_from_logs(project, "PHIT", "KLOGH", Filter(), by="curve",
                                                            curve="FACIES", method="rma")["table"]}
    assert rma[3]["fallback"] == "ols" and rma[3]["b"] == pytest.approx(shale["fitB"]) and rma[3]["fitB"] > 3 * rma[3]["b"]
    assert rma[1]["fallback"] is None and rma[1]["b"] > rows[1]["b"]


# ------------------------------------------------------------------ checklist
def test_a_clean_property_set_passes():
    grid = box()
    r = ck.run_checks(grid, CM, good_set(grid))
    assert r["status"] == "pass" and r["counts"]["fail"] == 0 and r["counts"]["warn"] == 0, [i for i in r["items"] if i["status"] in ("warn", "fail")]
    assert r["nActive"] == NX * NY * NZ - 1
    pv = item(r, "pore-volume")["value"]["total"]
    assert pv == pytest.approx(float((1e5 * grid.props["PORO"].values[grid.active]).sum()), rel=1e-6)
    assert item(r, "permy")["status"] == "info" and item(r, "ntg")["status"] == "info"
    assert item(r, "contact-cells")["n"] == NX * NY  # layer 2030 - 2040 is cut by the FWL at 2035
    assert item(r, "kvkh")["value"]["median"] == pytest.approx(0.1)


def test_broken_properties_trip_the_right_checks():
    grid = box()
    roles = good_set(grid)

    def broken(name: str, edit) -> dict:
        v = grid.props[name].values.copy()
        edit(v)
        grid.add_property(name + "_BAD", v, discrete=grid.props[name].discrete)
        role = next(k for k, val in roles.items() if val == name)
        return ck.run_checks(grid, CM, {**roles, role: name + "_BAD"})

    def assign(index, value):
        def edit(v):
            v[index] = value
        return edit

    r = broken("PORO", assign((1, 1, 1), np.nan))
    assert item(r, "undefined-PORO")["status"] == "fail" and item(r, "undefined-PORO")["n"] == 1 and r["status"] == "fail"
    r = broken("PORO", assign((1, 1, 1), 0.7))
    assert item(r, "poro-range")["status"] == "fail" and item(r, "poro-range")["n"] == 1
    r = broken("PORO", assign((slice(None), 1, 1), 0.0))
    assert item(r, "poro-zero")["status"] == "warn" and item(r, "poro-zero")["n"] == NX
    assert item(r, "perm-without-poro")["status"] == "warn" and item(r, "perm-without-poro")["n"] == NX
    r = broken("PERMX", assign((2, 2, 2), 0.0))
    assert item(r, "poro-without-perm")["status"] == "warn" and item(r, "poro-without-perm")["n"] == 1
    r = broken("PERMX", assign((2, 2, 2), -5.0))
    assert item(r, "permx-range")["status"] == "fail"
    r = broken("PERMZ", lambda v: v.__imul__(50.0))
    assert item(r, "kvkh")["status"] == "warn" and item(r, "kvkh")["n"] == r["nActive"]
    r = broken("SW", assign((1, 1, 1), 1.2))
    assert item(r, "sw-range")["status"] == "fail" and item(r, "sw-range")["n"] == 1
    r = broken("SW", assign((1, 1, 0), 0.1))
    assert item(r, "sw-below-swl")["status"] == "fail" and item(r, "sw-below-swl")["n"] == 1
    r = broken("SW", assign((slice(None), slice(None), 4), 0.5))  # oil in the layer 2040 - 2050, wholly below the FWL
    below = item(r, "hc-below-fwl")
    assert below["status"] == "fail" and below["n"] == NX * NY and below["value"]["shareOfHcpv"] > 0.1
    r = broken("SW", assign((1, 1, 0), 1.0))
    assert item(r, "water-above-fwl")["status"] == "info" and item(r, "water-above-fwl")["n"] == 1
    r = broken("EQLNUM", assign((1, 1, 1), 0.0))
    assert item(r, "eqlnum-values")["status"] == "fail" and item(r, "eqlnum-values")["n"] == 1
    # one equilibration region covering two fluid regions with different contacts
    two = ContactModel.from_dict({"regionBy": "zone", "default": {**CONTACTS["default"], "fwl": 2035.0},
                                  "regions": [{"name": "Deep", "zones": ["Lower"], "fwl": 2045.0}]})
    r = ck.run_checks(grid, two, roles)
    assert item(r, "eqlnum-contacts")["status"] == "fail" and item(r, "eqlnum-contacts")["value"]["regions"] == [1]
    # missing roles
    r = ck.run_checks(grid, CM, {"PORO": "PORO"})
    assert item(r, "missing-PERMX")["status"] == "fail" and item(r, "missing-PERMZ")["status"] == "warn"
    with pytest.raises(GridError, match="Unknown role"):
        ck.run_checks(grid, CM, {"POROSITY": "PORO"})
    with pytest.raises(GridError, match="no property"):
        ck.run_checks(grid, CM, {"PORO": "NOPE"})


def test_isolated_cells_bodies_and_actnum_mask():
    grid = box(inactive=False)
    roles = good_set(grid)
    phi = grid.props["PORO"].values.copy()
    phi[:, :, 2] = 0.0  # a sealing layer splits the grid in two bodies
    phi[0, 0, 0] = 0.3
    phi[1, 0, 0] = phi[0, 1, 0] = phi[0, 0, 1] = 0.0  # ...and walls in one corner cell
    grid.add_property("PORO", phi)
    r = ck.run_checks(grid, CM, roles)
    assert item(r, "isolated")["n"] == 1 and item(r, "isolated")["value"]["poreVolume"] == pytest.approx(0.3e5, rel=1e-5)
    bodies = item(r, "bodies")
    assert bodies["value"]["bodies"] == 3 and bodies["status"] == "info"
    iso, labels, n = ck.isolated_cells(np.ones((3, 3, 3), dtype=bool))
    assert not iso.any() and n == 1
    # an ACTNUM mask removes the zero-porosity cells from every check
    mask = dv.derive(grid, "cutoff", {"conditions": [{"property": "PORO", "min": 1e-6}]})
    grid.add_property("ACTNUM", mask["values"], discrete=True)
    masked = ck.run_checks(grid, CM, {**roles, "ACTNUM": "ACTNUM"})
    assert item(masked, "actnum")["n"] == int((phi == 0).sum()) and item(masked, "poro-zero")["status"] == "pass"
    assert masked["nActive"] == int((phi > 0).sum())


# --------------------------------------------------------------------- export
def test_grdecl_writer_and_reader_round_trip(tmp_path):
    values = np.zeros((3, 2, 2))
    values[0, 0, 0], values[1, 0, 0], values[2, 1, 1] = 0.123456789, 1234.5, 1e-5
    path = str(tmp_path / "X.grdecl")
    ex.write_grdecl(path, "PORO", values, comments=["a comment"])
    text = open(path).read()
    assert text.startswith("-- a comment\nPORO\n") and text.rstrip().endswith("/") and "9*0" in text  # run-length compressed
    back = ex.read_grdecl(path, "PORO")
    np.testing.assert_allclose(back, values.ravel(order="F"), rtol=1e-6)  # natural order: I fastest
    ints = np.arange(12).reshape(3, 2, 2) // 4 + 1
    ex.write_grdecl(path, "FIPNUM", ints, integer=True)
    np.testing.assert_array_equal(ex.read_grdecl(path, "FIPNUM"), ints.ravel(order="F"))
    with pytest.raises(GridError, match="undefined"):
        ex.write_grdecl(path, "PORO", np.full((2, 2, 2), np.nan))
    with pytest.raises(GridError, match="not found"):
        ex.read_grdecl(path, "PERMX")


def test_export_round_trips_through_xtgeo(tmp_path):
    grid = box()
    roles = {**good_set(grid), "NTG": 0.85}
    model = SaturationModel.from_dict({"function": "leverett_j", "rockType": {"by": "curve", "property": "FACIES"},
                                       "groups": [{"code": 1, "label": "Sand", "params": {"a": 0.3, "b": -0.45, "swirr": 0.05}},
                                                  {"code": 2, "label": "Silt", "params": {"a": 0.55, "b": -0.3, "swirr": 0.15}}]})
    out = ex.export_model(grid, CM, roles, str(tmp_path / "handover"), saturation_model=model, title="Box")
    assert out["verified"] and all(f["verified"] in (True, None) for f in out["files"])
    files = {f["file"]: f for f in out["files"]}
    assert set(files) >= {"eclipse/GRID.grdecl", "eclipse/PORO.grdecl", "eclipse/PERMX.grdecl", "eclipse/PERMY.grdecl",
                          "eclipse/PERMZ.grdecl", "eclipse/NTG.grdecl", "eclipse/SWATINIT.grdecl", "eclipse/SWL.grdecl",
                          "eclipse/EQLNUM.grdecl", "eclipse/FIPNUM.grdecl", "roff/GRID.roff", "roff/PORO.roff", "roff/FIPNUM.roff"}
    assert files["eclipse/PERMY.grdecl"]["note"] == "copy of PERMX" and files["eclipse/NTG.grdecl"]["source"] == "constant 0.85"
    assert files["eclipse/SWATINIT.grdecl"]["section"] == "PROPS" and files["eclipse/FIPNUM.grdecl"]["section"] == "REGIONS"
    folder = out["folder"]
    # read every Eclipse include back with xtgeo, on the geometry that was exported with it
    xg = xtgeo.grid_from_file(os.path.join(folder, "eclipse", "GRID.grdecl"), fformat="grdecl")
    assert (xg.ncol, xg.nrow, xg.nlay) == grid.dims and int(xg.get_actnum().values.sum()) == int(grid.active.sum())
    act = grid.active
    for kw, name in (("PORO", "PORO"), ("PERMX", "PERMX"), ("PERMY", "PERMX"), ("PERMZ", "PERMZ"), ("SWATINIT", "SW"),
                     ("SWL", "SWL"), ("FIPNUM", "FIPNUM"), ("EQLNUM", "EQLNUM")):
        gp = xtgeo.gridproperty_from_file(os.path.join(folder, "eclipse", f"{kw}.grdecl"), fformat="grdecl", name=kw, grid=xg)
        got = np.ma.filled(gp.values.astype(float), np.nan)
        np.testing.assert_allclose(got[act], grid.props[name].values[act], rtol=2e-6, err_msg=kw)
        back = xtgeo.gridproperty_from_file(os.path.join(folder, "roff", f"{kw}.roff"), fformat="roff", name=kw, grid=grid.xgrid)
        np.testing.assert_allclose(np.ma.filled(back.values.astype(float), np.nan)[act], grid.props[name].values[act], rtol=2e-6, err_msg=kw)
    ntg = xtgeo.gridproperty_from_file(os.path.join(folder, "eclipse", "NTG.grdecl"), fformat="grdecl", name="NTG", grid=xg)
    np.testing.assert_allclose(np.ma.filled(ntg.values, np.nan)[act], 0.85, rtol=1e-6)
    # inactive cells: 0 for properties, 1 for region numbers
    raw = ex.read_grdecl(os.path.join(folder, "eclipse", "PORO.grdecl"), "PORO").reshape(grid.dims, order="F")
    assert raw[0, 0, 0] == 0.0
    assert ex.read_grdecl(os.path.join(folder, "eclipse", "FIPNUM.grdecl"), "FIPNUM").reshape(grid.dims, order="F")[0, 0, 0] == 1
    roff_grid = xtgeo.grid_from_file(os.path.join(folder, "roff", "GRID.roff"))
    assert (roff_grid.ncol, roff_grid.nrow, roff_grid.nlay) == grid.dims
    # the index lists every file, the includes, the RUNSPEC context, the EQUIL template and the J tables
    index = open(out["index"]).read()
    for needle in ("eclipse/PORO.grdecl", "INCLUDE", " 'eclipse/SWATINIT.grdecl' /", " 'eclipse/EQUIL.inc' /",
                   " 'eclipse/JFUNC.inc' /", "ENDSCALE", "<DATUM_DEPTH> <DATUM_PRESSURE> 2035.00 0.0 1990.00 0.0 1* 1* 0 /",
                   "TEMPLATE", "item 9 = 0", "JFUNC", "WATER 26", "SATNUM 1: Sand", "SATNUM 2: Silt", "0.318316",
                   "simulator-equivalent", "'conserve' is the default"):
        assert needle in index, needle
    # F2: EQUIL is an include whose missing items fail loudly; with a datum it is complete
    assert out["equil"][0]["record"] == "<DATUM_DEPTH> <DATUM_PRESSURE> 2035.00 0.0 1990.00 0.0 1* 1* 0 /"
    assert out["equil"][0]["complete"] is False
    equil_inc = open(os.path.join(folder, "eclipse", "EQUIL.inc")).read()
    assert "\nEQUIL\n <DATUM_DEPTH> <DATUM_PRESSURE> 2035.00" in equil_inc
    done = ex.equil_records(CM, {"depth": 2035.0, "pressure": 210.0}, 2000.0)
    assert done[0]["record"] == "2035.00 210.000 2035.00 0.0 1990.00 0.0 1* 1* 0 /" and done[0]["complete"]
    # F9: JFUNC is a real include; the tables are data with the reason they are not an include
    assert "JFUNC\n WATER 26 1* 0.5 0.5 XY /" in open(os.path.join(folder, "eclipse", "JFUNC.inc")).read()
    tables = open(os.path.join(folder, "eclipse", "JTABLES.txt")).read()
    assert "NOT an include" in tables and "relative-permeability" in tables
    # F5: each table starts at its rock type's Swirr (the simulator's connate Sw); later rows invert the model
    jt = out["jFunction"]["tables"][0]
    sw_j = np.array(jt["rows"])
    assert sw_j[0, 0] == 0.05 and jt["swl"] == 0.05 and np.isfinite(sw_j[0, 1]) and sw_j[0, 1] > 1e3 * sw_j[-1, 1]
    np.testing.assert_allclose(0.05 + 0.95 * np.minimum(1, 0.3 * sw_j[1:, 1] ** -0.45), sw_j[1:, 0], rtol=1e-9)  # J(Sw) inverts the model
    assert np.all(np.diff(sw_j[:, 0]) > 0) and np.all(np.diff(sw_j[:, 1]) < 0) and sw_j[-1, 0] == 1.0
    assert out["jFunction"]["tables"][1]["rows"][0][0] == 0.15


def test_export_endpoint_refuses_a_failing_set_unless_forced(tmp_path):
    project = Project("handover")
    grid = box()
    project.grid = grid
    roles = good_set(grid)
    api = make_api(project, tmp_path)
    call(api, "sat_set_contacts", contacts=CM.to_dict())
    d = call(api, "simready_defaults")
    assert d["properties"]["PORO"] == "PORO" and d["properties"]["SWATINIT"] == "SW" and d["properties"]["FIPNUM"] == "FIPNUM"
    assert [r["role"] for r in d["roles"]][:4] == ["PORO", "PERMX", "PERMY", "PERMZ"] and "partial" in d["contactRules"]
    chk = call(api, "simready_check", properties=roles)
    assert chk["status"] == "pass"
    ok = call(api, "simready_export", folder="export", properties=roles, formats=["grdecl"], geometry=False)
    assert ok["verified"] and ok["folder"] == os.path.join(str(tmp_path), "export") and ok["checks"]["status"] == "pass"
    assert sorted(os.listdir(os.path.join(ok["folder"], "eclipse")))[:3] == ["EQLNUM.grdecl", "EQUIL.inc", "FIPNUM.grdecl"]
    assert not os.path.exists(os.path.join(ok["folder"], "roff"))
    sw = grid.props["SW"].values.copy()
    sw[1, 1, 1] = 1.5
    grid.add_property("SW", sw)
    api.invalidate()
    assert "fails the readiness check" in fail(api, "simready_export", folder="export2", properties=roles)
    forced = call(api, "simready_export", folder="export2", properties=roles, force=True, formats=["grdecl"], geometry=False)
    assert forced["checks"]["status"] == "fail" and forced["checks"]["failing"][0]["id"] == "sw-range"
    # undefined values in active cells can never be written
    sw[1, 1, 1] = np.nan
    grid.add_property("SW", sw)
    api.invalidate()
    assert "undefined values in active cells" in fail(api, "simready_export", folder="export3", properties=roles, force=True)
    assert "formats" in fail(api, "simready_export", folder="export4", properties={"PORO": "PORO", "PERMX": "PERMX"},
                             formats=["vtk"], force=True)


def test_exported_includes_parse_as_an_opm_deck(tmp_path):
    """Parse a minimal deck that includes the exported files with the OPM deck parser (when installed)."""
    opm_io = pytest.importorskip("opm.io")
    grid = box()
    roles = good_set(grid)
    out = ex.export_model(grid, CM, roles, str(tmp_path / "deck"), formats=["grdecl"])
    deck = f"""RUNSPEC
TITLE
 LogAtlas export test
DIMENS
 {NX} {NY} {NZ} /
OIL
WATER
METRIC
ENDSCALE
/
EQLDIMS
 1 /
TABDIMS
 1 1 20 20 2 /
START
 1 'JAN' 2026 /
GRID
INCLUDE
 'eclipse/GRID.grdecl' /
INCLUDE
 'eclipse/PORO.grdecl' /
INCLUDE
 'eclipse/PERMX.grdecl' /
INCLUDE
 'eclipse/PERMY.grdecl' /
INCLUDE
 'eclipse/PERMZ.grdecl' /
PROPS
SWOF
 0.2 0.0 1.0 0.5
 1.0 1.0 0.0 0.0 /
PVTW
 300 1.0 4.0E-5 0.5 0 /
PVDO
 100 1.25 1.0
 400 1.20 1.1 /
ROCK
 300 4.0E-5 /
DENSITY
 800 1030 1 /
INCLUDE
 'eclipse/SWATINIT.grdecl' /
INCLUDE
 'eclipse/SWL.grdecl' /
REGIONS
INCLUDE
 'eclipse/EQLNUM.grdecl' /
INCLUDE
 'eclipse/FIPNUM.grdecl' /
SOLUTION
EQUIL
 2000 300 2035.00 0.0 1900 0.0 /
SCHEDULE
END
"""
    path = os.path.join(out["folder"], "TEST.DATA")
    with open(path, "w") as fh:
        fh.write(deck)
    from opm.io.ecl_state import EclipseState
    from opm.io.parser import Parser

    parsed = Parser().parse(path)
    for kw in ("PORO", "PERMX", "PERMZ", "SWATINIT", "SWL", "EQLNUM", "FIPNUM", "ZCORN"):
        assert kw in parsed, kw
    state = EclipseState(parsed)
    poro = np.asarray(state.field_props()["PORO"])
    assert poro.size == int(grid.active.sum())
    np.testing.assert_allclose(np.sort(poro), np.sort(grid.props["PORO"].values[grid.active]), rtol=2e-6)
    assert opm_io is not None
