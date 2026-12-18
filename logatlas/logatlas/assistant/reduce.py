"""Result reduction: what a tool returns is made small before a language model sees it.

* binary arrays (the app's ``{"$nd": ...}`` encoding, see ``logatlas/encoding.py``) become their
  shape, dtype, count of values, min / max / mean and a short head - never the samples;
* long lists keep their first rows and say how many there were;
* floats are rounded to 5 significant digits, long strings are cut;
* the encoded text has a byte cap (setting ``resultBytes``): over it the tables are cut further,
  and as a last resort the text itself, with a note saying so.
"""

from __future__ import annotations

import base64
import json
import math
from typing import Any

import numpy as np

_DT = {"f4": "<f4", "f8": "<f8", "i4": "<i4", "i2": "<i2", "u1": "u1", "u4": "<u4"}
HEAD = 6
MAX_STR = 600


def decode_nd(obj: Any) -> Any:
    """The app's JSON with every ``$nd`` payload decoded to a numpy array (for chart / tool code
    that needs the values; never sent to a model as is)."""
    if isinstance(obj, dict):
        if "$nd" in obj and len(obj) == 1:
            p = obj["$nd"]
            arr = np.frombuffer(base64.b64decode(p["b64"]), dtype=_DT[p["dtype"]])
            return arr.reshape(p["shape"]) if p.get("shape") else arr
        return {k: decode_nd(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [decode_nd(v) for v in obj]
    return obj


def round_sig(x: float, sig: int = 5) -> float | int | None:
    if x is None or not math.isfinite(x):
        return None
    if x == 0:
        return 0
    if float(x).is_integer() and abs(x) < 1e15:
        return int(x)
    return float(f"{x:.{sig}g}")


def summarise_array(arr: np.ndarray) -> dict:
    a = np.asarray(arr)
    out: dict = {"array": {"dtype": str(a.dtype), "shape": list(a.shape), "n": int(a.size)}}
    if a.size and np.issubdtype(a.dtype, np.number):
        f = a.astype(float).ravel()
        ok = np.isfinite(f)
        info = out["array"]
        info["nMissing"] = int((~ok).sum())
        if ok.any():
            v = f[ok]
            info["min"], info["max"], info["mean"] = round_sig(v.min()), round_sig(v.max()), round_sig(v.mean())
        info["head"] = [round_sig(x) for x in f[:HEAD]]
    return out


def reduce_value(obj: Any, rows: int = 40) -> Any:
    """Compact, model-friendly copy of a JSON-able result (``$nd`` encoded or decoded)."""
    if isinstance(obj, np.ndarray):
        return summarise_array(obj)
    if isinstance(obj, dict):
        if "$nd" in obj and len(obj) == 1:
            return summarise_array(decode_nd(obj))
        return {k: reduce_value(v, rows) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        if len(obj) > 12 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in obj):
            return summarise_array(np.asarray(obj, dtype=float))  # a long plain number list
        items = [reduce_value(v, rows) for v in obj[:rows]]
        if len(obj) > rows:
            items.append({"_truncated": f"{len(obj) - rows} more of {len(obj)}"})
        return items
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        return round_sig(float(obj))
    if isinstance(obj, str) and len(obj) > MAX_STR:
        return obj[:MAX_STR] + f"... [{len(obj)} characters]"
    return obj


def to_text(obj: Any, max_bytes: int, rows: int = 40) -> tuple[str, dict]:
    """Reduce and encode ``obj`` within ``max_bytes`` (UTF-8). Returns the text and
    ``{bytes, truncated, rows}``."""
    if isinstance(obj, str):
        text, truncated = obj, False
    else:
        text = ""
        truncated = False
        for r in (rows, max(5, rows // 2), max(5, rows // 4), 5, 2):
            text = json.dumps(reduce_value(obj, r), separators=(",", ":"), ensure_ascii=False, default=str)
            if len(text.encode()) <= max_bytes:
                truncated = r < rows
                rows = r
                break
        else:
            truncated = True
    raw = text.encode()
    if len(raw) > max_bytes:
        note = f" ... [cut at {max_bytes} bytes of {len(raw)}: ask for less, e.g. fewer curves or a zone]"
        text = raw[: max(0, max_bytes - len(note.encode()))].decode("utf-8", errors="ignore") + note
        truncated = True
    return text, {"bytes": len(text.encode()), "truncated": truncated, "rows": rows}
