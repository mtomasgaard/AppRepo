"""Loaders on small synthetic files: LAS, CSV logs, RMS wells, tops, surveys, polylines, families."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from logatlas.families import AliasTable, assign_canonical, curve_meta, normalise_units, normalise_units_checked
from logatlas.io import (
    classify_file, import_files, load_project, read_las, read_log_table, read_polylines,
    read_rms_well, read_tops, read_trajectory_table, write_rms_well,
)

LAS_TEXT = """~Version
VERS.   2.0 :
WRAP.   NO :
~Well
STRT.F  1000.0 :
STOP.F  1002.0 :
STEP.F  1.0 :
NULL.   -999.25 :
WELL.   A-1 : well name
EKB .F  82.0 : kelly bushing
XCOORD.M 450000.0 :
YCOORD.M 6500000.0 :
~Curve
DEPT.F   : depth
GR  .API : gamma
DEN .G/CC : density
NEU .%   : neutron
RD  .OHMM :
RT  .OHMM :
~A
1000.0 50.0 2.30 25.0 10.0 11.0
1001.0 -999.25 2.40 20.0 20.0 21.0
1002.0 70.0 2.50 15.0 30.0 31.0
"""


def test_las_reader_feet_header_and_nulls(tmp_path):
    f = tmp_path / "a1.las"
    f.write_text(LAS_TEXT)
    rw = read_las(f)
    assert rw.name == "A-1"
    np.testing.assert_allclose(rw.md, np.array([1000, 1001, 1002]) * 0.3048)
    assert rw.kb == pytest.approx(82.0 * 0.3048)
    assert (rw.x, rw.y) == (450000.0, 6500000.0)
    assert np.isnan(rw.curves["GR"].values[1])
    assert any("converted to metres" in n for n in rw.notes)


def test_canonical_names_and_duplicate_priority():
    mapping = assign_canonical(["GR", "DEN", "NEU", "RD", "RT", "PHIF", "Sw", "FOO"])
    assert mapping["DEN"] == "RHOB" and mapping["NEU"] == "NPHI" and mapping["PHIF"] == "PHIE"
    assert mapping["Sw"] == "SW" and mapping["FOO"] == "FOO"
    # RD outranks RT for deep resistivity; the loser keeps its own name with the family
    assert mapping["RD"] == "RDEP" and mapping["RT"] == "RT"
    assert curve_meta("RT").family == "resistivity"
    assert curve_meta("FOO").family == "other"
    # manifest alias overrides the built-ins
    assert AliasTable({"PHIT": ["POR_TOT"]}).canonical_name("por_tot") == "PHIT"
    v, note = normalise_units("NPHI", "%", np.array([20.0, 30.0]))
    np.testing.assert_allclose(v, [0.2, 0.3]) and note


def test_csv_multiwell_with_positions(tmp_path):
    f = tmp_path / "logs.csv"
    f.write_text(
        "Well;MD;X;Y;TVDSS;GR;PHIT\n"
        "W1;100,0;10;20;-50;30;0,2\n"   # decimal commas, TVDSS as elevation (negative down)
        "W1;101,0;10;20;-51;40;0,25\n"
        "W2;200;30;40;-150;50;-999.25\n"
    )
    wells = read_log_table(f)
    assert [w.name for w in wells] == ["W1", "W2"]
    w1 = wells[0]
    np.testing.assert_allclose(w1.md, [100, 101])
    np.testing.assert_allclose(w1.pos_tvdss, [50, 51])  # flipped to positive down
    assert set(w1.curves) == {"GR", "PHIT"}
    assert np.isnan(wells[1].curves["PHIT"].values[0])


def test_csv_units_row_and_depth_column_detection(tmp_path):
    f = tmp_path / "W9.txt"
    f.write_text("DEPT\tGR\tRHOB\nm\tAPI\tg/cc\n1\t10\t2.3\n2\t20\t2.4\n")
    (w,) = read_log_table(f)
    assert w.name == "W9" and w.md.tolist() == [1.0, 2.0] and w.curves["RHOB"].values.tolist() == [2.3, 2.4]


def _rms(tmp_path, with_md=True):
    f = tmp_path / "R-1.rmswell"
    logs = {"PHIT": (np.array([0.2, np.nan, 0.3]), None), "Zone": (np.array([0, 1, 2]), {0: "Above", 1: "Upper", 2: "Lower"})}
    if with_md:
        logs = {"MDepth": (np.array([0.0, 10.0, 20.0]), None), **logs}
    write_rms_well(f, "R-1", 100.0, 200.0, 49.0, np.array([100.0, 100, 100]), np.array([200.0, 200, 200]),
                   np.array([-49.0, -39.0, -29.0]), logs)
    return f


def test_rms_well_roundtrip(tmp_path):
    rw = read_rms_well(_rms(tmp_path))
    assert rw.name == "R-1" and rw.kb == 49.0 and (rw.x, rw.y) == (100.0, 200.0)
    np.testing.assert_allclose(rw.md, [0, 10, 20])
    np.testing.assert_allclose(rw.pos_tvdss, [-49, -39, -29])  # TVDSS positive down: -rkb at MD 0
    assert rw.curves["Zone"].codes == {0: "Above", 1: "Upper", 2: "Lower"}
    assert np.isnan(rw.curves["PHIT"].values[1])


def test_rms_well_without_md_log_computes_md(tmp_path):
    rw = read_rms_well(_rms(tmp_path, with_md=False))
    np.testing.assert_allclose(rw.md, [0, 10, 20])


def test_tops_flexible_columns(tmp_path):
    f = tmp_path / "picks.txt"
    f.write_text(
        "Well  Surface  MD  Z  Easting  Northing\n"
        "W1 Hugin_Top 1000 -950 10 20\n"
        "W1 Hugin_Base 1100 -1040 11 21\n"
    )
    t = read_tops(f)
    assert t["name"].tolist() == ["Hugin", "Hugin_Base"]
    assert t["tvdss"].tolist() == [950, 1040]  # elevation flipped
    assert t["x"].tolist() == [10, 11]


def test_trajectory_tables(tmp_path):
    s = tmp_path / "W1_survey.csv"
    s.write_text("md,inc,azi\n0,0,0\n100,10,90\n")
    (rec,) = read_trajectory_table(s)
    assert rec.kind == "survey" and rec.well == "W1_survey"
    p = tmp_path / "pos.csv"
    p.write_text("WELL,MD,X,Y,TVD\nA,0,1,2,0\nA,10,1,2,10\nB,0,5,6,0\n")
    recs = read_trajectory_table(p)
    assert [r.well for r in recs] == ["A", "B"] and recs[0].tvd is not None


def test_polylines_rms_and_csv(tmp_path):
    f = tmp_path / "outline.pol"
    f.write_text("0 0 0\n1 0 0\n1 1 0\n0 0 0\n999 999 999\n5 5 0\n6 6 0\n999 999 999\n")
    lines = read_polylines(f)
    assert len(lines) == 2 and lines[0]["closed"] and not lines[1]["closed"]
    c = tmp_path / "faults.csv"
    c.write_text("x,y,id\n0,0,F1\n1,1,F1\n2,2,F2\n3,3,F2\n")
    assert [l["name"] for l in read_polylines(c)] == ["faults F1", "faults F2"]


def test_classify_files(tmp_path):
    (tmp_path / "tops.csv").write_text("WELL,PICK,MD\nA,X Top,10\nA,Y Top,20\n")
    (tmp_path / "s.csv").write_text("MD,INC,AZI\n0,0,0\n")
    (tmp_path / "logs.csv").write_text("DEPTH,GR\n1,2\n")
    (tmp_path / "heads.csv").write_text("WELL,X,Y,KB\nA,1,2,30\n")
    assert classify_file(tmp_path / "tops.csv")[0] == "tops"
    assert classify_file(tmp_path / "s.csv")[0] == "trajectory"
    assert classify_file(tmp_path / "logs.csv")[0] == "logs"
    assert classify_file(tmp_path / "heads.csv")[0] == "wellheads"
    assert classify_file(tmp_path)[0] == "project"


def test_project_folder_bad_file_is_a_warning(tmp_path):
    (tmp_path / "wells").mkdir()
    (tmp_path / "wells" / "a1.las").write_text(LAS_TEXT)
    (tmp_path / "wells" / "broken.las").write_text("~Version\nnot a las file\n")
    (tmp_path / "tops.csv").write_text("well,pick,md\nA-1,Top X,304.9\nA-1,Top Y,305.1\n")
    p = load_project(tmp_path)
    assert list(p.wells) == ["A-1"]
    assert any("broken.las" in w for w in p.meta["warnings"])
    w = p.wells["A-1"]
    assert {"GR", "RHOB", "NPHI", "RDEP", "RT"} <= set(w.data.columns)
    np.testing.assert_allclose(w.data["NPHI"].to_numpy(), [0.25, 0.20, 0.15])  # % -> v/v
    assert w.meta["trajectory"] == "vertical"
    np.testing.assert_allclose(w.data["TVDSS"], w.data["MD"] - w.kb)


def test_import_files_and_extend(tmp_path):
    a = tmp_path / "a1.las"
    a.write_text(LAS_TEXT)
    p = import_files([a])
    assert list(p.wells) == ["A-1"] and not p.zones
    t = tmp_path / "picks.csv"
    t.write_text("WELL,PICK,MD\nA-1,Upper Top,304.9\nA-1,Lower Top,305.2\n")
    p2 = import_files([t], base=p)
    assert [z.name for z in p2.zones] == ["Upper", "Lower"]
    assert set(p2.wells["A-1"].data["ZONE"]) == {-1, 0, 1}


def test_density_in_kg_m3_converted_on_load(tmp_path):
    (tmp_path / "wells").mkdir()
    # RMS logs carry no units ("UNK"): a density median > 100 can only be kg/m3
    write_rms_well(tmp_path / "wells" / "D-1.rmswell", "D-1", 0.0, 0.0, 25.0, np.zeros(3), np.zeros(3),
                   np.array([100.0, 101.0, 102.0]),
                   {"MDepth": (np.array([125.0, 126.0, 127.0]), None), "DENS": (np.array([2200.0, 2300.0, np.nan]), None)})
    (tmp_path / "wells" / "e.csv").write_text("WELL,MD,DEN\nE-1,1,2.3\nE-1,2,2.4\n")  # already g/cm3
    p = load_project(tmp_path)
    np.testing.assert_allclose(p.wells["D-1"].data["RHOB"].to_numpy()[:2], [2.2, 2.3])
    np.testing.assert_allclose(p.wells["E-1"].data["RHOB"].to_numpy(), [2.3, 2.4])
    assert "kg/m3" in p.curves["RHOB"].description and "D-1" in p.curves["RHOB"].description
    assert not any("RHOB" in w or "kg/m3" in w for w in p.meta["warnings"])
    v, note = normalise_units("RHOB", "kg/m3", np.array([2300.0]))  # explicit unit converts
    assert v[0] == pytest.approx(2.3) and note
    v, note, warn = normalise_units_checked("RHOB", "kg/m3", np.array([2.0]))  # ... unless the values say g/cm3
    assert v[0] == pytest.approx(2.0) and note is None and "kg/m3" in warn


@pytest.mark.parametrize("unit", ["%", "pu", "p.u.", "PU", "percent", "PERC", "pct"])
def test_percent_unit_spellings(unit):
    v, note, warn = normalise_units_checked("NPHI", unit, np.array([5.0, 20.0, 35.0, 45.0]))
    np.testing.assert_allclose(v, [0.05, 0.2, 0.35, 0.45])
    assert note and warn is None


@pytest.mark.parametrize("unit", ["v/v", "dec", "frac", "V/V"])
def test_fraction_unit_on_percent_values_converts_and_warns(unit):
    v, note, warn = normalise_units_checked("PHIT", unit, np.array([5.0, 20.0, 35.0, 45.0]))
    np.testing.assert_allclose(v, [0.05, 0.2, 0.35, 0.45])
    assert note and warn and unit in warn
    v, note, warn = normalise_units_checked("PHIT", unit, np.array([0.05, 0.2]))  # consistent: untouched
    np.testing.assert_allclose(v, [0.05, 0.2]) and note is None and warn is None
    v, note, warn = normalise_units_checked("PHIT", "%", np.array([0.05, 0.2]))  # percent unit on fractions
    np.testing.assert_allclose(v, [0.05, 0.2])
    assert note is None and "percent" in warn


@pytest.mark.parametrize("unit", ["K/M3", "KG/M3", "kg/m^3", "kg/m³", "kg/m**3", "kg/m3"])
def test_density_kgm3_spellings(unit):
    v, note, warn = normalise_units_checked("RHOB", unit, np.array([2350.0, 2450.0]))
    np.testing.assert_allclose(v, [2.35, 2.45])
    assert note and warn is None
    v, note, warn = normalise_units_checked("RHOB", "g/cc", np.array([2350.0, 2450.0]))  # contradicting unit
    np.testing.assert_allclose(v, [2.35, 2.45])
    assert warn and "g/cc" in warn
