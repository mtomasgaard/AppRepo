"""Grid work done faster must give the same numbers (docs/performance.md): cell corners
computed from the pillars against xtgeo's get_xyz_corners, and the response-cache bound."""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from logatlas.api import Api, endpoint
from logatlas.api import core as api_core
from logatlas.samples import data_dir

xtgeo = pytest.importorskip("xtgeo")
from logatlas.grid.model import _cell_corners, _cell_corners_xtgeo  # noqa: E402

GRIDS = [data_dir() / "drogon/grid/geogrid.roff", data_dir() / "volve/grid/volve.roff"]


@pytest.mark.parametrize("path", GRIDS, ids=lambda p: p.parent.parent.name)
def test_corners_match_xtgeo_bit_for_bit(path: Path):
    if not path.is_file():
        pytest.skip(f"{path} not present (scripts/fetch_sample_grids.py)")
    new = _cell_corners(xtgeo.grid_from_file(str(path)))
    old = _cell_corners_xtgeo(xtgeo.grid_from_file(str(path)))
    assert new[3] == old[3]
    for a, b in zip(new[:3], old[:3]):
        assert a.dtype == b.dtype and a.shape == b.shape
        np.testing.assert_array_equal(a, b)


def test_corners_of_a_box_grid_with_sloping_pillars():
    g = xtgeo.create_box_grid((4, 3, 5), origin=(1000.0, 2000.0, 1500.0), increment=(50.0, 40.0, 2.0), rotation=17.0)
    g._set_xtgformat2()
    g._coordsv[..., 3] += 7.5  # slope the pillars
    g._zcornsv[..., 1] += 0.3
    new = _cell_corners(g)
    old = _cell_corners_xtgeo(g)
    assert new[3] == old[3]
    for a, b in zip(new[:3], old[:3]):
        np.testing.assert_array_equal(a, b)


def test_response_cache_is_bounded_in_bytes(monkeypatch):
    @endpoint(name="_test_big_payload", cache=True)
    def _big(api, n: int = 1):
        return {"s": "x" * (n * 100_000)}

    try:
        monkeypatch.setenv("LOGATLAS_CACHE_MB", "1")
        api = Api()
        for n in range(1, 6):  # 0.1 .. 0.5 MB responses into a 1 MB cache
            assert json.loads(api.call("_test_big_payload", json.dumps({"n": n})))["ok"]
        assert api._cache_bytes <= 1e6 and len(api._cache) >= 1
        assert sum(len(v) for v in api._cache.values()) == api._cache_bytes
        api.call("_test_big_payload", json.dumps({"n": 3}))  # > a quarter of the budget: not kept
        assert api._cache_bytes == sum(len(v) for v in api._cache.values())
        api.invalidate()
        assert api._cache_bytes == 0 and not api._cache
    finally:
        api_core._REGISTRY.pop("_test_big_payload", None)
