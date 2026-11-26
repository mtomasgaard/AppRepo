"""Integration tests on the Drogon synthetic field (Equinor xtgeo-testdata, LGPL-3.0).

Skipped when xtgeo or the raw test data are absent. Wells are parsed here from
the RMS well files so these tests do not depend on the project loader.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

xtgeo = pytest.importorskip("xtgeo")

from logatlas.api.core import Api  # noqa: E402
from logatlas.grid import geometry as geo  # noqa: E402
from logatlas.grid import GridError, load_grid  # noqa: E402
from logatlas.grid import wells as gw  # noqa: E402
from logatlas.model import CurveMeta, Filter, Project, Well, Zone  # noqa: E402

TESTDATA = Path("/home/user/equinor/xtgeo-testdata")
GRID_DIR = TESTDATA / "3dgrids/drogon/2"
WELL_DIR = TESTDATA / "wells/drogon/1"
REPO = Path(__file__).resolve().parents[1]

if not (GRID_DIR / "geogrid.roff").is_file() or not list(WELL_DIR.glob("*.rmswell")):
    pytest.skip("Drogon test data not on disk", allow_module_level=True)

FACIES_CODES = {0: "Floodplain", 1: "Channel", 2: "Crevasse", 5: "Coal", 6: "Calcite",
                10: "Offshore", 11: "Lowershoreface", 12: "Uppershoreface"}
GRID_SPEC = {
    "geometry": str(GRID_DIR / "geogrid.roff"),
    "properties": [
        {"name": "PHIT", "file": str(GRID_DIR / "geogrid--phit.roff"), "curve": "PHIT"},
        {"name": "FACIES", "file": str(GRID_DIR / "geogrid--facies.roff"), "curve": "FACIES", "discrete": True},
    ],
}


def read_rmswell(path: Path) -> Well:
    """Minimal RMS well reader: header (version, type, 'name x y kb', n logs, log lines),
    then whitespace columns X Y Z(TVDSS, positive down) + logs; -999 = missing.
    Zone codes 1..3 (Valysar, Therys, Volon) become project zone codes 0..2, others -1."""
    lines = path.read_text().splitlines()
    name, x, y = lines[2].split()[:3]
    n = int(lines[3])
    names = [ln.split()[0] for ln in lines[4 : 4 + n]]
    arr = np.loadtxt(lines[4 + n :])
    arr[arr == -999] = np.nan
    df = pd.DataFrame(arr, columns=["X", "Y", "TVDSS", *names])
    z = df["Zone"].to_numpy()
    zone = np.where(np.isin(z, [1, 2, 3]), z - 1, -1).astype(int)
    data = pd.DataFrame({"MD": df["MDepth"], "X": df["X"], "Y": df["Y"], "TVDSS": df["TVDSS"],
                         "ZONE": zone, "PHIT": df["PHIT"], "FACIES": df["Facies"]})
    return Well(name, float(x), float(y), data=data)


@pytest.fixture(scope="module")
def project() -> Project:
    return Project(
        "drogon-test",
        wells=[read_rmswell(p) for p in sorted(WELL_DIR.glob("*.rmswell"))],
        curves=[CurveMeta("PHIT", "porosity", "v/v"),
                CurveMeta("FACIES", "facies", kind="discrete", codes=FACIES_CODES)],
        zones=[Zone(0, "Valysar"), Zone(1, "Therys"), Zone(2, "Volon")],
    )


@pytest.fixture(scope="module")
def model(project):
    t = time.perf_counter()
    m = load_grid(GRID_SPEC, project)
    m.load_seconds = time.perf_counter() - t
    return m


def test_load(model):
    assert model.load_seconds < 5
    s = model.summary()
    assert s["dimensions"] == [92, 146, 67]
    assert s["nActive"] == 653764
    assert s["zoneSource"] == "subgridOrder"
    assert [(z["name"], z["k0"], z["k1"]) for z in s["zones"]] == [
        ("Valysar", 1, 20), ("Therys", 21, 52), ("Volon", 53, 67)]
    props = {p["name"]: p for p in s["properties"]}
    assert 0.1 < props["PHIT"]["mean"] < 0.3
    assert {c["name"] for c in props["FACIES"]["codes"]} >= {"Channel", "Floodplain", "Offshore"}
    assert 1500 < s["bounds"]["zmin"] < s["bounds"]["zmax"] < 2100  # TVDSS positive down
    json.dumps(s)


def test_egrid_geometry_matches_roff(model):
    """This EGRID has no GRIDUNIT keyword; xtgeo 4.28 cannot read such files. Either it
    loads identically to the ROFF, or the user gets an explanation (not a bare traceback)."""
    try:
        m = load_grid({"geometry": str(GRID_DIR / "GEOGRID.EGRID")})
    except GridError as exc:
        assert "GRIDUNIT" in str(exc)
        return
    assert m.dims == model.dims
    assert m.active.sum() == model.active.sum()


def test_layer_and_mesh_speed(model):
    t = time.perf_counter()
    for zone in ("Valysar", "Therys", "Volon"):
        r = geo.layer_map(model, model.prop("PHIT"), *model.k_range(zone=zone))
        assert r["values"].size > 10000
    geo.layer_map(model, model.prop("FACIES"), *model.k_range(zone="Volon"))
    assert time.perf_counter() - t < 1.0
    t = time.perf_counter()
    sel = geo.selection_mask(model, (0, 67), (0, 92), (0, 146))
    mesh = geo.shell_mesh(model, sel, model.prop("PHIT"))
    assert time.perf_counter() - t < 1.0
    # at least the outer box; inactive pinch-outs add inner faces
    assert mesh["nFaces"] >= 2 * (92 * 146 + 146 * 67 + 92 * 67)
    assert mesh["nTriangles"] < 1_500_000


def test_outline(model):
    rings = geo.outline(model, 0, 67)
    assert not rings[0]["hole"]
    b = model.bounds()
    xy = rings[0]["xy"]
    assert b["xmin"] - 1 <= xy[:, 0].min() and xy[:, 0].max() <= b["xmax"] + 1


def test_blocked_wells_zone_agreement(model, project):
    t = time.perf_counter()
    b = gw.block_wells(model, project, ["PHIT", "FACIES"])
    assert time.perf_counter() - t < 2.0
    loc = b.location
    assert loc["nActive"] > 10000
    assert loc["nActive"] + loc["nInactive"] + loc["nOutside"] + loc["nNoCoordinates"] == loc["nSamples"]
    agr = b.zone_agreement
    assert agr["fraction"] > 0.95  # measured: 0.975 (Valysar 1.00, Therys 0.99, Volon 0.94)
    assert len(b.cells) > 300


def test_blocked_vs_grid_per_zone(model, project):
    """The PHIT property was conditioned to these wells: in the blocked cells the grid
    value must track the blocked log closely."""
    b = gw.block_wells(model, project, ["PHIT"])
    c = b.cells.dropna(subset=["PHIT"])
    grid = model.prop("PHIT").values[c["I"], c["J"], c["K"]]
    for code in (0, 1, 2):
        m = c["GRID_ZONE"].to_numpy() == code
        assert m.sum() > 50
        assert abs(np.nanmean(grid[m]) - c["PHIT"].to_numpy()[m].mean()) < 0.02
    r = gw.compare(model, project, "PHIT", model.prop("PHIT"), Filter())
    assert r["pairs"]["r"] > 0.8 and abs(r["pairs"]["bias"]) < 0.01


def test_compare_speed_and_shape(model, project):
    t = time.perf_counter()
    r = gw.compare(model, project, "PHIT", model.prop("PHIT"), Filter(zones=["Valysar"]))
    assert time.perf_counter() - t < 2.0
    assert r["populations"]["grid"]["stats"]["n"] == model.summary()["zones"][0]["nActive"]
    assert [z["zone"] for z in r["byZone"]] == ["Valysar"]
    r = gw.compare(model, project, "FACIES", model.prop("FACIES"), Filter())
    for pop in r["populations"].values():
        assert sum(pop["fraction"]) == pytest.approx(1.0)
    assert r["pairs"]["agreement"] > 0.8


def test_vertical_profile(model, project):
    v = gw.vertical_profile(model, model.prop("PHIT"), *model.k_range(zone="Therys"), project)
    assert v["k"][0] == 21 and v["k"][-1] == 52
    depth = v["tvdss"][np.isfinite(v["tvdss"])]
    assert depth[-1] > depth[0] and 1600 < depth.min()  # TVDSS positive down
    assert v["blocked"]["n"].sum() > 50


def test_endpoints_drogon(project):
    api = Api()
    prj = Project("drogon-api", wells=project.wells.values(), curves=project.curves.values(),
                  zones=project.zones, meta={"grid": GRID_SPEC})
    api.set_project(prj)

    def ok(method, **params):
        env = json.loads(api.call(method, json.dumps(params)))
        assert env["ok"], env.get("error")
        return env["result"]

    assert ok("grid_load")["nActive"] == 653764
    assert ok("grid_mesh", property="FACIES", codes=[1], zone="Valysar")["nFaces"] > 0
    assert ok("grid_blocked_wells")["zoneAgreement"]["fraction"] > 0.95
    assert ok("grid_compare", property="PHIT", filter={"zones": ["Volon"]})["kind"] == "continuous"


@pytest.mark.skipif(not (REPO / "data/drogon/project.json").is_file(), reason="data/drogon not built yet")
def test_bundled_drogon_sample():
    """Integration with the bundled sample project (DATA agent's loader + manifest grid section)."""
    api = Api()
    env = json.loads(api.call("open_sample", json.dumps({"id": "drogon"})))
    assert env["ok"], env.get("error")
    if not (api.project.meta or {}).get("grid"):
        pytest.skip("bundled Drogon project declares no grid")
    if api.project.grid is None:
        env = json.loads(api.call("grid_load", "{}"))
        assert env["ok"], env.get("error")
    s = api.project.grid.summary()
    assert s["zones"], "grid zones not mapped onto the project zones"
    env = json.loads(api.call("grid_blocked_wells", "{}"))
    assert env["ok"], env.get("error")
    assert env["result"]["zoneAgreement"]["fraction"] > 0.9
    assert os.path.isabs(s["files"]["geometry"])


@pytest.mark.skipif(not (REPO / "data/drogon/project.json").is_file(), reason="data/drogon not built yet")
def test_declared_grid_is_read_ahead_without_changing_the_project():
    """UX-10: grid_prefetch reads the manifest's grid beside other calls (not state-changing) and
    leaves the project as it is; grid_load then attaches exactly that grid without reading again."""
    from logatlas.api.core import is_mutating

    api = Api()
    assert json.loads(api.call("open_sample", json.dumps({"id": "drogon"})))["ok"]
    if not (api.project.meta or {}).get("grid"):
        pytest.skip("bundled Drogon project declares no grid")
    assert not is_mutating("grid_prefetch") and is_mutating("grid_load")
    env = json.loads(api.call("grid_prefetch", "{}"))
    assert env["ok"] and env["result"] == {"ready": True}, env
    assert api.project.grid is None
    read_ahead = api.state["gridPrefetch"][2]
    env = json.loads(api.call("grid_load", "{}"))
    assert env["ok"] and api.project.grid is read_ahead
    assert json.loads(api.call("grid_prefetch", "{}"))["result"] == {"ready": False, "reason": "loaded"}


def test_concurrent_grid_calls_do_not_deadlock(model, project):
    """Grid QC sends several reading calls at once (the bridge runs them on 4 threads); xtgeo's
    core deadlocked when two of them located samples at the same time. All finish now."""
    import threading

    from logatlas.grid.wells import locate

    s = project.samples(["PHIT"], None)
    x, y, z = (s[c].to_numpy(dtype=float) for c in ("X", "Y", "TVDSS"))
    done = []

    def work():
        locate(model, x, y, z)
        done.append(1)

    threads = [threading.Thread(target=work, daemon=True) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert len(done) == 6, "concurrent grid calls did not finish (deadlock)"
