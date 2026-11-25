"""Tests for the lead-owned core: model, encoding, API dispatch, stdio bridge, zone table."""

from __future__ import annotations

import base64
import io
import json
import math

import numpy as np
import pandas as pd
import pytest

from logatlas.analysis.zones import stat_column, well_zone_table, zone_values
from logatlas.api import Api, ApiError, endpoint
from logatlas.bridge_stdio import serve
from logatlas.encoding import dumps, nd
from logatlas.model import (
    Cutoff, CurveMeta, Exclusion, Filter, Project, Top, Well, Zone, path_geometry, sample_thickness,
)


def make_project() -> Project:
    """Four vertical wells, two zones; W3 reaches TD inside the lower zone.

    PHIT is constant per well (0.20 + 0.02*k) so thickness-weighted means are exact;
    VSH is 0.2 in the upper half of each zone and 0.6 in the lower half (N/G = 0.5 at VSH <= 0.4).
    """
    wells = []
    for k, (x, y) in enumerate([(0, 0), (500, 0), (0, 800), (700, 900)]):
        md = np.arange(2000.0, 2100.01, 0.5)
        top0, top1 = 2020.0 + 5 * k, 2050.0 + 2 * k
        base1 = 2080.0 if k < 3 else 2500.0
        zone = np.full(md.size, -1)
        zone[(md >= top0) & (md < top1)] = 0
        zone[(md >= top1) & (md < base1)] = 1
        phit = np.full(md.size, 0.20 + 0.02 * k)
        vsh = np.full(md.size, np.nan)
        for code, (a, b) in {0: (top0, top1), 1: (top1, min(base1, md[-1] + 0.5))}.items():
            mid = (a + b) / 2
            vsh[(zone == code) & (md < mid)] = 0.2
            vsh[(zone == code) & (md >= mid)] = 0.6
        df = pd.DataFrame(
            {"MD": md, "X": float(x), "Y": float(y), "TVDSS": md - 30.0, "ZONE": zone, "PHIT": phit, "VSH": vsh}
        )
        tops = [Top("Upper", top0), Top("Lower", top1)] + ([Top("Base", base1)] if k < 3 else [])
        wells.append(Well(f"W{k}", x, y, 30.0, df, tops=tops))
    return Project(
        "synthetic",
        wells=wells,
        curves=[CurveMeta("PHIT", "porosity"), CurveMeta("VSH", "vsh")],
        zones=[Zone(0, "Upper"), Zone(1, "Lower")],
    )


# ----------------------------------------------------------------------------- model
def test_sample_thickness_irregular():
    w = sample_thickness(np.array([0.0, 1.0, 3.0, 4.0]))
    assert w.tolist() == [0.5, 1.5, 1.5, 0.5]
    assert sample_thickness(np.array([])).size == 0
    assert sample_thickness(np.array([5.0])).tolist() == [1.0]


def test_samples_filtering_and_missing_curve():
    p = make_project()
    s = p.samples(["PHIT", "NOT_THERE"], Filter.from_dict({"zones": ["Upper"], "wells": ["W0", "W1"]}))
    assert set(s["WELL"].astype(str)) == {"W0", "W1"}
    assert (s["ZONE"] == 0).all()
    assert s["NOT_THERE"].isna().all()
    # cutoff on a curve that is not in the requested list still applies
    net = p.samples(["PHIT"], Filter.from_dict({"zones": ["Upper"], "cutoffs": [{"curve": "VSH", "max": 0.4}]}))
    assert list(net.columns) == ["WELL", "MD", "X", "Y", "TVDSS", "ZONE", "DMD", "W", "PHIT"]
    assert (net["W"] == net["DMD"]).all()  # default weighting is along-hole length
    assert 0 < len(net) < len(p.samples(["PHIT"], Filter.from_dict({"zones": ["Upper"]})))
    empty = p.samples(["PHIT"], Filter.from_dict({"wells": []}))
    assert empty.empty and "PHIT" in empty.columns


def test_zone_intervals_snap_to_picks_and_flag_open_base():
    p = make_project()
    iv = p.zone_intervals()
    w0 = iv[iv.well == "W0"].set_index("zone")
    assert w0.loc["Upper", "top_md"] == 2020.0 and w0.loc["Upper", "base_md"] == 2050.0
    assert w0.loc["Lower", "base_md"] == 2080.0  # snapped to the "Base" pick
    assert w0.loc["Upper", "md_thickness"] == pytest.approx(30.0)
    w3 = iv[iv.well == "W3"].set_index("zone")
    assert bool(w3.loc["Lower", "open_base"]) and not bool(w3.loc["Lower", "open_top"])
    assert not iv[iv.well != "W3"]["open_base"].any()


def test_zone_intervals_reentry_counts_runs():
    md = np.arange(0.0, 60.0, 1.0)
    zone = np.where((md < 10) | (md >= 50), -1, np.where((md >= 25) & (md < 35), 1, 0))
    df = pd.DataFrame({"MD": md, "X": md, "Y": 0.0, "TVDSS": 1000.0, "ZONE": zone})
    p = Project("hz", wells=[Well("H", 0, 0, 0, df)], zones=[Zone(0, "A"), Zone(1, "B")])
    iv = p.zone_intervals()
    assert iv[iv.zone == "A"]["run"].tolist() == [1, 2]
    t = well_zone_table(p)
    a = t[t.zone == "A"].iloc[0]
    assert a["n_runs"] == 2 and a["md_thickness"] == pytest.approx(15.0 + 15.0)
    # horizontal well: A is entered and left through its top / its base - no thickness measured
    assert np.isnan(a["tvd_thickness"]) and not a["complete"]
    assert a["thickness_status"] == "high_angle"  # run 1 crosses A top to base at 90 deg; run 2 is partial
    assert iv[iv.zone == "A"]["thickness_status"].tolist() == ["high_angle", "partial"]


# ------------------------------------------------------------------------- zone table
def test_well_zone_table_means_net_and_order():
    p = make_project()
    t = well_zone_table(p, ["PHIT"], net=[Cutoff("VSH", max=0.4)])
    assert t["well"].tolist() == ["W0", "W0", "W1", "W1", "W2", "W2", "W3", "W3"]
    assert t["zone"].tolist()[:2] == ["Upper", "Lower"]
    for k in range(4):
        rows = t[t.well == f"W{k}"]
        assert rows[stat_column("PHIT", "mean")].to_numpy() == pytest.approx(0.20 + 0.02 * k)
        assert rows[stat_column("PHIT", "std")].to_numpy() == pytest.approx(0.0, abs=1e-9)
    complete = t[t.complete]
    assert complete["ntg"].to_numpy() == pytest.approx(0.5, abs=0.02)
    assert complete[stat_column("PHIT", "coverage")].to_numpy() == pytest.approx(1.0, abs=0.02)
    assert (complete["net_tvd_thickness"] <= complete["tvd_thickness"]).all()
    assert not t[(t.well == "W3") & (t.zone == "Lower")]["complete"].iloc[0]


def test_well_zone_table_cutoff_changes_stats_not_geometry():
    p = make_project()
    gross = well_zone_table(p, ["VSH"])
    clean = well_zone_table(p, ["VSH"], Filter.from_dict({"cutoffs": [{"curve": "VSH", "max": 0.4}]}))
    assert clean["md_thickness"].tolist() == gross["md_thickness"].tolist()
    assert clean[stat_column("VSH", "mean")].to_numpy() == pytest.approx(0.2)
    assert (clean[stat_column("VSH", "coverage")] < 0.6).all()


def test_well_zone_table_empty_selection_has_columns():
    p = make_project()
    t = well_zone_table(p, ["PHIT"], Filter.from_dict({"wells": ["nope"]}))
    assert t.empty and stat_column("PHIT", "mean") in t.columns


def test_zone_values_respects_partial_penetration():
    p = make_project()
    thick = zone_values(p, "Lower", "thickness")
    assert thick["well"].tolist() == ["W0", "W1", "W2"]  # W3 ended inside the zone
    assert thick["value"].tolist() == pytest.approx([30.0, 28.0, 26.0])
    top = zone_values(p, "Lower", "top_depth")
    assert top["well"].tolist() == ["W0", "W1", "W2", "W3"]  # the top is still a real observation
    assert top["value"].tolist() == pytest.approx([2020.0, 2022.0, 2024.0, 2026.0])
    assert zone_values(p, "Lower", "base_depth")["well"].tolist() == ["W0", "W1", "W2"]
    mean = zone_values(p, "Upper", "mean", "PHIT")
    assert mean["value"].tolist() == pytest.approx([0.20, 0.22, 0.24, 0.26])
    ntg = zone_values(p, "Upper", "ntg", net=[Cutoff("VSH", max=0.4)])
    assert ntg["value"].to_numpy() == pytest.approx(0.5, abs=0.02)
    with pytest.raises(ValueError):
        zone_values(p, "Upper", "ntg")
    with pytest.raises(ValueError):
        zone_values(p, "Upper", "mean")


# --------------------------------------------------------------------------- encoding
def test_dumps_nan_becomes_null_and_nd_roundtrips():
    payload = json.loads(dumps({"a": float("nan"), "b": np.float32(1.5), "c": [np.int64(3), math.inf]}))
    assert payload == {"a": None, "b": 1.5, "c": [3, None]}
    arr = np.array([[1.0, np.nan], [3.0, 4.0]])
    enc = json.loads(dumps({"v": nd(arr, "f4")}))["v"]["$nd"]
    assert enc["dtype"] == "f4" and enc["shape"] == [2, 2]
    back = np.frombuffer(base64.b64decode(enc["b64"]), dtype="<f4").reshape(2, 2)
    assert np.isnan(back[0, 1]) and back[1, 1] == 4.0
    with pytest.raises(ValueError):
        nd(arr, "complex")


def test_dumps_dataframe_as_records():
    df = pd.DataFrame({"well": ["A"], "v": [np.nan]})
    assert json.loads(dumps(df)) == [{"well": "A", "v": None}]


# -------------------------------------------------------------------------------- api
@endpoint(name="_test_add", cache=True)
def _add(api, a: float = 0, b: float = 0):
    api.state["_test_calls"] = api.state.get("_test_calls", 0) + 1
    return {"sum": a + b}


@endpoint(name="_test_fail")
def _fail(api, mode: str = "user"):
    if mode == "user":
        raise ApiError("nothing selected")
    raise RuntimeError("boom")


def test_api_call_envelopes():
    api = Api()
    ok = json.loads(api.call("_test_add", json.dumps({"a": 1, "b": 2})))
    assert ok["ok"] is True and ok["result"] == {"sum": 3}
    user = json.loads(api.call("_test_fail", "{}"))
    assert user == {"ok": False, "error": {"kind": "user", "message": "nothing selected", "trace": None}}
    internal = json.loads(api.call("_test_fail", json.dumps({"mode": "x"})))
    assert internal["error"]["kind"] == "internal" and "RuntimeError: boom" in internal["error"]["message"]
    assert "Traceback" in internal["error"]["trace"]
    assert json.loads(api.call("no_such_method"))["error"]["kind"] == "user"
    assert json.loads(api.call("_test_add", json.dumps({"zzz": 1})))["error"]["kind"] == "user"
    assert json.loads(api.call("_test_add", "[1]"))["ok"] is False
    assert json.loads(api.call("_test_add", "{not json"))["ok"] is False


def test_api_cache_and_invalidation():
    api = Api()
    for _ in range(3):
        api.call("_test_add", json.dumps({"a": 1, "b": 2}))
    assert api.state["_test_calls"] == 1
    api.call("_test_add", json.dumps({"b": 2, "a": 1}))  # key order does not matter
    assert api.state["_test_calls"] == 1
    api.invalidate()
    api.call("_test_add", json.dumps({"a": 1, "b": 2}))
    assert api.state["_test_calls"] == 2
    with pytest.raises(ApiError):
        api.require_project()


def test_stdio_bridge_protocol():
    stdin = io.StringIO(
        "\n".join(
            [
                json.dumps({"id": 1, "method": "ping", "params": {"echo": "hi"}}),
                "",
                json.dumps({"id": "b", "method": "_test_add", "params": json.dumps({"a": 2, "b": 5})}),
                "not json",
                json.dumps({"id": 4, "method": "nope"}),
            ]
        )
        + "\n"
    )
    stdout = io.StringIO()
    serve(Api(), stdin=stdin, stdout=stdout)
    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    by_id = {r["id"]: r for r in lines}
    assert len(lines) == 4
    assert by_id[1]["result"]["echo"] == "hi"
    assert by_id["b"]["result"] == {"sum": 7}
    assert by_id[None]["error"]["kind"] == "protocol"
    assert by_id[4]["ok"] is False


@endpoint(name="_test_method_param")
def _method_param(api, method: str = "kriging"):
    return {"method": method}


def test_endpoint_may_take_a_param_named_method():
    api = Api()
    assert api.invoke("_test_method_param", method="idw") == {"method": "idw"}
    assert json.loads(api.call("_test_method_param", json.dumps({"method": "idw"})))["result"] == {"method": "idw"}


# ------------------------------------------------------- horizontal wells and filtering
def make_build_and_hold_well() -> Well:
    """Vertical to 2000 m MD, then a 90-degree build over 300 m, then a 1000 m lateral heading east.

    PHIT is 0.10 in the vertical/build part and 0.30 along the lateral.
    """
    md = np.arange(0.0, 3300.01, 1.0)
    radius = 300.0 / (math.pi / 2)
    x = np.zeros(md.size)
    z = md.copy()
    build = (md > 2000) & (md <= 2300)
    theta = (md[build] - 2000) / radius
    x[build] = radius * (1 - np.cos(theta))
    z[build] = 2000 + radius * np.sin(theta)
    lateral = md > 2300
    x[lateral] = radius + (md[lateral] - 2300)
    z[lateral] = 2000 + radius
    phit = np.where(lateral, 0.30, 0.10)
    zone = np.where(md >= 1900, 0, -1)
    df = pd.DataFrame({"MD": md, "X": x, "Y": 0.0, "TVDSS": z - 25.0, "ZONE": zone, "PHIT": phit, "SW": 0.5})
    return Well("H-1", 0.0, 0.0, 25.0, df)


def make_horizontal_project() -> Project:
    p = Project(
        "hz", wells=[make_build_and_hold_well()],
        curves=[CurveMeta("PHIT", "porosity"), CurveMeta("SW", "sw")], zones=[Zone(0, "Res")],
    )
    p.update_geometry_curves()
    return p


def test_path_geometry_inclination_and_uncertainty():
    w = make_build_and_hold_well()
    d = w.data
    incl, unc = path_geometry(d["MD"], d["X"], d["Y"], d["TVDSS"], kb=w.kb, wellhead=(w.x, w.y))
    md = d["MD"].to_numpy()
    assert incl[md < 1990] == pytest.approx(0.0, abs=1e-6)
    assert incl[md > 2310] == pytest.approx(90.0, abs=1e-6)
    assert incl[md == 2150][0] == pytest.approx(45.0, abs=0.5)  # halfway through the build
    assert np.all(np.diff(unc) >= -1e-12)  # never shrinks along the hole
    # vertical section: only the depth term (0.05% of TVD)
    assert unc[md == 1000][0] == pytest.approx(0.00056 * 1000, rel=1e-6)
    # end of the lateral: 0.22 deg (default) x ~1191 m horizontal displacement, plus the depth term in quadrature
    hd = 300.0 / (math.pi / 2) + 1000.0
    tvd = 2000 + 300.0 / (math.pi / 2)
    expected = math.hypot(math.radians(0.22) * hd, 0.00056 * tvd)
    assert unc[-1] == pytest.approx(expected, rel=1e-3)
    assert 4.5 < unc[-1] < 5.0
    assert path_geometry([], [], [], [])[0].size == 0


def test_geometry_curves_are_filterable_but_not_logs():
    p = make_horizontal_project()
    w = p.wells["H-1"]
    assert {"INCL", "TVDUNC"} <= set(w.data.columns)
    assert w.curve_names == ["PHIT", "SW"]  # derived geometry is not a log
    assert p.curves["INCL"].family == "geometry"
    everything = p.samples(["PHIT"], Filter.from_dict({"zones": ["Res"]}))
    low_angle = p.samples(["PHIT"], Filter.from_dict({"zones": ["Res"], "cutoffs": [{"curve": "INCL", "max": 60}]}))
    assert 0 < len(low_angle) < len(everything)
    assert low_angle["PHIT"].max() == pytest.approx(0.10)  # the lateral is gone
    confident = p.samples(["PHIT"], Filter.from_dict({"cutoffs": [{"curve": "TVDUNC", "max": 1.5}]}))
    assert confident["MD"].max() < 2600


def test_weighting_controls_how_much_a_lateral_counts():
    p = make_horizontal_project()
    md_w = well_zone_table(p, ["PHIT"], Filter.from_dict({"weighting": "md"})).iloc[0]
    tvd_w = well_zone_table(p, ["PHIT"], Filter.from_dict({"weighting": "tvd"})).iloc[0]
    eq_w = well_zone_table(p, ["PHIT"], Filter.from_dict({"weighting": "equal"})).iloc[0]
    # along hole: 100 m vertical + 300 m build at 0.10, 1000 m lateral at 0.30
    assert md_w[stat_column("PHIT", "mean")] == pytest.approx((400 * 0.10 + 1000 * 0.30) / 1400, abs=2e-3)
    assert eq_w[stat_column("PHIT", "mean")] == pytest.approx(md_w[stat_column("PHIT", "mean")], abs=2e-3)
    # by vertical thickness the lateral (cos 90 = 0) all but vanishes
    assert tvd_w[stat_column("PHIT", "mean")] == pytest.approx(0.10, abs=2e-3)
    # geometry is not touched by the weighting
    assert tvd_w["md_thickness"] == md_w["md_thickness"]
    assert tvd_w[stat_column("PHIT", "coverage")] == pytest.approx(1.0, abs=1e-3)
    assert Filter.from_dict({"weighting": "nonsense"}).weighting == "md"


def test_manual_exclusions_drop_rows_or_blank_curves():
    p = make_horizontal_project()
    n_all = len(p.samples(["PHIT", "SW"]))
    p.exclusions = [Exclusion.from_dict({"well": "H-1", "mdMin": 3000, "mdMax": 2800, "reason": "washout"})]
    s = p.samples(["PHIT", "SW"])
    assert len(s) == n_all - 201 and not ((s["MD"] >= 2800) & (s["MD"] <= 3000)).any()
    assert len(p.samples(["PHIT"], Filter.from_dict({"applyExclusions": False}))) == n_all
    p.exclusions = [Exclusion("H-1", 2300.0, 3300.0, "Rt unreliable in lateral", curves=["SW"])]
    s = p.samples(["PHIT", "SW"])
    assert len(s) == n_all  # rows stay
    assert s.loc[s["MD"] > 2300, "SW"].isna().all() and s.loc[s["MD"] > 2300, "PHIT"].notna().all()
    assert p.wells["H-1"].data["SW"].notna().all()  # the stored data are never modified
    assert Exclusion.from_dict(p.exclusions[0].to_dict()) == p.exclusions[0]
    p.exclusions = [Exclusion("other-well", 0.0, 9999.0)]
    assert len(p.samples(["PHIT"])) == n_all


def test_set_project_adds_geometry_curves():
    p = make_project()
    assert "INCL" not in p.curves
    api = Api()
    api.set_project(p)
    assert "INCL" in p.curves and "TVDUNC" in p.wells["W0"].data.columns
    assert p.wells["W0"].data["INCL"].abs().max() == pytest.approx(0.0)


# ------------------------------------------------------------- state-changing endpoints
@endpoint(name="_test_set_value", mutates=True)
def _set_value(api, value: int = 0, hold: float = 0.0):
    import time

    api.state["_test_value"] = "changing"
    time.sleep(hold)
    api.state["_test_value"] = value
    return {"value": value}


@endpoint(name="_test_get_value")
def _get_value(api):
    return {"value": api.state.get("_test_value")}


def test_mutating_endpoint_runs_alone():
    import threading
    import time

    api = Api()
    api.call("_test_set_value", json.dumps({"value": 1}))
    seen = []
    writer = threading.Thread(target=lambda: api.call("_test_set_value", json.dumps({"value": 2, "hold": 0.3})))
    writer.start()
    time.sleep(0.1)  # the writer is now inside its endpoint
    readers = [threading.Thread(target=lambda: seen.append(json.loads(api.call("_test_get_value"))["result"]["value"])) for _ in range(4)]
    for r in readers:
        r.start()
    for t in [writer, *readers]:
        t.join()
    assert seen == [2, 2, 2, 2]  # nobody saw "changing"


def test_stdio_bridge_runs_state_changes_in_order():
    lines = [json.dumps({"id": 1, "method": "_test_set_value", "params": {"value": 7, "hold": 0.2}})]
    lines += [json.dumps({"id": 10 + i, "method": "_test_get_value"}) for i in range(3)]
    lines += [json.dumps({"id": 2, "method": "_test_set_value", "params": {"value": 8}})]
    lines += [json.dumps({"id": 20, "method": "_test_get_value"})]
    stdout = io.StringIO()
    serve(Api(), stdin=io.StringIO("\n".join(lines) + "\n"), stdout=stdout)
    by_id = {r["id"]: r["result"]["value"] for r in map(json.loads, stdout.getvalue().splitlines())}
    assert [by_id[10], by_id[11], by_id[12]] == [7, 7, 7] and by_id[20] == 8


def test_cached_endpoint_cannot_be_mutating():
    with pytest.raises(RuntimeError):
        endpoint(name="_test_bad", cache=True, mutates=True)(lambda api: None)
