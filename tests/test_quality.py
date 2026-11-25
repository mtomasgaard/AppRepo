"""Data-quality endpoints: exclusions, position uncertainty, filter intervals, well types."""

from __future__ import annotations

import json

import pytest

from logatlas.api import Api
from logatlas.edits import EDITS_FILENAME, load_edits
from test_core import make_horizontal_project, make_project


def call(api: Api, method: str, **params):
    env = json.loads(api.call(method, json.dumps(params)))
    assert env["ok"], env.get("error")
    return env["result"]


def fail(api: Api, method: str, **params) -> str:
    env = json.loads(api.call(method, json.dumps(params)))
    assert not env["ok"] and env["error"]["kind"] == "user", env
    return env["error"]["message"]


@pytest.fixture
def api(tmp_path):
    project = make_horizontal_project()
    project.path = str(tmp_path)
    a = Api()
    a.set_project(project)
    return a


def test_exclusions_are_validated_saved_and_reloaded(api, tmp_path):
    assert call(api, "data_edits")["exclusions"] == []
    res = call(api, "set_exclusions", exclusions=[{"well": "H-1", "mdMin": 2800, "mdMax": 3000, "reason": "washout"}])
    assert res["exclusions"][0]["reason"] == "washout"
    sidecar = tmp_path / EDITS_FILENAME
    assert res["savedTo"] == str(sidecar) and sidecar.is_file()
    assert json.loads(sidecar.read_text())["exclusions"][0]["mdMin"] == 2800
    # a fresh project object opened on the same folder gets the edits back
    again = make_horizontal_project()
    again.path = str(tmp_path)
    assert load_edits(again) == sidecar and again.exclusions[0].md_max == 3000
    assert "unknown well" in fail(api, "set_exclusions", exclusions=[{"well": "nope", "mdMin": 0, "mdMax": 1}])
    assert "empty" in fail(api, "set_exclusions", exclusions=[{"well": "H-1", "mdMin": 5, "mdMax": 5}])
    assert "unknown curve" in fail(api, "set_exclusions", exclusions=[{"well": "H-1", "mdMin": 0, "mdMax": 9, "curves": ["XX"]}])
    assert "needs a well" in fail(api, "set_exclusions", exclusions=[{"well": "H-1"}])
    assert call(api, "data_edits")["exclusions"][0]["reason"] == "washout"  # failed calls change nothing


def test_exclusion_changes_statistics_through_the_cache(api):
    before = call(api, "filter_intervals", filter={"zones": ["Res"]})
    call(api, "set_exclusions", exclusions=[{"well": "H-1", "mdMin": 2300, "mdMax": 3300, "reason": "lateral"}])
    after = call(api, "filter_intervals", filter={"zones": ["Res"]})
    assert after["nPass"] < before["nPass"]
    assert after["wells"][0]["excluded"][0]["reason"] == "lateral"
    ignoring = call(api, "filter_intervals", filter={"zones": ["Res"], "applyExclusions": False})
    assert ignoring["nPass"] == before["nPass"] and ignoring["wells"][0]["excluded"] == []


def test_filter_intervals_give_runs_in_md(api):
    res = call(api, "filter_intervals", filter={"cutoffs": [{"curve": "INCL", "max": 60}]})
    (well,) = res["wells"]
    assert len(well["pass"]) == 1
    lo, hi = well["pass"][0]
    assert lo == 0.0 and 2190 < hi < 2210  # 60 degrees is reached two thirds through the build
    assert well["nPass"] < well["nTotal"] == 3301
    # a curve-specific exclusion only matters when that curve is asked for
    call(api, "set_exclusions", exclusions=[{"well": "H-1", "mdMin": 100, "mdMax": 200, "curves": ["SW"]}])
    assert len(call(api, "filter_intervals")["wells"][0]["pass"]) == 1
    sw = call(api, "filter_intervals", curve="SW")["wells"][0]["pass"]
    assert len(sw) == 2 and sw[0][1] == pytest.approx(99.5) and sw[1][0] == pytest.approx(200.5)
    assert call(api, "filter_intervals", wells=[])["wells"] == []
    assert "Unknown curve" in fail(api, "filter_intervals", curve="NOPE")


def test_position_uncertainty_settings_rescale_tvdunc(api):
    project = api.project
    base = float(project.wells["H-1"].data["TVDUNC"].iloc[-1])
    res = call(api, "set_position_uncertainty", inclinationDeg=0.3)
    assert res["positionUncertainty"] == {"inclinationDeg": 0.3, "depthFraction": 0.00056, "approxFraction": 0.1}
    doubled = float(project.wells["H-1"].data["TVDUNC"].iloc[-1])
    assert base < doubled < 2 * base  # only the inclination term doubles
    assert "0.3 deg" in project.curves["TVDUNC"].description
    assert "between 0 and 5" in fail(api, "set_position_uncertainty", inclinationDeg=50)


def test_well_geometry_summary_classifies_wells():
    api = Api()
    project = make_project()  # four vertical wells
    api.set_project(project)
    res = call(api, "well_geometry_summary")
    assert res["counts"] == {"vertical": 4, "deviated": 0, "highAngle": 0, "horizontal": 0}
    api.set_project(make_horizontal_project())
    (well,) = call(api, "well_geometry_summary")["wells"]
    assert well["type"] == "horizontal"
    assert well["metres"]["horizontal"] == pytest.approx(1000 + 300 * 10 / 90, abs=8)
    assert well["metres"]["vertical"] == pytest.approx(2000 + 300 * 15 / 90, abs=8)
    assert well["maxInclination"] == pytest.approx(90.0, abs=1e-6)
    assert 4.5 < well["maxTvdUncertainty"] < 5.0  # 0.22 deg x ~1190 m horizontal displacement
