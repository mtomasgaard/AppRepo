"""Computed grid properties: registration, removal and export."""

from __future__ import annotations

import json

import numpy as np
import pytest

xtgeo = pytest.importorskip("xtgeo")

from logatlas.api import Api  # noqa: E402
from logatlas.grid.model import GridError, GridModel, GridProp  # noqa: E402
from logatlas.model import Project  # noqa: E402


def box(nx=4, ny=3, nz=2) -> GridModel:
    xgrid = xtgeo.create_box_grid((nx, ny, nz), origin=(1000.0, 2000.0, 1500.0), increment=(50.0, 50.0, 2.0))
    actnum = np.ones((nx, ny, nz), dtype=np.int32)
    actnum[0, 0, 0] = 0
    xgrid.set_actnum(xtgeo.GridProperty(xgrid, name="ACTNUM", values=actnum, discrete=True))
    return GridModel(xgrid, name="box")


def test_add_property_registers_and_blanks_inactive_cells():
    model = box()
    values = np.arange(24, dtype=float).reshape(4, 3, 2)
    prop = model.add_property("PHIT_SIM", values, curve="PHIT", meta={"method": "kriging"})
    assert prop.origin == "computed" and prop.meta == {"method": "kriging"} and prop.file is None
    assert np.isnan(prop.values[0, 0, 0]) and prop.values[3, 2, 1] == 23.0
    info = next(p for p in model.summary()["properties"] if p["name"] == "PHIT_SIM")
    assert info["origin"] == "computed" and info["curve"] == "PHIT" and info["nDefined"] == 23
    assert model.prop_for_curve("PHIT") is prop
    # masked input and replacement
    masked = np.ma.masked_array(np.ones((4, 3, 2)), mask=np.zeros((4, 3, 2), dtype=bool))
    masked.mask[1, 1, 1] = True
    assert np.isnan(model.add_property("PHIT_SIM", masked).values[1, 1, 1])
    with pytest.raises(GridError):
        model.add_property("PHIT_SIM", values, replace=False)
    with pytest.raises(GridError):
        model.add_property("BAD", np.zeros((2, 2, 2)))
    with pytest.raises(GridError):
        model.add_property(" ", values)
    model.remove_property("PHIT_SIM")
    assert "PHIT_SIM" not in model.props
    with pytest.raises(GridError):
        model.remove_property("PHIT_SIM")


@pytest.mark.parametrize("fmt, suffix", [("roff", ".roff"), ("grdecl", ".grdecl")])
def test_export_round_trips_through_xtgeo(tmp_path, fmt, suffix):
    model = box()
    values = np.linspace(0.05, 0.35, 24).reshape(4, 3, 2)
    values[2, 1, 0] = np.nan  # an undefined active cell
    model.add_property("poro_model_1", values)
    path = model.export_property("poro_model_1", str(tmp_path / f"out{suffix}"))
    name = "poro_model_1" if fmt == "roff" else "PORO_MOD"  # Eclipse keywords: upper case, 8 characters
    back = xtgeo.gridproperty_from_file(path, fformat=fmt, name=name, grid=model.xgrid)
    got = np.ma.filled(back.values.astype(float), np.nan)
    defined = model.active & np.isfinite(values)
    assert np.allclose(got[defined], values[defined], atol=1e-5)
    if fmt == "grdecl":
        assert got[2, 1, 0] == 0.0  # Eclipse needs a number in every cell


def test_export_discrete_keeps_codes(tmp_path):
    model = box()
    facies = np.zeros((4, 3, 2))
    facies[2:, :, :] = 1
    model.add_property("FACIES_SIM", facies, discrete=True, codes={0: "Shale", 1: "Sand"})
    path = model.export_property("FACIES_SIM", str(tmp_path / "facies.roff"))
    back = xtgeo.gridproperty_from_file(path, name="FACIES_SIM", grid=model.xgrid)
    assert back.isdiscrete and back.codes[1] == "Sand"
    assert int(np.ma.filled(back.values, -1)[3, 2, 1]) == 1


def test_property_endpoints(tmp_path):
    api = Api()
    project = Project("p", path=str(tmp_path))
    project.grid = box()
    api.set_project(project)
    project.grid.add_prop(GridProp("PORO", np.full((4, 3, 2), 0.2, dtype=np.float32)))
    project.grid.add_property("SIM", np.full((4, 3, 2), 0.25))

    def call(method, **params):
        return json.loads(api.call(method, json.dumps(params)))

    res = call("grid_property_export", name="SIM", path="exports/sim.grdecl")
    assert res["ok"] and res["result"]["format"] == "grdecl"
    assert (tmp_path / "exports" / "sim.grdecl").read_text().lstrip().startswith("SIM")
    assert call("grid_property_export", name="NOPE", path="x.roff")["error"]["kind"] == "user"
    summary = call("grid_property_remove", name="SIM")["result"]
    assert [p["name"] for p in summary["properties"]] == ["PORO"]
    assert summary["properties"][0]["origin"] == "file"
    assert call("grid_property_remove", name="SIM")["error"]["kind"] == "user"
