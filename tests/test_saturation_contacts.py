"""Contacts, fluid columns, regions and their persistence."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from helpers_saturation import CONTACTS, FWL, G, RHO_G, RHO_O, RHO_W, call, fail, make_api, make_project
from logatlas.saturation.contacts import GAS, OIL, WATER, ContactError, ContactModel
from logatlas.saturation.store import SIDECAR_FILENAME, get_setup


def column(cm: ContactModel, z, region=None):
    z = np.atleast_1d(np.asarray(z, dtype=float))
    return cm.column(z, np.zeros(z.size, dtype=int) if region is None else np.asarray(region))


def test_oil_water_column_height_and_pc():
    cm = ContactModel.from_dict(CONTACTS)
    c = column(cm, [FWL - 50.0, FWL, FWL + 10.0])
    np.testing.assert_allclose(c.height, [50.0, 0.0, -10.0])
    np.testing.assert_allclose(c.pc, np.array([50.0, 0.0, -10.0]) * (RHO_W - RHO_O) * G / 1e5)
    assert list(c.phase) == [OIL, WATER, WATER]
    assert list(c.water) == [False, True, True]
    np.testing.assert_allclose(c.sigma_cos, 26.0)


def test_gas_cap_pc_is_continuous_and_steepens_above_the_goc():
    goc = FWL - 30.0
    cm = ContactModel.from_dict({"gasCapSw": "gasWater", "default": {**CONTACTS["default"], "goc": goc}})
    c = column(cm, [goc + 1e-6, goc - 1e-6, goc - 20.0])
    pc_goc = (RHO_W - RHO_O) * G * 30.0 / 1e5
    assert c.pc[0] == pytest.approx(pc_goc, rel=1e-6) and c.pc[1] == pytest.approx(pc_goc, rel=1e-6)
    assert c.pc[2] == pytest.approx(pc_goc + (RHO_W - RHO_G) * G * 20.0 / 1e5, rel=1e-12)
    assert list(c.phase) == [OIL, GAS, GAS]
    np.testing.assert_allclose(c.sigma_cos, [26.0, 50.0, 50.0])
    # the gas-leg Pc equals that of a gas-water column on an equivalent, shallower FWL
    fwl_gw = goc + 30.0 * (RHO_W - RHO_O) / (RHO_W - RHO_G)
    assert c.pc[2] == pytest.approx((RHO_W - RHO_G) * G * (fwl_gw - (goc - 20.0)) / 1e5, rel=1e-12)


def test_eclipse_style_gas_cap_keeps_the_oil_gradient_and_is_the_default():
    goc = FWL - 30.0
    cm = ContactModel.from_dict({"default": {**CONTACTS["default"], "goc": goc}})
    assert cm.gas_cap_sw == "oilWater" and cm.to_dict()["gasCapSw"] == "oilWater"
    c = column(cm, [goc - 20.0])
    assert c.pc[0] == pytest.approx((RHO_W - RHO_O) * G * 50.0 / 1e5) and c.sigma_cos[0] == 26.0
    assert c.phase[0] == GAS  # still gas for volumetrics


def test_gas_water_convention_makes_sw_jump_up_at_the_goc_and_is_flagged():
    """The reviewer's example (F3): J model a = 0.3, b = -0.45, k = 100 mD, phi = 0.2, FWL 2100, GOC 2050."""
    from logatlas.saturation.contacts import gas_cap_notes
    from logatlas.saturation.model import SaturationModel

    fluids = {"fwl": 2100.0, "goc": 2050.0, "rhoWater": 1030.0, "rhoOil": 780.0, "rhoGas": 230.0,
              "sigmaCosOw": 26.0, "sigmaCosGw": 50.0}
    model = SaturationModel.from_dict({"function": "leverett_j", "groups": [
        {"code": 0, "label": "All", "params": {"a": 0.3, "b": -0.45, "swirr": 0.05}}]})
    z = np.array([2050.001, 2049.999, 2040.0])

    def sw(mode):
        cm = ContactModel.from_dict({"gasCapSw": mode, "default": fluids})
        return model.sw(np.zeros(3, dtype=int), column(cm, z), np.full(3, 0.2), np.full(3, 100.0)), cm

    oil, cm_oil = sw("oilWater")
    gas, cm_gas = sw("gasWater")
    # hand calculation: J = 3.14153 Pc sqrt(k/phi) / 26 with Pc = 250 g 50 / 1e5 bar just below the GOC
    j = 1e5 * np.sqrt(9.869233e-16) / 1e-3 * (250.0 * G * 50.0 / 1e5) * np.sqrt(100.0 / 0.2) / 26.0
    assert oil[0] == pytest.approx(0.05 + 0.95 * 0.3 * j ** -0.45, rel=1e-4)
    assert oil[0] == pytest.approx(0.216, abs=5e-4)
    assert oil[1] == pytest.approx(oil[0], abs=1e-5) and oil[2] < oil[1]  # continuous, keeps falling upward
    assert gas[0] == pytest.approx(oil[0], abs=1e-9)
    assert gas[1] == pytest.approx(0.273, abs=1e-3) and gas[1] - gas[0] > 0.05  # jumps UP across the GOC
    assert gas[2] == pytest.approx(0.229, abs=1e-3)
    assert gas_cap_notes(cm_oil, model) == []
    assert any("jumps UP" in n for n in gas_cap_notes(cm_gas, model))
    height = SaturationModel.from_dict({"function": "sw_height", "groups": [
        {"code": 0, "label": "All", "params": {"a": 1.0, "b": -0.5}}]})
    assert any("height above the FWL only" in n for n in gas_cap_notes(cm_oil, height))
    split = SaturationModel.from_dict({"function": "sw_height", "splitByFluid": True, "groups": [
        {"code": 0, "label": "All (oil)", "fluid": "oil", "params": {"a": 1.0, "b": -0.5}},
        {"code": 0, "label": "All (gas)", "fluid": "gas", "params": {"a": 0.8, "b": -0.5}}]})
    assert gas_cap_notes(cm_oil, split) == []


def test_gas_water_system_and_owc_clamp():
    gas = ContactModel.from_dict({"default": {**CONTACTS["default"], "hydrocarbon": "gas"}})
    c = column(gas, [FWL - 10.0])
    assert c.pc[0] == pytest.approx((RHO_W - RHO_G) * G * 10.0 / 1e5) and c.phase[0] == GAS and c.sigma_cos[0] == 50.0
    owc = ContactModel.from_dict({"default": {**CONTACTS["default"], "owc": FWL - 4.0}})
    c = column(owc, [FWL - 5.0, FWL - 3.0])
    assert list(c.water) == [False, True]  # Sw is forced to 1 between OWC and FWL
    np.testing.assert_allclose(c.height, [5.0, 3.0])  # heights still count from the FWL


def test_validation_messages():
    bad = [
        ({"default": {"fwl": 2000, "owc": 2010}}, "deeper than the FWL"),
        ({"default": {"fwl": 2000, "goc": 2005}}, "shallower"),
        ({"default": {"rhoOil": 1100}}, "water > oil > gas"),
        ({"default": {"bo": 0}}, "positive"),
        ({"default": {"fwl": "deep"}}, "must be a number"),
        ({"regionBy": "fault"}, "regionBy"),
        ({"regions": [{"name": "A"}, {"name": "A"}]}, "unique"),
        ({"default": {"hydrocarbon": "tar"}}, "'oil' or 'gas'"),
    ]
    for d, text in bad:
        with pytest.raises(ContactError, match=text):
            ContactModel.from_dict(d)
    with pytest.raises(ContactError, match="free-water level"):
        ContactModel.from_dict({}).require_fwl()


def test_regions_inherit_and_override():
    cm = ContactModel.from_dict({
        "regionBy": "zone",
        "default": {**CONTACTS["default"], "goc": 2050.0},
        "regions": [{"name": "Lower block", "zones": ["Lower"], "fwl": 2110.0, "goc": None, "bo": 1.4}],
    })
    default, lower = cm.resolved()
    assert default.fwl == FWL and default.goc == 2050.0
    assert lower.fwl == 2110.0 and lower.goc is None and lower.bo == 1.4  # explicit null removes the gas cap
    assert lower.rhoOil == RHO_O  # everything else is inherited
    stored = cm.to_dict()
    assert ContactModel.from_dict(stored).to_dict() == stored


def test_sample_regions_by_zone_and_by_well():
    project = make_project(n_wells=3)
    s = project.samples(["SW"])
    by_zone = ContactModel.from_dict({
        "regionBy": "zone", "default": CONTACTS["default"],
        "regions": [{"name": "Lower", "zones": ["Lower"], "fwl": 2110.0}],
    })
    idx = by_zone.sample_regions(project, s)
    assert set(idx[s["ZONE"] == 1]) == {1} and set(idx[s["ZONE"] == 0]) == {0}
    h = by_zone.column(s["TVDSS"].to_numpy(), idx).height
    np.testing.assert_allclose(h, np.where(s["ZONE"] == 1, 2110.0, FWL) - s["TVDSS"])
    by_well = ContactModel.from_dict({
        "default": CONTACTS["default"], "regions": [{"name": "Block B", "wells": ["V2"], "fwl": 2090.0}],
    })
    idx = by_well.sample_regions(project, s)
    assert set(idx[s["WELL"] == "V2"]) == {1} and set(idx[s["WELL"] != "V2"]) == {0}
    assert by_well.check_against(project) == []
    assert "unknown well" in ContactModel.from_dict(
        {"regions": [{"name": "X", "wells": ["nope"]}]}).check_against(project)[0]


def test_cell_regions_by_zone_and_property():
    xtgeo = pytest.importorskip("xtgeo")
    from logatlas.grid.model import GridModel, GridZone

    xg = xtgeo.create_box_grid((3, 2, 4), origin=(0, 0, 2000.0), increment=(100, 100, 10))
    grid = GridModel(xg, zones=[GridZone("Upper", 0, 2, 0), GridZone("Lower", 2, 4, 1)], zone_source="manifest")
    by_zone = ContactModel.from_dict({"regionBy": "zone", "default": CONTACTS["default"],
                                      "regions": [{"name": "L", "zones": ["Lower"], "fwl": 2110.0}]})
    idx = by_zone.cell_regions(grid)
    assert (idx[:, :, :2] == 0).all() and (idx[:, :, 2:] == 1).all()
    seg = np.ones((3, 2, 4))
    seg[2] = 7
    grid.add_property("SEGMENT", seg, discrete=True, codes={1: "West", 7: "East"})
    by_prop = ContactModel.from_dict({"regionBy": "property", "property": "SEGMENT", "default": CONTACTS["default"],
                                      "regions": [{"name": "East", "codes": [7], "fwl": 2095.0}]})
    idx = by_prop.cell_regions(grid)
    assert (idx[2] == 1).all() and (idx[:2] == 0).all()
    # samples take the region of the cell they are in
    project = make_project(n_wells=1)
    project.grid = grid
    s = pd.DataFrame({"WELL": pd.Categorical(["V1", "V1"]), "X": [50.0, 250.0], "Y": [50.0, 50.0],
                      "TVDSS": [2005.0, 2005.0], "ZONE": [0, 0]})
    assert list(by_prop.sample_regions(project, s)) == [0, 1]
    assert by_prop.check_against(project, grid) == []
    missing = ContactModel.from_dict({"regionBy": "property", "property": "NOPE"})
    assert "no property" in missing.check_against(project, grid)[0]


def test_setup_is_saved_beside_the_edits_and_reloaded(tmp_path):
    api = make_api(make_project(n_wells=2), tmp_path)
    first = call(api, "sat_setup")
    assert first["origin"] == "empty" and first["contacts"]["default"]["fwl"] is None and first["model"] is None
    assert {f["id"] for f in first["functions"]} >= {"leverett_j", "cuddy", "skelt_harrison", "brooks_corey", "thomeer"}
    assert first["defaults"]["curves"]["sw"] == "SW" and first["defaults"]["curves"]["permeability"] == "KLOGH"
    assert first["constants"]["jMetric"] == pytest.approx(3.141534, rel=1e-6)
    res = call(api, "sat_set_contacts", contacts={**CONTACTS, "regions": [{"name": "B", "wells": ["V2"], "fwl": 2090}]})
    sidecar = tmp_path / SIDECAR_FILENAME
    assert res["origin"] == "saved" and res["savedTo"] == str(sidecar) and sidecar.is_file()
    assert json.loads(sidecar.read_text())["contacts"]["regions"][0]["fwl"] == 2090
    assert [r["name"] for r in res["regions"]] == ["Default", "B"] and res["regions"][1]["rhoOil"] == RHO_O
    # a new project object on the same folder starts from the saved set-up
    again = make_project(n_wells=2)
    again.path = str(tmp_path)
    setup = get_setup(again)
    assert setup.origin == "saved" and setup.contacts.resolved()[1].fwl == 2090
    # invalid input is refused and changes nothing
    assert "deeper than the FWL" in fail(api, "sat_set_contacts", contacts={"default": {"fwl": 2000, "owc": 2100}})
    assert call(api, "sat_setup")["contacts"]["default"]["fwl"] == FWL


def test_sample_projects_start_from_documented_suggestions():
    from logatlas.samples import get_sample

    for sid, fwl in (("drogon", 1677.0), ("volve", 3200.0)):
        s = get_sample(sid)
        if s is None or not s["available"]:
            pytest.skip("sample data not present")
        from logatlas.io import load_project

        setup = get_setup(load_project(s["path"]))
        if setup.origin == "saved":  # a user has saved their own contacts beside the sample
            continue
        assert setup.origin == "sample" and setup.contacts.resolved()[0].fwl == fwl and setup.notes
