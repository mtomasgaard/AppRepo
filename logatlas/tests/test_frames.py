"""The DataFrame way in, the columnar project folder and the well-name rule (docs/performance.md,
section 16): a project built from frames equals the project loaded from files, a saved folder
reads back bit-identical, bad input becomes warnings, never a traceback or a silent drop."""

from __future__ import annotations

import json
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import logatlas
from logatlas.api import Api
from logatlas.io import columnar
from logatlas.io.project import link_names, load_project
from logatlas.model import Filter

REPO = Path(__file__).resolve().parent.parent
SAMPLES = [REPO / "data" / "drogon", REPO / "data" / "volve"]


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("synth") / "S"
    subprocess.run([sys.executable, str(REPO / "scripts/make_synthetic_field.py"), "--tier", "S", "--out", str(out),
                    "--jobs", "1", "--no-grid"], check=True, capture_output=True)
    return out


def quiet_frames(*args, **kwargs):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return logatlas.from_frames(*args, **kwargs)


def _zonation(p):
    z = p.meta.get("zonation")
    return {k: z[k] for k in ("source", "curve", "exclude")} if z else None


def _api(project) -> Api:
    api = Api()
    api.set_project(project)
    return api


def _answers(api: Api, project) -> list:
    """A few analysis answers (zone table, statistics per zone, a histogram) as JSON."""
    curves = [c for c, m in project.curves.items() if m.kind == "continuous" and m.family not in ("geometry", "zone")][:4]
    out = []
    for method, params in (("zone_table", {"curves": curves}),
                           ("statistics", {"curves": curves, "groupBy": "zone"}),
                           ("histogram", {"curve": curves[0], "filter": {"cutoffs": [{"curve": "INCL", "max": 60}]}})):
        r = json.loads(api.call(method, json.dumps(params)))
        assert r["ok"], r
        out.append(r["result"])
    return out


def _same_samples(a, b, curves):
    pd.testing.assert_frame_equal(a.samples(curves, Filter()), b.samples(curves, Filter()))
    pd.testing.assert_frame_equal(a.zone_intervals(), b.zone_intervals())


@pytest.mark.parametrize("which", ["drogon", "volve", "synthetic"])
def test_frames_equal_files(which, synthetic):
    path = synthetic if which == "synthetic" else REPO / "data" / which
    if not (path / "project.json").is_file():
        pytest.skip(f"{path} not present")
    files = load_project(path)
    frames = quiet_frames(**logatlas.to_frames(files), zonation=_zonation(files), name=files.name)
    assert list(frames.wells) == list(files.wells)
    assert [(z.code, z.name) for z in frames.zones] == [(z.code, z.name) for z in files.zones]
    a, b = _api(files), _api(frames)
    # TVDUNC is left out: a path rebuilt from its stations is a "position table", so the extra
    # term of approximated paths (from picks / vertical) does not apply to it
    curves = [c for c in files.curves if c != "TVDUNC"]
    _same_samples(files, frames, curves)
    assert _answers(a, files) == _answers(b, frames)
    # the samples are held once: the store's columns are the project's arrays
    store = frames.sample_store()
    for c in ("MD", "X", "TVDSS", "ZONE", curves[0], "INCL"):
        assert store.column(c) is frames._columns.cols[c]
    assert not store._lru


def _demo_logs(n_wells=3, n=50, seed=0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for k in range(n_wells):
        md = 1000 + np.arange(n) * 0.5
        rows.append(pd.DataFrame({"WELL": f"W-{k + 1}", "MD": md, "X": 1000.0 * k + 0 * md, "Y": 500.0 + 0 * md,
                                  "TVDSS": md - 25.0, "GR": rng.uniform(20, 120, n), "PHIT": rng.uniform(0.05, 0.3, n),
                                  "ZONE": np.where(md < 1012, "Upper", "Lower")}))
    return pd.concat(rows, ignore_index=True)


def test_long_and_per_well_layouts_and_libraries():
    pa = pytest.importorskip("pyarrow")
    df = _demo_logs()
    long = quiet_frames(df)
    per_well = quiet_frames({w: g.drop(columns="WELL") for w, g in df.groupby("WELL", sort=False)})
    arrow = quiet_frames(pa.Table.from_pandas(df))
    for other in (per_well, arrow):
        _same_samples(long, other, ["GR", "PHIT", "ZONELOG"])
    assert [z.name for z in long.zones] == ["Upper", "Lower"]  # text zones ordered by depth
    try:
        import polars as pl
    except ImportError:
        return
    _same_samples(long, quiet_frames(pl.from_pandas(df)), ["GR", "PHIT", "ZONELOG"])


def test_tolerant_dtypes_and_warnings():
    df = _demo_logs(n_wells=2)
    ref = quiet_frames(df)
    odd = df.copy()
    odd["WELL"] = odd["WELL"].astype("category")
    odd["GR"] = odd["GR"].astype("float32").astype("float64")  # float32 values, as float64
    ref32 = quiet_frames(df.assign(GR=df["GR"].astype("float32")))
    np.testing.assert_array_equal(ref32.samples(["GR"])["GR"], quiet_frames(odd).samples(["GR"])["GR"])
    odd["PHIT"] = odd["PHIT"].astype("Float64")
    odd.loc[3, "PHIT"] = pd.NA
    odd["FACIES"] = pd.array([1, 2, None] * (len(odd) // 3) + [1] * (len(odd) % 3), dtype="Int64")
    odd.loc[5, "GR"] = -999.25
    odd = odd.iloc[::-1]  # unsorted
    odd = pd.concat([odd, odd.iloc[:4]], ignore_index=True)  # duplicate (well, MD) rows
    odd.loc[0, "MD"] = np.nan
    odd["NOTE"] = "text"
    with pytest.warns(UserWarning, match="load warning"):
        p = logatlas.from_frames(odd, codes={"FACIES": {1: "Sand", 2: "Shale"}})
    w = " | ".join(p.meta["warnings"])
    assert "repeat the depth" in w and "first row of each depth was kept" in w
    assert "without a well name (0) or a depth (1)" in w
    assert "null marker" in w and "GR" in w
    assert "'NOTE' holds text" in w
    assert list(p.wells) == ["W-2", "W-1"]  # order of first appearance (the rows were reversed)
    s = p.samples(["GR", "PHIT", "FACIES"])
    r = ref.samples(["GR", "PHIT"])
    for well in p.wells:
        md = p.wells[well].data["MD"].to_numpy()
        assert np.all(np.diff(md) > 0)
    assert np.isnan(s["GR"]).sum() == 1 and np.isnan(s["PHIT"]).sum() == 1
    assert len(s) == len(r)  # the row without MD had a duplicate, which is kept
    assert p.curves["FACIES"].kind == "discrete" and p.curves["FACIES"].codes == {1: "Sand", 2: "Shale"}
    # Arrow-backed and string well columns
    pa = pytest.importorskip("pyarrow")
    arrow_backed = df.astype({"GR": pd.ArrowDtype(pa.float64()), "WELL": pd.ArrowDtype(pa.string())})
    _same_samples(ref, quiet_frames(arrow_backed), ["GR", "PHIT"])
    # text discrete codes
    lith = df.assign(LITH=np.where(df["GR"] > 70, "shale", "sand"))
    q = quiet_frames(lith, discrete=["LITH"])
    assert sorted(q.curves["FACIES"].codes.values()) == ["sand", "shale"]  # LITH is an alias of FACIES


def test_units_and_orientation():
    df = _demo_logs(n_wells=1)
    m = quiet_frames(df)
    ft = df.assign(MD=df["MD"] / 0.3048, TVDSS=-(df["TVDSS"] / 0.3048), PHIT=df["PHIT"] * 100)
    with pytest.warns(UserWarning):
        p = logatlas.from_frames(ft, units={"depth": "ft", "PHIT": "%"})
    assert any("TVDSS decreases with MD" in x for x in p.meta["warnings"])
    np.testing.assert_allclose(p.samples(["PHIT"])["MD"], m.samples(["PHIT"])["MD"])
    np.testing.assert_allclose(p.samples(["PHIT"])["TVDSS"], m.samples(["PHIT"])["TVDSS"])
    np.testing.assert_allclose(p.samples(["PHIT"])["PHIT"], m.samples(["PHIT"])["PHIT"])
    with pytest.raises(ValueError, match="no measured-depth column"):
        logatlas.from_frames(df.drop(columns="MD"))
    with pytest.raises(ValueError, match="no well column"):
        logatlas.from_frames(df.drop(columns="WELL"))
    mapped = quiet_frames(df.rename(columns={"MD": "Depth_m", "WELL": "Bore"}), columns={"Depth_m": "MD", "Bore": "well"})
    _same_samples(m, mapped, ["GR"])


def test_wells_trajectories_tops_and_grid_from_frames():
    df = _demo_logs(n_wells=2).drop(columns=["X", "Y", "TVDSS", "ZONE"])
    heads = pd.DataFrame({"Well": ["W-1", "W-2", "W-9"], "X": [0.0, 1000.0, 5.0], "Y": [0.0, 0.0, 5.0], "KB": [25.0, 30.0, 1.0]})
    survey = pd.DataFrame({"WELL": ["W-1"] * 3, "MD": [0.0, 1000.0, 1100.0], "INC": [0.0, 0.0, 30.0], "AZI": [0.0, 0.0, 90.0]})
    tops = pd.DataFrame({"WELL": ["W-1", "W-1", "W-2", "W-2"], "PICK": ["Upper", "Lower", "Upper", "Lower"],
                         "MD": [1000.0, 1012.0, 1000.0, 1010.0]})
    p = quiet_frames(df, wells=heads, trajectories=survey, tops=tops, focus_zones=["Lower"])
    assert p.wells["W-1"].meta["trajectory"] == "survey (minimum curvature)" and p.wells["W-1"].kb == 25.0
    assert p.wells["W-2"].meta["trajectory"] == "vertical"
    assert [z.name for z in p.zones] == ["Upper", "Lower"] and p.meta["focusZones"] == ["Lower"]
    w = " | ".join(p.meta["warnings"])
    assert "W-9 has no logs" in w and "W-2: no trajectory information" in w
    np.testing.assert_allclose(p.wells["W-2"].data["TVDSS"].to_numpy(), df[df.WELL == "W-2"]["MD"].to_numpy() - 30.0)


# ------------------------------------------------------------- columnar folder
def _same_project(a, b) -> None:
    assert list(a.wells) == list(b.wells) and a.name == b.name
    assert a.meta["warnings"] == b.meta["warnings"] and a.curves == b.curves
    assert [(z.code, z.name, z.color) for z in a.zones] == [(z.code, z.name, z.color) for z in b.zones]
    for k in ("zonation", "focusZones", "grid", "crs", "description"):
        assert a.meta.get(k) == b.meta.get(k), k
    for name, w in a.wells.items():
        v = b.wells[name]
        pd.testing.assert_frame_equal(w.data, v.data)  # bit-identical (float64, same dtypes and order)
        assert (w.x, w.y, w.kb, w.tops, w.meta) == (v.x, v.y, v.kb, v.tops, v.meta)
        np.testing.assert_array_equal(w.unzoned_rank, v.unzoned_rank)
        ta, tb = a.meta["trajectories"][name], b.meta["trajectories"][name]
        assert ta.method == tb.method and all(np.array_equal(getattr(ta, c), getattr(tb, c)) for c in ("md", "x", "y", "tvdss"))
    assert [p["name"] for p in a.meta["polylines"]] == [p["name"] for p in b.meta["polylines"]]


@pytest.mark.parametrize("memory_map, compression", [(True, None), (False, None), (True, "lz4")])
def test_save_and_open_round_trip(tmp_path, memory_map, compression):
    src = SAMPLES[0]
    if not (src / "project.json").is_file():
        pytest.skip("data/drogon not present")
    p = load_project(src)
    out = logatlas.save(p, tmp_path / "drogon", compression=compression)
    assert out.name == "drogon.logatlas" and columnar.is_columnar(out)
    q = logatlas.load(out, memory_map=memory_map)
    _same_project(p, q)
    assert q.path == str(out)
    # the stored INCL / TVDUNC and sample thickness are used, not recomputed
    calls = []
    import logatlas.model as model

    orig = model.path_geometry
    model.path_geometry = lambda *a, **k: calls.append(1) or orig(*a, **k)
    try:
        api = _api(q)
    finally:
        model.path_geometry = orig
    assert not calls
    assert q.sample_store().column("DMD") is q._columns.dmd
    assert _answers(api, q) == _answers(_api(p), p)
    # opening it through the API (the app's Open folder ...)
    r = json.loads(api.call("open_project", json.dumps({"path": str(out)})))
    assert r["ok"] and r["result"]["name"] == p.name


def test_columnar_edits_version_and_damage(tmp_path):
    p = quiet_frames(_demo_logs())
    out = logatlas.save(p, tmp_path / "f.logatlas")
    api = _api(logatlas.load(out))
    r = json.loads(api.call("set_exclusions", json.dumps({"exclusions": [{"well": "W-1", "mdMin": 1000, "mdMax": 1005}]})))
    assert r["ok"], r
    assert (out / "logatlas.edits.json").is_file()  # edits live beside the samples
    logatlas.save(p, out)  # re-saved: the edits stay
    assert len(_api(logatlas.load(out)).project.exclusions) == 1
    # a non-columnar folder is never overwritten
    (tmp_path / "plain.logatlas").mkdir()
    (tmp_path / "plain.logatlas" / "keep.txt").write_text("x")
    with pytest.raises(columnar.ColumnarError, match="not a LogAtlas columnar folder"):
        logatlas.save(p, tmp_path / "plain.logatlas")
    # another format version: a clear message
    m = (out / "manifest.json").read_text()
    (out / "manifest.json").write_text(m.replace('"version": 1,', '"version": 7,'))
    with pytest.raises(columnar.ColumnarError, match="format version 7; this LogAtlas reads version 1"):
        logatlas.load(out)
    r = json.loads(Api().call("open_project", json.dumps({"path": str(out)})))
    assert not r["ok"] and r["error"]["kind"] == "user" and "version 7" in r["error"]["message"]
    (out / "manifest.json").write_text(m)
    # damaged: a truncated table, a missing one, a bad manifest
    data = (out / "samples.arrow").read_bytes()
    (out / "samples.arrow").write_bytes(data[: len(data) // 2])
    with pytest.raises(columnar.ColumnarError, match="damaged"):
        logatlas.load(out)
    (out / "samples.arrow").unlink()
    with pytest.raises(columnar.ColumnarError, match="damaged"):
        logatlas.load(out)
    (out / "manifest.json").write_text("{")
    assert not columnar.is_columnar(out)


def test_convert_command(tmp_path, synthetic):
    out = tmp_path / "S.logatlas"
    r = subprocess.run([sys.executable, "-m", "logatlas", "convert", str(synthetic), str(out)], capture_output=True,
                       text=True, cwd=REPO, env={**__import__("os").environ, "LOGATLAS_CACHE_DIR": "off"})
    assert r.returncode == 0, r.stderr
    assert "14 wells" in r.stdout
    files = load_project(synthetic)
    _same_project(files, logatlas.load(out))
    bad = subprocess.run([sys.executable, "-m", "logatlas", "convert", str(tmp_path / "missing"), str(tmp_path / "x")],
                         capture_output=True, text=True, cwd=REPO)
    assert bad.returncode == 1 and "Traceback" not in bad.stderr and "not found" in bad.stderr


def test_import_into_a_frames_project_is_refused(tmp_path):
    p = quiet_frames(_demo_logs())
    api = _api(p)
    f = tmp_path / "extra.csv"
    f.write_text("WELL,MD,GR\nW-5,1000,50\nW-5,1000.5,60\n")
    r = json.loads(api.call("import_data", json.dumps({"paths": [str(f)], "mode": "extend"})))
    assert not r["ok"] and "made from DataFrames" in r["error"]["message"]


# ---------------------------------------------------------------- well names
def test_well_name_rule():
    w: list[str] = []
    # exact match wins; a normalised key links across sources only when unambiguous
    assert link_names(["15/9-F-11 A", "15/9-F-11"], ["15_9-F-11_A", "15/9-F-11"], "picks", w) == {
        "15_9-F-11_A": "15/9-F-11 A", "15/9-F-11": "15/9-F-11"}
    assert not w
    # two known wells share a key: ambiguous, not linked, a warning naming both
    out = link_names(["NX7-A1-12", "NX7-A-112"], ["NX7A112"], "picks", w)
    assert out == {"NX7A112": None} and "'NX7-A1-12' and 'NX7-A-112'" in w[0]
    # two names of one source are never merged
    w.clear()
    out = link_names(["A-1"], ["A-1", "A1"], "picks", w)
    assert out == {"A-1": "A-1", "A1": "A1"} and "kept as a separate well" in w[0]


def test_colliding_names_are_separate_wells():
    df = pd.concat([_demo_logs(1).assign(WELL="NX7-A1-12"), _demo_logs(1, seed=1).assign(WELL="NX7-A-112")])
    tops = pd.DataFrame({"WELL": ["NX7-A1-12", "NX7A112"], "PICK": ["Upper", "Upper"], "MD": [1000.0, 1001.0]})
    heads = pd.DataFrame({"WELL": ["NX7-A1-12", "NX7-A-112"], "X": [1.0, 2.0], "Y": [1.0, 2.0], "KB": [10.0, 20.0]})
    p = quiet_frames(df, tops=tops, wells=heads, zonation={"source": "curve", "curve": "ZONE"})
    assert list(p.wells) == ["NX7-A1-12", "NX7-A-112"]
    assert len(p.wells["NX7-A1-12"].data) == len(p.wells["NX7-A-112"].data) == 50
    assert [t.name for t in p.wells["NX7-A1-12"].tops] == ["Upper"] and not p.wells["NX7-A-112"].tops
    assert (p.wells["NX7-A1-12"].kb, p.wells["NX7-A-112"].kb) == (10.0, 20.0)
    w = " | ".join(p.meta["warnings"])
    assert "logs: wells 'NX7-A1-12' and 'NX7-A-112' differ only in case" in w
    assert "picks: well 'NX7A112' matches 'NX7-A1-12' and 'NX7-A-112'" in w


def test_volve_names_still_link():
    volve = REPO / "data" / "volve"
    if not (volve / "project.json").is_file():
        pytest.skip("data/volve not present")
    p = load_project(volve)
    assert p.meta["trajectories"]["15/9-F-12"].method != "vertical"  # trajectories/15_9-F-12.csv
    df = _demo_logs(1).assign(WELL="15/9-F-11 A")
    q = quiet_frames(df, wells=pd.DataFrame({"WELL": ["15_9-F-11_A"], "X": [7.0], "Y": [8.0], "KB": [54.9]}))
    assert list(q.wells) == ["15/9-F-11 A"] and q.wells["15/9-F-11 A"].kb == 54.9


# ------------------------------------------------------------------------ show
def test_show_saves_and_starts_the_app(tmp_path, monkeypatch):
    import logatlas.desktop as app

    p = quiet_frames(_demo_logs())
    seen = {}
    monkeypatch.setattr("logatlas.app.run", lambda project=None, opened=None, **k: seen.update(project=project, opened=opened) or 0)
    assert logatlas.show(p, path=tmp_path / "shown", block=True) is None
    assert seen["opened"] is p and p.path == str(tmp_path / "shown.logatlas") and columnar.is_columnar(p.path)

    started = {}

    class FakePopen:
        def __init__(self, cmd, **kwargs):
            started.update(cmd=cmd, kwargs=kwargs)

    monkeypatch.setattr("subprocess.Popen", FakePopen)
    monkeypatch.setattr(app, "interactive_session", lambda: True)
    assert isinstance(logatlas.show(p, path=tmp_path / "bg"), FakePopen)  # interactive: not blocking
    assert started["cmd"][1:] == ["-m", "logatlas", str(tmp_path / "bg.logatlas")]
    assert started["kwargs"]["stdout"] == subprocess.DEVNULL  # never the caller's stdout


def test_child_process_opens_the_folder(tmp_path):
    """What show() starts in the background: ``python -m logatlas <folder>`` (here with --stdio)."""
    out = logatlas.save(quiet_frames(_demo_logs()), tmp_path / "child")
    r = subprocess.run([sys.executable, "-m", "logatlas", str(out), "--stdio"], input='{"id":1,"method":"app_info"}\n'
                       '{"id":2,"method":"open_project","params":{"path":' + json.dumps(str(out)) + "}}\n",
                       capture_output=True, text=True, cwd=REPO, timeout=120)
    lines = [json.loads(x) for x in r.stdout.splitlines()]
    assert lines[0]["result"]["startup"]["project"] == str(out)
    assert lines[1]["ok"] and [w["name"] for w in lines[1]["result"]["wells"]] == ["W-1", "W-2", "W-3"]


def test_a_sorted_frame_is_used_without_a_copy():
    df = _demo_logs().drop(columns="ZONE")
    p = quiet_frames(df)
    for c in ("MD", "GR", "PHIT"):
        assert np.shares_memory(p.sample_store().column(c), df[c].to_numpy())
    before = p.samples(["GR"])["GR"].to_numpy().copy()
    df.loc[0:10, "GR"] = -1.0  # the caller edits its frame afterwards: copy-on-write keeps the project's values
    np.testing.assert_array_equal(p.samples(["GR"])["GR"].to_numpy(), before)
    unsorted = quiet_frames(df.iloc[::-1])
    assert not np.shares_memory(unsorted.sample_store().column("GR"), df["GR"].to_numpy())
