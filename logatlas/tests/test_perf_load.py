"""Faster project loading must load the same project (docs/performance.md): the numpy LAS
data reader against lasio's, and parallel parsing against parsing in one process."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from logatlas.io import las
from logatlas.io.project import build_project as _BUILD
from logatlas.io.project import load_project

REPO = Path(__file__).resolve().parent.parent


def _same_raw(a, b) -> None:
    assert (a.name, a.x, a.y, a.kb, a.notes) == (b.name, b.x, b.y, b.kb, b.notes)
    np.testing.assert_array_equal(a.md, b.md)
    assert list(a.curves) == list(b.curves)
    for k in a.curves:
        np.testing.assert_array_equal(a.curves[k].values, b.curves[k].values)
        assert (a.curves[k].unit, a.curves[k].description) == (b.curves[k].unit, b.curves[k].description)


def _lasio_only(path):
    orig = las._read_fast
    las._read_fast = lambda p: (None, None)
    try:
        return las.read_las(path)
    finally:
        las._read_fast = orig


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("synth") / "S"
    subprocess.run([sys.executable, str(REPO / "scripts/make_synthetic_field.py"), "--tier", "S", "--out", str(out),
                    "--jobs", "1", "--no-grid"], check=True, capture_output=True)
    return out


def test_fast_las_reader_matches_lasio(synthetic):
    files = sorted((REPO / "data/volve/wells").glob("*.las")) + sorted((synthetic / "wells").glob("*.las"))
    assert files
    for f in files:
        assert las._read_fast(f)[0] is not None, f"{f.name} should take the fast path"
        _same_raw(las.read_las(f), _lasio_only(f))


@pytest.mark.parametrize("variant", ["wrapped", "text_column", "decimal_comma", "short_row"])
def test_irregular_las_falls_back_to_lasio(tmp_path, variant):
    header = ("~Version\n VERS. 2.0 :\n WRAP. {wrap} :\n~Well\n STRT.M 100 :\n STOP.M 100.2 :\n STEP.M 0.1 :\n"
              " NULL. -999.25 :\n WELL. W-1 :\n~Curve\n DEPT.M :\n GR.API :\n {c3}\n~A\n")
    rows = {
        "wrapped": ("YES", " RHOB.G/C3 :", "100.0\n 50 2.3\n100.1\n 60 2.4\n100.2\n -999.25 2.5\n"),
        "text_column": ("NO", " LITH. :", "100.0 50 sand\n100.1 60 shale\n100.2 70 sand\n"),
        "decimal_comma": ("NO", " RHOB.G/C3 :", "100,0 50 2,3\n100,1 60 2,4\n100,2 70 2,5\n"),
        "short_row": ("NO", " RHOB.G/C3 :", "100.0 50 2.3\n100.1 60\n100.2 70 2.5\n"),
    }[variant]
    f = tmp_path / f"{variant}.las"
    f.write_text(header.format(wrap=rows[0], c3=rows[1]) + rows[2])
    assert las._read_fast(f) == (None, None)
    try:
        expected = _lasio_only(f)
    except Exception as exc:  # noqa: BLE001 - lasio rejects it: so must the reader
        with pytest.raises(type(exc)):
            las.read_las(f)
        return
    _same_raw(las.read_las(f), expected)


def test_parallel_parsing_loads_the_same_project(synthetic, monkeypatch):
    monkeypatch.setenv("LOGATLAS_LOAD_WORKERS", "0")
    serial = load_project(synthetic)
    monkeypatch.setenv("LOGATLAS_LOAD_WORKERS", "2")
    parallel = load_project(synthetic)
    assert list(serial.wells) == list(parallel.wells)
    assert serial.meta["warnings"] == parallel.meta["warnings"]
    assert [z.name for z in serial.zones] == [z.name for z in parallel.zones]
    assert serial.curves == parallel.curves
    for name, w in serial.wells.items():
        pd.testing.assert_frame_equal(w.data, parallel.wells[name].data)
        assert w.tops == parallel.wells[name].tops and w.meta == parallel.wells[name].meta


def _same_project(a, b) -> None:
    assert list(a.wells) == list(b.wells)
    assert a.meta["warnings"] == b.meta["warnings"] and a.curves == b.curves
    assert [(z.code, z.name, z.color) for z in a.zones] == [(z.code, z.name, z.color) for z in b.zones]
    for name, w in a.wells.items():
        v = b.wells[name]
        pd.testing.assert_frame_equal(w.data, v.data)
        assert (w.x, w.y, w.kb, w.tops, w.meta) == (v.x, v.y, v.kb, v.tops, v.meta)
        np.testing.assert_array_equal(w.unzoned_rank, v.unzoned_rank)


def _fresh(path):
    """The project parsed from its files, as load_project returns it (with the geometry curves)."""
    from logatlas.io.project import discover

    p = _BUILD(discover(path))
    p.update_geometry_curves()
    return p


def test_project_cache_hit_and_invalidation(synthetic, tmp_path, monkeypatch):
    import shutil

    from logatlas.io import cache

    proj = tmp_path / "proj"
    shutil.copytree(synthetic, proj)
    monkeypatch.setenv("LOGATLAS_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("LOGATLAS_CACHE_MIN_MB", "0")
    entries = lambda: sorted((tmp_path / "cache").glob("*.logatlas"))  # noqa: E731
    first = load_project(proj)
    assert len(entries()) == 1
    built = []
    real_build = __import__("logatlas.io.project", fromlist=["build_project"]).build_project
    monkeypatch.setattr("logatlas.io.project.build_project", lambda src: built.append(1) or real_build(src))
    again = load_project(proj)
    assert not built, "an unchanged project must come from the cache"
    _same_project(first, again)
    # a changed input file (content and size) is a miss, and the entry is replaced
    las_file = sorted((proj / "wells").glob("*.las"))[0]
    las_file.write_text(las_file.read_text().replace("0.1524 : STEP", "0.15240 : STEP"))
    changed = load_project(proj)
    assert built == [1]
    _same_project(changed, _fresh(proj))
    # a new file is a miss too
    (proj / "wells" / "extra.csv").write_text("WELL,MD,GR\nNX7-1,2000,50\nNX7-1,2000.5,60\n")
    load_project(proj)
    assert built == [1, 1]
    # newer loader code is a miss
    monkeypatch.setattr(cache, "_CODE_HASH", "other-code")
    load_project(proj)
    assert built == [1, 1, 1]
    # a damaged entry is a miss, never an error
    for e in entries():
        (e / "samples.arrow").write_bytes(b"not an arrow file")
    load_project(proj)
    assert built == [1, 1, 1, 1]
    # so is an entry of another format version
    for e in entries():
        m = (e / "manifest.json").read_text()
        (e / "manifest.json").write_text(m.replace('"version": 1,', '"version": 99,'))
    load_project(proj)
    assert built == [1, 1, 1, 1, 1]
    assert len(entries()) <= 3
    # a removed input file is a miss
    (proj / "wells" / "extra.csv").unlink()
    removed = load_project(proj)
    assert built == [1, 1, 1, 1, 1, 1]
    _same_project(removed, _fresh(proj))
    _same_project(load_project(proj), removed)  # and that one is cached again
    assert built == [1, 1, 1, 1, 1, 1]
    assert not list((tmp_path / "cache").glob("*.pickle")), "no pickles any more"


def test_project_cache_off_and_small_projects(synthetic, tmp_path, monkeypatch):
    monkeypatch.setenv("LOGATLAS_CACHE_DIR", "off")
    load_project(synthetic)
    monkeypatch.setenv("LOGATLAS_CACHE_DIR", str(tmp_path / "c"))
    monkeypatch.setenv("LOGATLAS_CACHE_MIN_MB", "1000")
    load_project(synthetic)
    assert not (tmp_path / "c").exists() or not list((tmp_path / "c").iterdir())


def test_rdp_levels_give_the_same_points_as_rdp(synthetic):
    import sys

    sys.path.insert(0, str(REPO / "tests"))
    from perf_reference import reference_simplify_path

    from logatlas.io.trajectory import simplify_path

    p = load_project(synthetic)
    rng = np.random.default_rng(3)
    for w in p.wells.values():
        x, y, z = (w.data[c].to_numpy(dtype=float) for c in ("X", "Y", "TVDSS"))
        zone = w.data["ZONE"].to_numpy()
        change = np.r_[False, zone[1:] != zone[:-1]]
        keep = change | np.r_[change[1:], False]
        for tol in (0.0, 0.01, 0.5, 2.0, 16.0, 1000.0):
            for k in (keep, None):
                np.testing.assert_array_equal(simplify_path(x, y, z, tol, k), reference_simplify_path(x, y, z, tol, k))
    # a jittered path with repeated points and NaN
    x, y, z = rng.normal(size=(3, 500)).cumsum(axis=1)
    x[100:110] = x[99]
    z[200] = np.nan
    for tol in (0.0, 0.3, 1.0, 5.0):
        np.testing.assert_array_equal(simplify_path(x, y, z, tol), reference_simplify_path(x, y, z, tol))
