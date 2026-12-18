"""What a simulator initialises from the exported SWATINIT (review findings F1, F5, F8): the
simulator-equivalent volumes, the SWATINIT export modes, the checks that guard the hand-over,
the recognition of a cell-average Sw without metadata, and stale saturation properties.

The simulator rule is written out here independently of logatlas.simready.simulator: OPM honours
SWATINIT at the cell centre where the centre is above the EQUIL water contact (the FWL) and uses
Sw = 1 where it is at or below it (InitStateEquil_impl.hpp, EclMaterialLawManager::applySwatinit)."""

from __future__ import annotations

import os

import numpy as np
import pytest

xtgeo = pytest.importorskip("xtgeo")

from helpers_saturation import call, make_api  # noqa: E402
from logatlas.grid.model import GridModel  # noqa: E402
from logatlas.model import Project  # noqa: E402
from logatlas.saturation.contacts import ContactModel  # noqa: E402
from logatlas.saturation.gridapply import apply_to_grid  # noqa: E402
from logatlas.saturation.model import SaturationModel  # noqa: E402
from logatlas.simready import checks as ck  # noqa: E402
from logatlas.simready import export as ex  # noqa: E402
from logatlas.simready import simulator as sim  # noqa: E402
from logatlas.simready import volumetrics as vol  # noqa: E402

FWL = 2104.0
CM = ContactModel.from_dict({"default": {"fwl": FWL, "rhoWater": 1030, "rhoOil": 780, "sigmaCosOw": 26, "bo": 1.2, "bg": 0.005}})
MODEL = SaturationModel.from_dict({"function": "leverett_j", "rockType": {"by": "all"},
                                   "groups": [{"code": 0, "label": "All", "params": {"a": 0.3, "b": -0.45, "swirr": 0.0}}]})
PHI, PERM = 0.2, 100.0


def column(dz: float) -> GridModel:
    """2 x 2 columns, 80 m from 2030 m in layers of dz, with the cell-average Sw of the J model. With 10 m
    layers the FWL at 2104 m cuts the layer 2100 - 2110 above its centre (2105): that centre is below the FWL."""
    nz = int(80 / dz)
    xg = xtgeo.create_box_grid((2, 2, nz), origin=(0.0, 0.0, 2030.0), increment=(100.0, 100.0, dz))
    g = GridModel(xg, zones=[], zone_source="none", name="col")
    g.add_property("PORO", np.full(g.dims, PHI))
    g.add_property("PERMX", np.full(g.dims, PERM))
    res = apply_to_grid(g, CM, MODEL, "PORO", "PERMX", integration="cell")
    g.add_property("SWC", res["sw"], meta={"method": "saturation-height function", "integration": "cell",
                                           "model": MODEL.to_dict(), "contacts": CM.to_dict(), "porosity": "PORO",
                                           "permeability": "PERMX", "rockTypeProperty": None})
    return g


def opm_hcpv(g: GridModel, swatinit: np.ndarray) -> float:
    """Hand-written block-centre initialisation: whole-cell PV x (1 - SWATINIT) where the centre is above the FWL."""
    z = g.Z.mean(axis=-1)
    pv = 100.0 * 100.0 * (g.Z[..., 4:].mean(-1) - g.Z[..., :4].mean(-1)) * PHI
    return float(np.sum(np.where(z < FWL, pv * (1 - swatinit), 0.0)))


def test_simulator_equivalent_volumes_reproduce_the_review_box():
    """F1 (reviewer's c11 table): cell-average SWATINIT loses 1.68 % at 10 m layers, centre Sw 1.35 %."""
    for dz, expect_avg, expect_centre in ((1.0, 0.0, 0.0003), (5.0, 0.0, -0.0020), (10.0, -0.0168, -0.0135)):
        g = column(dz)
        v = vol.volumetrics(g, CM, "PORO", sw="SWC", group_by=[])
        t = v["totals"]
        assert v["swKind"] == "cellAverage" and v["swKindBasis"] == "provenance"
        assert t["hcpvSimulator"] == pytest.approx(opm_hcpv(g, g.prop("SWC").values), rel=1e-6)
        assert t["hcpvSimulator"] / t["hcpv"] - 1 == pytest.approx(expect_avg, abs=6e-4)
        assert v["simulator"]["total"]["hcpvTool"] == pytest.approx(t["hcpv"])
        assert v["simulator"]["byRegion"][0]["region"] == "Default"
        if dz == 10.0:
            assert v["simulator"]["total"]["nCellsIgnored"] == 4  # layer 2100 - 2110: centre 2105 below the FWL
            assert any("swatinitMode 'conserve'" in n for n in v["notes"])
        pv = sim.pore_volumes(g, g.prop("PORO").values)
        centre = sim.swatinit_for_export(g, CM, "SWC", "PORO", None, "centre")
        assert opm_hcpv(g, centre["values"]) / t["hcpv"] - 1 == pytest.approx(expect_centre, abs=6e-4)
        conserve = sim.swatinit_for_export(g, CM, "SWC", "PORO", None, "conserve")
        # the default export mode: the simulator holds exactly the tool's hydrocarbon volume
        assert opm_hcpv(g, conserve["values"]) == pytest.approx(t["hcpv"], rel=1e-6)
        assert sim.simulator_volumes(g, CM, pv, conserve["values"])["hcpv"].sum() == pytest.approx(t["hcpv"], rel=1e-6)
        if dz == 10.0:
            assert conserve["nDonors"] == 4 and conserve["nAdjusted"] == 4 and conserve["hcpvLost"] == 0
            k = 7  # 2100 - 2110 donor; 2090 - 2100 receives
            assert (conserve["values"][:, :, k] == 1.0).all() and (conserve["values"][:, :, k - 1] < g.prop("SWC").values[:, :, k - 1]).all()


def test_checks_flag_hydrocarbon_the_simulator_drops_and_cannot_pass_it():
    g = column(10.0)
    roles = {"PORO": "PORO", "PERMX": "PERMX", "SWATINIT": "SWC"}

    def item(r, id_):
        return next(i for i in r["items"] if i["id"] == id_)

    as_is = ck.run_checks(g, CM, roles, swatinit_mode="cellAverage")
    hc = item(as_is, "hc-below-fwl")
    assert hc["status"] == "fail" and hc["n"] == 4 and hc["value"]["nCutCentreBelow"] == 4 and hc["value"]["nWhollyBelow"] == 0
    assert hc["value"]["shareOfHcpv"] == pytest.approx(0.0168, abs=6e-4)
    simi = item(as_is, "simulator-hcpv")
    assert simi["status"] == "warn" and simi["value"]["total"]["relative"] == pytest.approx(-0.0168, abs=6e-4)
    conserve = ck.run_checks(g, CM, roles)  # default mode
    assert item(conserve, "hc-below-fwl")["status"] == "info"  # never 'pass' while such cells exist
    assert item(conserve, "simulator-hcpv")["status"] == "pass"
    assert item(conserve, "simulator-hcpv")["value"]["total"]["relative"] == pytest.approx(0.0, abs=1e-9)
    assert item(conserve, "swatinit-export")["value"]["nAdjusted"] == 4
    assert item(conserve, "swatinit-provenance")["value"] == {"kind": "cellAverage", "basis": "provenance", "stale": []}
    # a centre-evaluated SWATINIT has no hydrocarbon below the FWL at the centre: nothing to flag there
    assert item(ck.run_checks(g, CM, roles, swatinit_mode="centre"), "hc-below-fwl")["status"] == "info"


def test_swatinit_below_the_j_table_connate_saturation_is_caught():
    """F5: without an SWL array the first Sw of the exported J table is the connate saturation."""
    g = column(10.0)
    model = SaturationModel.from_dict({"function": "leverett_j", "groups": [
        {"code": 0, "label": "All", "params": {"a": 0.3, "b": -0.45, "swirr": 0.12}}]})
    sw = g.prop("SWC").values.copy()
    sw[0, 0, 0] = 0.05  # below Swirr
    g.add_property("SWX", sw)
    r = ck.run_checks(g, CM, {"PORO": "PORO", "PERMX": "PERMX", "SWATINIT": "SWX"}, saturation_model=model)
    it = next(i for i in r["items"] if i["id"] == "sw-below-table-swl")
    assert it["status"] == "fail" and it["n"] == 1
    assert it["value"]["hcpvRemoved"] == pytest.approx(100 * 100 * 10 * PHI * 0.07, rel=1e-5)
    assert np.nanmin(sim.table_swl(g, model)) == 0.12


def test_cell_average_is_recognised_without_metadata_and_stale_properties_are_flagged(tmp_path):
    """F8: a copy of a cell-average Sw (metadata lost) is still read as one; a contact change marks it stale."""
    g = column(10.0)
    g.add_property("SWCOPY", g.prop("SWC").values.copy())
    p = sim.sw_provenance(g, "SWCOPY", CM)
    assert p["kind"] == "cellAverage" and p["basis"] == "data"
    assert vol.volumetrics(g, CM, "PORO", sw="SWCOPY")["totals"]["hcpv"] == pytest.approx(
        vol.volumetrics(g, CM, "PORO", sw="SWC")["totals"]["hcpv"], rel=1e-6)
    # a centre-evaluated Sw (1 at every centre below the FWL) is not mistaken for one
    g.add_property("SWCTR", apply_to_grid(g, CM, MODEL, "PORO", "PERMX", integration="centre")["sw"])
    assert sim.sw_provenance(g, "SWCTR", CM)["kind"] == "aboveContact"
    # stale: the FWL moved after the Sw was made
    project = Project("stale")
    project.grid = g
    api = make_api(project, tmp_path)
    call(api, "sat_set_model", model=MODEL.to_dict())
    setup = call(api, "sat_set_contacts", contacts=CM.to_dict())
    assert {s["name"]: s["stale"] for s in setup["gridSaturation"]}["SWC"] is False
    moved = {**CM.to_dict(), "default": {**CM.to_dict()["default"], "fwl": 2110.0}}
    setup = call(api, "sat_set_contacts", contacts=moved)
    state = {s["name"]: s for s in setup["gridSaturation"]}["SWC"]
    assert state["stale"] and "contacts" in state["reasons"][0] and g.prop("SWC").meta["stale"]
    chk = call(api, "simready_check", properties={"PORO": "PORO", "PERMX": "PERMX", "SWATINIT": "SWC"})
    prov = next(i for i in chk["items"] if i["id"] == "swatinit-provenance")
    assert prov["status"] == "warn" and prov["value"]["stale"]
    # a volume-factor change does not make Sw stale
    call(api, "sat_set_contacts", contacts={**moved, "default": {**moved["default"], "bo": 1.5}})
    back = call(api, "sat_set_contacts", contacts=CM.to_dict())
    assert {s["name"]: s["stale"] for s in back["gridSaturation"]}["SWC"] is False and "stale" not in g.prop("SWC").meta


def test_live_volumes_from_the_model_and_export_texts(tmp_path):
    """The view's live loop (volumes straight from model + contacts) and the export returning its texts."""
    g = column(10.0)
    project = Project("live")
    project.grid = g
    api = make_api(project, tmp_path)
    stored = call(api, "simready_volumetrics", porosity="PORO", sw="SWC", groupBy=[], contacts=CM.to_dict())
    live = call(api, "simready_volumetrics", porosity="PORO", groupBy=[], contacts=CM.to_dict(),
                swModel={"model": MODEL.to_dict(), "permeability": "PERMX"})
    assert live["totals"]["hcpv"] == pytest.approx(stored["totals"]["hcpv"], rel=1e-6)
    assert live["properties"]["sw"] == "(saturation-height model)" and "__live_sw__" not in g.props
    deeper = call(api, "simready_volumetrics", porosity="PORO", groupBy=[],
                  contacts={**CM.to_dict(), "default": {**CM.to_dict()["default"], "fwl": 2108.0}},
                  swModel={"model": MODEL.to_dict(), "permeability": "PERMX"})
    assert deeper["totals"]["hcpv"] > live["totals"]["hcpv"]
    call(api, "sat_set_contacts", contacts=CM.to_dict())
    out = call(api, "simready_export", folder="x", properties={"PORO": "PORO", "PERMX": "PERMX", "SWATINIT": "SWC"},
               formats=["grdecl"], geometry=False, equilDatum={"depth": 2050.0, "pressure": 200.0})
    assert out["indexText"] == open(out["index"]).read() and "ENDSCALE" in out["indexText"]
    assert "EQUIL\n 2050.00 200.000 2104.00 0.0 2020.00 0.0 1* 1* 0 /" in out["texts"]["eclipse/EQUIL.inc"]
    assert out["equil"][0]["complete"] and out["swatinit"]["mode"] == "conserve"
    assert out["swatinit"]["simulator"]["total"]["relative"] == pytest.approx(0.0, abs=1e-9)
    written = ex.read_grdecl(os.path.join(out["folder"], "eclipse", "SWATINIT.grdecl"), "SWATINIT").reshape(g.dims, order="F")
    assert opm_hcpv(g, written) == pytest.approx(stored["totals"]["hcpv"], rel=1e-6)
