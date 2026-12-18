"""The live model chain: graph logic (states, ordering, fingerprints), recording and
re-running recipes through the real endpoints, persistence and rebuild, realisation
sets, imported stand-ins, the data filter as an input, and the size and sign of an
upstream change at the volumes on a synthetic box model."""

from __future__ import annotations

import json

import numpy as np
import pytest

xtgeo = pytest.importorskip("xtgeo")

from logatlas.model import Exclusion  # noqa: E402
from logatlas.simready.geometry import bulk_volumes, fraction_above  # noqa: E402
from logatlas.workflow import graph as g  # noqa: E402
from logatlas.workflow.chain import array_fp, chain_properties  # noqa: E402
from logatlas.workflow.store import SIDECAR_FILENAME  # noqa: E402

from helpers_modeling import VARIO, make_case, params  # noqa: E402

FWL = 1707.0  # the box spans 1700 - 1712 m TVDSS: a 7 m oil column above the FWL
CONTACTS = {"regionBy": "all", "default": {"fwl": FWL, "rhoWater": 1030.0, "rhoOil": 780.0, "bo": 1.25}}
# a height function: Sw does not depend on porosity, so HCPV scales with the pore volume
SW_MODEL = {"function": "sw_height", "rockType": {"by": "all"},
            "groups": [{"code": 0, "label": "All", "params": {"a": 0.45, "b": -0.5, "swirr": 0.1}}]}


# ===================================================================== pure graph logic
class FakeProbe:
    """Inputs and outputs by name; ``values`` maps a property name to its current fingerprint."""

    def __init__(self, values: dict[str, str | None]):
        self.values = values

    def input_fp(self, inp, call):
        return self.values.get(inp.name)

    def output_fp(self, name):
        return self.values.get(name)

    def recipe_fp(self, call):
        return g.fingerprint(call.params)

    def describe(self, inp, call, producer):
        return f"{inp.name} changed"


def node(nid, stage, inputs=(), ran=True, probe_values=None, error=None):
    call = g.Call("", "m", {"x": nid}, [g.Input("property", i) for i in inputs])
    if ran:
        call.ran = {"recipe": g.fingerprint(call.params), "inputs": {f"property:{i}": (probe_values or {}).get(i) for i in inputs}}
    call.error = error
    n = g.Node(nid, stage, "m", [nid], {"": call})
    n.output_fp = {nid: (probe_values or {}).get(nid)}
    return n


def test_order_is_topological_with_stage_ties():
    vals = {k: k for k in ("F", "P", "K", "N", "S", "V", "IMP")}
    nodes = [node("V", "volumes", ["P", "N", "S"], probe_values=vals), node("S", "sw", ["P", "K"], probe_values=vals),
             node("K", "permeability", ["F", "P"], probe_values=vals), node("N", "ntg", ["F"], probe_values=vals),
             node("P", "porosity", ["F", "IMP"], probe_values=vals), node("F", "facies", probe_values=vals)]
    assert [n.id for n in g.order(nodes)] == ["F", "P", "K", "N", "S", "V"]
    assert g.descendants(nodes, "P") == {"P", "K", "S", "V"}
    assert g.ancestors(nodes, "S") == {"S", "P", "K", "F"}
    states = g.evaluate(nodes, FakeProbe(vals))
    assert all(s.state == "current" for s in states.values())
    assert states["K"].upstream == ["F", "P"] and set(states["P"].downstream) == {"K", "S", "V"}


def test_states_reasons_and_propagation():
    vals = {"F": "f", "P": "p", "K": "k", "IMP": "i"}
    nodes = [node("F", "facies", probe_values=vals), node("P", "porosity", ["F", "IMP"], probe_values=vals),
             node("K", "permeability", ["P"], probe_values=vals)]
    probe = FakeProbe(dict(vals))
    probe.values["IMP"] = "i2"  # an imported stand-in changed
    st = g.evaluate(nodes, probe)
    assert st["F"].state == "current"
    assert st["P"].state == "stale" and st["P"].reasons == ["IMP changed"]
    assert st["K"].state == "stale" and st["K"].reasons == ["waits for P (out of date)"]
    # an output that is not in the grid any more (a reopened project)
    probe = FakeProbe({**vals, "F": None})
    st = g.evaluate(nodes, probe)
    assert st["F"].state == "stale" and "not in the grid" in st["F"].reasons[0]
    assert st["P"].state == "stale"  # its input F is missing, and it waits for F
    # an output changed outside the chain
    st = g.evaluate(nodes, FakeProbe({**vals, "K": "k-edited"}))
    assert st["K"].state == "stale" and st["K"].reasons == ["K was changed outside the model chain"]
    # failed and never run
    nodes[1].calls[""].error = "boom"
    nodes[2].calls[""].ran = None
    st = g.evaluate(nodes, FakeProbe(vals))
    assert st["P"].state == "failed" and st["P"].reasons[0] == "the last re-run failed: boom"
    assert st["K"].state == "never"
    # an edited recipe
    nodes[1].calls[""].error = None
    nodes[1].calls[""].params = {"x": "P", "range": 2}
    assert g.evaluate(nodes, FakeProbe(vals))["P"].reasons == ["its parameters were edited after it ran"]


def test_nodes_round_trip_through_json():
    n = node("P", "porosity", ["F"], probe_values={"F": "f", "P": "p"})
    n.headline, n.set = {"mean": 0.2}, None
    back = g.Node.from_dict(json.loads(json.dumps(n.to_dict())))
    assert back.to_dict() == n.to_dict()


def test_array_fingerprints_follow_content_and_scope():
    a = np.arange(24, dtype=np.float32).reshape(2, 3, 4)
    b = a.copy()
    assert array_fp(a) == array_fp(b)
    b[0, 0, 3] = -1
    assert array_fp(a) != array_fp(b)
    assert array_fp(a, (0, 3)) == array_fp(b, (0, 3))  # the change is outside layers 0-2
    nan = np.full((2, 2, 2), np.nan, dtype=np.float32)
    assert array_fp(nan) == array_fp(nan.copy())


# ===================================================================== the chain on a box model
def _new_case(tmp_path):
    api, project, model, truth = make_case()
    project.path = str(tmp_path)
    return api, project, model


def build_chain(api, phi_mean=0.15, phi_range=600.0):
    """facies -> porosity per facies -> permeability co-simulated -> N/G -> Sw -> volumes, zone Upper."""
    api.invoke("sat_set_contacts", contacts=CONTACTS)
    api.invoke("sat_set_model", model=SW_MODEL)
    api.invoke("modeling_run", params=params("FAC", seed=2), name="FAC_M")
    api.invoke("modeling_run", params=phi_params(phi_mean, phi_range), name="PHI_M")
    api.invoke("modeling_run", params=params("PERM", transform={"log": True}, perFacies={"property": "FAC_M"},
                                             secondary={"property": "PHI_M", "correlation": 0.8}, seed=2), name="PERM_M")
    api.invoke("modeling_net_to_gross", facies="FAC_M", netCodes=[1], name="NTG_M")
    api.invoke("sat_grid_apply", name="SW_M", porosity="PHI_M", permeability="PERM_M")
    r = api.invoke("workflow_set_volumes", params={"porosity": "PHI_M", "ntg": "NTG_M", "sw": "SW_M", "groupBy": ["zone"]})
    assert r["changed"]
    return r["volumes"]


def phi_params(mean, major, **kw):
    v = {**VARIO, "majorRange": major, "minorRange": min(major, VARIO["minorRange"])}
    return params("PHI", perFacies={"property": "FAC_M"}, scaleUp={"biasCurve": "FAC"}, seed=2, variogram=v,
                  transform={"distribution": {"source": "normal", "mean": mean, "std": 0.03}}, **kw)


def states(api, **kw) -> dict[str, str]:
    return {n["id"]: n["state"] for n in api.invoke("workflow_status", **kw)["nodes"]}


def test_the_chain_is_recorded_in_order_and_current(tmp_path):
    api, project, model = _new_case(tmp_path)
    vol = build_chain(api)
    st = api.invoke("workflow_status")
    assert [n["id"] for n in st["nodes"]] == ["FAC_M", "PHI_M", "PERM_M", "NTG_M", "SW_M", "volumes"]
    assert [n["stage"] for n in st["nodes"]] == ["facies", "porosity", "permeability", "ntg", "sw", "volumes"]
    assert all(n["state"] == "current" for n in st["nodes"]) and st["counts"]["current"] == 6
    # defining the same volumes again is a no-op while they are current
    same = api.invoke("workflow_set_volumes", params={"porosity": "PHI_M", "ntg": "NTG_M", "sw": "SW_M", "groupBy": ["zone"],
                                                       "contacts": CONTACTS})
    assert same == {"changed": False, "volumes": None}
    by = {n["id"]: n for n in st["nodes"]}
    assert by["PERM_M"]["upstream"] == ["FAC_M", "PHI_M"] and set(by["PHI_M"]["downstream"]) == {"PERM_M", "SW_M", "volumes"}
    assert by["SW_M"]["upstream"] == ["PHI_M", "PERM_M"] and by["volumes"]["upstream"] == ["PHI_M", "NTG_M", "SW_M"]
    # recipes are the exact endpoint parameters; the Sw recipe is explicit about its inputs and refers to the saved set-up
    sw_call = by["SW_M"]["calls"][0]
    assert sw_call["method"] == "sat_grid_apply" and sw_call["params"]["porosity"] == "PHI_M"
    assert "contacts" not in sw_call["params"] and "model" not in sw_call["params"]
    assert by["PHI_M"]["calls"][0]["key"] == "Upper" and by["PHI_M"]["calls"][0]["params"]["params"]["seed"] == 2
    # headline numbers
    assert by["PHI_M"]["headline"]["zones"][0]["zone"] == "Upper" and by["volumes"]["headline"]["stoiip"] == pytest.approx(vol["totals"]["stoiip"])
    assert vol["totals"]["stoiip"] > 0
    assert (tmp_path / SIDECAR_FILENAME).is_file()


def test_an_upstream_change_reaches_the_volumes_with_the_right_sign_and_size(tmp_path):
    api, project, model = _new_case(tmp_path)
    build_chain(api, phi_mean=0.15)
    before = {n: model.props[n].values.copy() for n in ("FAC_M", "PHI_M", "PERM_M", "NTG_M", "SW_M")}
    vol0 = api.invoke("workflow_status")["nodes"][-1]["headline"]
    # go back to porosity: a longer major range and a higher target mean, run it
    api.invoke("modeling_run", params=phi_params(0.20, 900.0), name="PHI_M")
    s = states(api)
    assert s == {"FAC_M": "current", "PHI_M": "current", "PERM_M": "stale", "NTG_M": "current", "SW_M": "stale", "volumes": "stale"}
    reasons = {n["id"]: n["reasons"] for n in api.invoke("workflow_status")["nodes"]}
    assert "PHI_M changed (porosity was re-run)" in reasons["PERM_M"] and "waits for PERM_M (out of date)" in reasons["SW_M"]
    up = api.invoke("workflow_update", **{"from": "PHI_M"})
    assert [r["id"] for r in up["ran"]] == ["PERM_M", "SW_M", "volumes"] and all(r["ok"] for r in up["ran"])
    assert set(up["untouched"]) == {"FAC_M", "PHI_M", "NTG_M"} and up["skipped"] == []
    assert all(n["state"] == "current" for n in up["nodes"])
    # what did not depend on porosity is bit-identical; permeability (co-simulated) changed
    np.testing.assert_array_equal(model.props["FAC_M"].values, before["FAC_M"])
    np.testing.assert_array_equal(model.props["NTG_M"].values, before["NTG_M"])
    assert not np.array_equal(model.props["PERM_M"].values, before["PERM_M"], equal_nan=True)
    # the expected size: with a height function Sw is unchanged, so PV and HCPV scale with the
    # bulk x N/G x porosity above the contact, computed here directly from the properties
    np.testing.assert_allclose(model.props["SW_M"].values, before["SW_M"], equal_nan=True)
    w = bulk_volumes(model) * fraction_above(model, FWL) * np.nan_to_num(model.props["NTG_M"].values)
    hc = w * (1 - np.nan_to_num(model.props["SW_M"].values, nan=1.0))
    expected_pv = np.nansum(w * model.props["PHI_M"].values) / np.nansum(w * before["PHI_M"])
    expected_hc = np.nansum(hc * model.props["PHI_M"].values) / np.nansum(hc * before["PHI_M"])
    vol = next(r for r in up["ran"] if r["id"] == "volumes")
    assert vol["before"]["stoiip"] == pytest.approx(vol0["stoiip"])
    assert vol["after"]["pv"] / vol["before"]["pv"] == pytest.approx(expected_pv, rel=1e-4)
    assert vol["after"]["stoiip"] / vol["before"]["stoiip"] == pytest.approx(expected_hc, rel=1e-4)
    assert expected_hc > 1.15  # target mean 0.15 -> 0.20 in the net facies: about +33 % (truncation aside)
    vnode = next(n for n in up["nodes"] if n["id"] == "volumes")
    assert vnode["previous"]["stoiip"] == pytest.approx(vol0["stoiip"]) and vnode["headline"]["stoiip"] > vol0["stoiip"]


def test_rerun_uses_the_same_seeds_and_reopening_rebuilds_the_model(tmp_path):
    api, project, model = _new_case(tmp_path)
    vol = build_chain(api)
    saved = {n: p.values.copy() for n, p in model.props.items() if p.origin == "computed"}
    # reopen: a new project object for the same folder; computed properties are gone, the recipes are not
    api2, project2, model2 = _new_case(tmp_path)
    assert not any(p.origin == "computed" for p in model2.props.values())
    st = api2.invoke("workflow_status")
    assert st["origin"] == "saved" and len(st["nodes"]) == 6
    assert all(n["state"] == "stale" for n in st["nodes"])
    assert "not in the grid" in st["nodes"][0]["reasons"][0] and st["nodes"][0]["missing"] == ["FAC_M"]
    # rebuild = re-run everything in order (contacts and model come back from their own sidecar)
    up = api2.invoke("workflow_update", rebuild=True)
    # the volumes need no re-run: the rebuilt properties are bit-identical to those they were computed from
    assert [r["id"] for r in up["ran"]] == ["FAC_M", "PHI_M", "PERM_M", "NTG_M", "SW_M"]
    assert all(r["ok"] for r in up["ran"]) and all(n["state"] == "current" for n in up["nodes"])
    for name, values in saved.items():  # same seeds and recipes: the same model
        np.testing.assert_allclose(model2.props[name].values, values, rtol=1e-6, atol=1e-6, equal_nan=True, err_msg=name)
    v2 = next(n for n in up["nodes"] if n["id"] == "volumes")["headline"]
    assert v2["stoiip"] == pytest.approx(vol["totals"]["stoiip"], rel=1e-6)


def test_the_data_filter_is_an_input(tmp_path):
    api, project, model = _new_case(tmp_path)
    build_chain(api)
    flt = {"cutoffs": [{"curve": "INCL", "max": 45}], "zones": ["Lower"]}  # the zone selection does not apply
    st = api.invoke("workflow_status", filter=flt)
    by = {n["id"]: n for n in st["nodes"]}
    assert by["FAC_M"]["state"] == "stale" and by["FAC_M"]["reasons"] == ["the data filter changed (no filter -> INCL <= 45)"]
    assert all(n["state"] == "stale" for n in st["nodes"])  # the scale-up changed, so everything downstream did
    assert states(api) == {k: "current" for k in by}  # without a filter the recipes' own are kept
    up = api.invoke("workflow_update", filter=flt)
    assert len(up["ran"]) == 6 and all(n["state"] == "current" for n in up["nodes"])
    rec = {n["id"]: n for n in up["nodes"]}["PHI_M"]["calls"][0]["params"]["params"]["filter"]
    assert rec == {"cutoffs": [{"curve": "INCL", "max": 45}]}  # the recipe now carries the new filter
    assert states(api, filter=flt) == {k: "current" for k in by}
    # the horizontal well is gone from the conditioning data: the facies model is a different one
    fac = api.invoke("modeling_data", params={**params("FAC", seed=2), "filter": rec})
    used = {w["well"] for w in fac["blocked"]["wells"]}
    assert "H1" not in used and "H1" in {w["well"] for w in api.invoke("modeling_data", params=params("FAC", seed=2))["blocked"]["wells"]}


def test_manual_exclusions_make_the_modelling_steps_stale(tmp_path):
    api, project, model = _new_case(tmp_path)
    build_chain(api)
    project.exclusions.append(Exclusion("V1", 0.0, 5000.0, "test"))
    s = states(api)
    assert s["FAC_M"] == "stale" and s["volumes"] == "stale"
    r = {n["id"]: n["reasons"] for n in api.invoke("workflow_status")["nodes"]}["PHI_M"]
    assert "manual exclusions or position-uncertainty settings changed" in r


def test_an_imported_property_can_stand_in_for_a_step(tmp_path):
    api, project, model = _new_case(tmp_path)
    api.invoke("sat_set_contacts", contacts=CONTACTS)
    api.invoke("sat_set_model", model=SW_MODEL)
    # porosity is the imported TRUE_PHI (a file property), not modelled here
    api.invoke("sat_grid_apply", name="SW_M", porosity="TRUE_PHI")
    v0 = api.invoke("workflow_set_volumes", params={"porosity": "TRUE_PHI", "sw": "SW_M"})["volumes"]["totals"]
    st = api.invoke("workflow_status")
    assert [n["id"] for n in st["nodes"]] == ["SW_M", "volumes"] and all(n["state"] == "current" for n in st["nodes"])
    assert st["nodes"][0]["upstream"] == []  # an imported input is not a chain step
    # the file property is replaced (re-imported with other values)
    model.props["TRUE_PHI"].values = (model.props["TRUE_PHI"].values * 1.1).astype(np.float32)
    st = api.invoke("workflow_status")
    assert st["nodes"][0]["reasons"] == ["TRUE_PHI changed (not made by the chain)"]
    assert st["nodes"][1]["state"] == "stale"
    up = api.invoke("workflow_update")
    v1 = next(r for r in up["ran"] if r["id"] == "volumes")["after"]
    assert v1["pv"] / v0["pv"] == pytest.approx(1.1, rel=1e-4) and v1["stoiip"] / v0["stoiip"] == pytest.approx(1.1, rel=1e-4)


def test_saved_contacts_are_an_input_and_a_draft_becomes_a_reference_when_saved(tmp_path):
    api, project, model = _new_case(tmp_path)
    vol0 = build_chain(api)["totals"]
    deeper = json.loads(json.dumps(CONTACTS))
    deeper["default"]["fwl"] = FWL + 2.0
    api.invoke("sat_set_contacts", contacts=deeper)
    st = {n["id"]: n for n in api.invoke("workflow_status")["nodes"]}
    assert st["SW_M"]["reasons"] == ["the saved fluid contacts or fluid properties changed"]
    assert st["volumes"]["state"] == "stale" and st["PHI_M"]["state"] == "current"
    up = api.invoke("workflow_update")
    assert [r["id"] for r in up["ran"]] == ["SW_M", "volumes"]
    vol1 = up["ran"][-1]["after"]
    assert vol1["grv"] > vol0["grv"] and vol1["stoiip"] > vol0["stoiip"]  # a deeper FWL: more rock above it, more oil
    # a working (unsaved) set-up is embedded in the recipe ...
    draft = json.loads(json.dumps(deeper))
    draft["default"]["fwl"] = FWL + 3.0
    api.invoke("sat_grid_apply", name="SW_M", porosity="PHI_M", permeability="PERM_M", contacts=draft)
    sw = {n["id"]: n for n in api.invoke("workflow_status")["nodes"]}["SW_M"]
    assert sw["calls"][0]["params"]["contacts"]["default"]["fwl"] == FWL + 3.0 and sw["state"] == "current"
    assert any(n.startswith("made with unsaved contacts") for n in sw["notes"])
    # ... and becomes a reference to the saved set-up once it is saved: still current
    api.invoke("sat_set_contacts", contacts=draft)
    sw = {n["id"]: n for n in api.invoke("workflow_status")["nodes"]}["SW_M"]
    assert "contacts" not in sw["calls"][0]["params"] and sw["state"] == "current"
    assert not any(n.startswith("made with") for n in sw["notes"])


def test_realisation_sets_flow_through_to_the_volume_spread(tmp_path):
    api, project, model = _new_case(tmp_path)
    build_chain(api)
    api.invoke("modeling_realizations", params=phi_params(0.15, 600.0), name="PHISET", n=4, keep=4)
    api.invoke("modeling_realizations", params=params("PERM", transform={"log": True}, perFacies={"property": "FAC_M"},
                                                      secondary={"property": "PHISET", "correlation": 0.8}, seed=2),
               name="PERMSET", n=4, keep=4)
    r = api.invoke("workflow_set_volumes", params={"porosity": "PHI_M", "ntg": "NTG_M", "sw": "SW_M", "realisationSet": "PHISET"})
    real = r["volumes"]["realisations"]
    assert real["set"] == "PHISET" and len(real["cases"]) == 4 and real["swFromModel"] and real["permeabilitySet"] == "PERMSET"
    assert real["varied"] == ["porosity", "permeability", "sw"]
    assert [c["properties"]["porosity"] for c in real["cases"]] == [f"PHISET_r00{i}" for i in range(1, 5)]
    assert [c["properties"]["permeability"] for c in real["cases"]] == [f"PERMSET_r00{i}" for i in range(1, 5)]
    st = real["statistics"]["stoiip"]
    assert st["n"] == 4 and st["std"] > 0 and st["p10"] <= st["p50"] <= st["p90"]
    nodes = {n["id"]: n for n in api.invoke("workflow_status")["nodes"]}
    assert nodes["PHISET"]["set"] == "PHISET" and "PHISET_r004" in nodes["PHISET"]["outputs"]
    assert nodes["PERMSET"]["upstream"] == ["FAC_M", "PHISET"] and "PHISET" in nodes["volumes"]["upstream"]
    assert nodes["volumes"]["headline"]["realisations"]["n"] == 4
    # the set is re-made with a higher mean: its dependants (the perm set, the spread) follow
    api.invoke("modeling_realizations", params=phi_params(0.20, 600.0), name="PHISET", n=4, keep=4)
    s = states(api)
    assert s["PERMSET"] == "stale" and s["volumes"] == "stale" and s["PERM_M"] == "current"
    up = api.invoke("workflow_update", **{"from": "PHISET"})
    assert [x["id"] for x in up["ran"]] == ["PERMSET", "volumes"]
    after = up["ran"][-1]["after"]["realisations"]["statistics"]["stoiip"]
    assert after["mean"] > st["mean"] * 1.1


def test_failures_are_reported_and_block_what_depends_on_them(tmp_path):
    api, project, model = _new_case(tmp_path)
    build_chain(api)
    # the facies recipe can no longer run (its curve was dropped from the project)
    api.invoke("modeling_run", params=phi_params(0.17, 600.0), name="PHI_M")
    fac_call = {n["id"]: n for n in api.invoke("workflow_status")["nodes"]}["PERM_M"]
    assert fac_call["state"] == "stale"
    project.curves.pop("PERM")
    up = api.invoke("workflow_update")
    ran = {r["id"]: r for r in up["ran"]}
    assert not ran["PERM_M"]["ok"] and "PERM" in ran["PERM_M"]["error"]
    assert {s["id"] for s in up["skipped"]} == {"SW_M", "volumes"}
    by = {n["id"]: n for n in up["nodes"]}
    assert by["PERM_M"]["state"] == "failed" and by["PERM_M"]["reasons"][0].startswith("the last re-run failed")
    assert by["SW_M"]["state"] == "stale" and "waits for PERM_M (failed)" in by["SW_M"]["reasons"]


def test_rename_and_remove_follow_the_properties(tmp_path):
    api, project, model = _new_case(tmp_path)
    build_chain(api)
    api.invoke("modeling_rename", name="PHI_M", newName="PHI_X")
    by = {n["id"]: n for n in api.invoke("workflow_status")["nodes"]}
    assert "PHI_M" not in by and by["PHI_X"]["outputs"] == ["PHI_X"]
    assert by["PERM_M"]["calls"][0]["params"]["params"]["secondary"]["property"] == "PHI_X"
    assert by["SW_M"]["calls"][0]["params"]["porosity"] == "PHI_X" and by["volumes"]["calls"][0]["params"]["porosity"] == "PHI_X"
    assert all(n["state"] == "current" for n in by.values())  # a rename changes no number
    api.invoke("modeling_remove", name="NTG_M")
    by = {n["id"]: n for n in api.invoke("workflow_status")["nodes"]}
    assert "NTG_M" not in by and by["volumes"]["reasons"] == ["its input NTG_M is missing"]
    api.invoke("workflow_forget", id="volumes")
    assert "volumes" not in states(api)


def test_update_downstream_setting_is_kept_with_the_recipes(tmp_path):
    api, project, model = _new_case(tmp_path)
    build_chain(api)
    api.invoke("workflow_settings", autoUpdate=False)
    api2, _, _ = _new_case(tmp_path)
    assert api2.invoke("workflow_status")["autoUpdate"] is False


def test_endpoints_over_the_json_boundary(tmp_path):
    api, project, model = _new_case(tmp_path)
    build_chain(api)
    env = json.loads(api.call("workflow_status", json.dumps({"filter": {}})))
    assert env["ok"] and env["result"]["filterChecked"]
    env = json.loads(api.call("workflow_update", json.dumps({"from": "nope"})))
    assert not env["ok"] and env["error"]["kind"] == "user" and "no step 'nope'" in env["error"]["message"]
    env = json.loads(api.call("workflow_update", json.dumps({"ids": ["SW_M"]})))
    assert env["ok"] and env["result"]["ran"] == []  # already current: nothing to do


def test_what_if_predicts_the_stored_run_without_changing_anything(tmp_path):
    api, project, model = _new_case(tmp_path)
    build_chain(api, phi_mean=0.15)
    before = {n: p.values.copy() for n, p in model.props.items()}
    sidecar = (tmp_path / SIDECAR_FILENAME).read_text()
    edited = {"params": phi_params(0.20, 900.0), "name": "PHI_M", "realization": 0}
    w = api.invoke("workflow_whatif", id="PHI_M", key="Upper", params=edited)
    assert w["ran"] == ["PHI_M", "PERM_M", "SW_M", "volumes"]
    assert w["volumes"]["storedState"] == "current" and w["volumes"]["whatIf"]["stoiip"] > 1.15 * w["volumes"]["stored"]["stoiip"]
    phi = next(n for n in w["nodes"] if n["id"] == "PHI_M")
    assert phi["whatIf"]["property"] == "PHI_M" and phi["whatIf"]["mean"] > phi["stored"]["mean"]
    # nothing stored changed: properties, chain, sidecar
    assert set(model.props) == set(before) and not any(n.startswith("__whatif__") for n in model.props)
    for n, v in before.items():
        np.testing.assert_array_equal(model.props[n].values, v)
    assert (tmp_path / SIDECAR_FILENAME).read_text() == sidecar
    assert all(s == "current" for s in states(api).values())
    # storing the same edit gives exactly the volumes the what-if showed (same recipes, same seeds)
    api.invoke("modeling_run", **edited)
    up = api.invoke("workflow_update", **{"from": "PHI_M"})
    stored = next(r for r in up["ran"] if r["id"] == "volumes")["after"]
    assert stored["stoiip"] == pytest.approx(w["volumes"]["whatIf"]["stoiip"], rel=1e-9)
    assert stored["pv"] == pytest.approx(w["volumes"]["whatIf"]["pv"], rel=1e-9)


def test_downstream_inputs_default_to_the_models_own_properties(tmp_path):
    """UX-01: once the chain models porosity / permeability / facies / N/G over the grid, Sw and the
    volumes read those by default (not an imported property beside them), the status says what each
    step reads, and editing the porosity model with those defaults moves the pore volume."""
    api, project, model = _new_case(tmp_path)
    build_chain(api)  # zone Upper only: half the grid
    g0 = api.invoke("sat_setup")["defaults"]["grid"]
    # a model of one zone of two is not yet the grid's porosity / facies / N/G
    assert chain_properties(project) == {} and g0["rockType"] is None and g0["ntg"] is None
    for z in ("Upper", "Lower"):
        api.invoke("modeling_run", params=params("FAC", zone=z, seed=2), name="FAC_M")
        api.invoke("modeling_run", params=phi_params(0.15, 600.0, zone=z), name="PHI_M")
        api.invoke("modeling_run", params=params("PERM", zone=z, transform={"log": True}, perFacies={"property": "FAC_M"},
                                                 secondary={"property": "PHI_M", "correlation": 0.8}, seed=2), name="PERM_M")
    api.invoke("modeling_net_to_gross", facies="FAC_M", netCodes=[1], name="NTG_M")
    g = api.invoke("sat_setup")["defaults"]["grid"]
    assert (g["porosity"], g["permeability"], g["rockType"], g["ntg"]) == ("PHI_M", "PERM_M", "FAC_M", "NTG_M")
    assert g["discrete"][0] == "FAC_M"
    roles = api.invoke("simready_defaults")["properties"]
    assert (roles["PORO"], roles["PERMX"], roles["NTG"]) == ("PHI_M", "PERM_M", "NTG_M")
    # an Sw on the imported porosity says so, with the model's alternative
    api.invoke("sat_grid_apply", name="SW_M", porosity="TRUE_PHI")
    sw = next(n for n in api.invoke("workflow_status")["nodes"] if n["id"] == "SW_M")
    read = {r["role"]: r for r in sw["reads"]}
    assert read["porosity"] == {"role": "porosity", "property": "TRUE_PHI", "constant": None, "producer": None, "alternative": "PHI_M"}
    # with the defaults a user accepts: Sw and volumes on the model's properties
    api.invoke("sat_grid_apply", name="SW_M")
    api.invoke("workflow_set_volumes", params={"porosity": g["porosity"], "ntg": g["ntg"], "sw": "SW_M", "groupBy": ["zone"]})
    st = {n["id"]: n for n in api.invoke("workflow_status")["nodes"]}
    assert {r["role"]: (r["property"], r["producer"], r["alternative"]) for r in st["volumes"]["reads"]} == {
        "porosity": ("PHI_M", "PHI_M", None), "ntg": ("NTG_M", "NTG_M", None), "sw": ("SW_M", "SW_M", None)}
    assert {r["role"]: r["producer"] for r in st["SW_M"]["reads"]}["porosity"] == "PHI_M"
    vol0 = st["volumes"]["headline"]
    phi0 = st["PHI_M"]["headline"]["mean"]
    # edit the porosity target mean in one zone and run: the volumes follow, by a plausible amount
    api.invoke("modeling_run", params=phi_params(0.20, 600.0, zone="Upper"), name="PHI_M")
    up = api.invoke("workflow_update", **{"from": "PHI_M"})
    assert [r["id"] for r in up["ran"]] == ["PERM_M", "SW_M", "volumes"]
    vol1 = next(r for r in up["ran"] if r["id"] == "volumes")["after"]
    phi1 = next(n for n in up["nodes"] if n["id"] == "PHI_M")["headline"]["mean"]
    assert phi1 > phi0 * 1.05
    pv_change, phi_change = vol1["pv"] / vol0["pv"] - 1, phi1 / phi0 - 1
    assert pv_change > 0.05 and 0.3 * phi_change < pv_change < 3 * phi_change
    assert vol1["stoiip"] > vol0["stoiip"] * 1.05


@pytest.mark.parametrize("out, words", [
    ({"min": 3000}, "Output range min 3000 is outside the physical range"),
    ({"min": 0.3, "max": 0.2}, "Output range: min (0.3) must be below max (0.2)"),
])
def test_an_impossible_output_range_names_the_parameter(tmp_path, out, words):
    """UX-24 / B-07: a porosity output range of 3000 (v/v) is refused with the parameter's name,
    not reported later as "the data have no variability"."""
    from logatlas.api.core import ApiError

    api, project, model = _new_case(tmp_path)
    with pytest.raises(ApiError, match=words.replace("(", r"\(").replace(")", r"\)")):
        api.invoke("modeling_run", params=params("PHI", transform={"outputRange": out}), name="PHI_X")
