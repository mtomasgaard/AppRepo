"""JSON encoding shared by every transport (pywebview bridge, stdio bridge).

Two rules keep the wire format safe and compact:

* Non-finite floats (NaN / inf) become ``null`` - plain ``json.dumps`` would emit
  ``NaN`` which ``JSON.parse`` rejects.
* numpy arrays wrapped with :func:`nd` travel as base64 little-endian binary::

      {"$nd": {"dtype": "f4", "shape": [1200], "b64": "..."}}

  The frontend decodes these into typed arrays (NaN is preserved inside the
  binary payload, so missing samples survive). Use ``nd()`` for anything longer
  than a few hundred numbers; short lists can stay plain JSON.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import math
from typing import Any

import numpy as np

# dtype tags understood by the frontend decoder
_DTYPES = {"f4": "<f4", "f8": "<f8", "i4": "<i4", "i2": "<i2", "u1": "u1", "u4": "<u4"}


class NDArray:
    """Marker wrapper: serialise this array as a binary ``$nd`` payload."""

    __slots__ = ("array", "dtype")

    def __init__(self, array: Any, dtype: str = "f4"):
        if dtype not in _DTYPES:
            raise ValueError(f"unsupported nd dtype {dtype!r}; use one of {sorted(_DTYPES)}")
        self.array = np.asarray(array)
        self.dtype = dtype


def nd(array: Any, dtype: str = "f4") -> NDArray:
    """Wrap ``array`` for binary transport. ``dtype`` is one of f4, f8, i4, i2, u1, u4."""
    return NDArray(array, dtype)


def _encode_nd(obj: NDArray) -> dict:
    arr = np.ascontiguousarray(obj.array, dtype=_DTYPES[obj.dtype])
    return {
        "$nd": {
            "dtype": obj.dtype,
            "shape": list(arr.shape),
            "b64": base64.b64encode(arr.tobytes()).decode("ascii"),
        }
    }


def to_jsonable(obj: Any) -> Any:
    """Recursively convert ``obj`` to plain JSON-safe Python structures."""
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if isinstance(obj, NDArray):
        return _encode_nd(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return f if math.isfinite(f) else None
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [to_jsonable(v) for v in obj.tolist()]
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return to_jsonable(dataclasses.asdict(obj))
    # pandas objects, without importing pandas at module import time
    if hasattr(obj, "to_dict") and hasattr(obj, "columns"):  # DataFrame -> list of row dicts
        return to_jsonable(obj.to_dict(orient="records"))
    if hasattr(obj, "tolist"):  # Series / Index / numpy scalars
        return to_jsonable(obj.tolist())
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    if hasattr(obj, "__fspath__"):
        return str(obj)
    raise TypeError(f"cannot serialise {type(obj).__name__} to JSON")


def dumps(obj: Any) -> str:
    return json.dumps(to_jsonable(obj), allow_nan=False, separators=(",", ":"))
