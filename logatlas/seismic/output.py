"""Writing and reading synthetics: ``.npz`` (everything, numpy only) and SEG-Y (segyio, optional extra
``pip install logatlas[seismic]``). Used through :meth:`Synthetic.to_npz`, :meth:`Synthetic.load_npz`
and :meth:`Synthetic.to_segy`.

SEG-Y layout: one 3D post-stack file per batch element and stack, ``<stem>[_e<i>-<j>...]_s<stack>.sgy``
(``_e`` omitted without batch dims), traces inline by inline (inline = lattice i, crossline = lattice j),
IEEE float32 samples (format 5), SEG-Y revision 1. Trace headers: inline (189) and crossline (193)
numbers from the :class:`Lattice` (``inline0 + i inline_step``; 1, 2, ... without a lattice), CDP x / y
(181 / 185) and source x / y (73 / 77) in centimetres with scalar -100 (71), sample count (115), sample
interval (117), delay (109: the first sample in ms, or m in depth), CDP = trace number in the file.
Time domain: interval in microseconds. Depth domain: the same field holds the depth step in millimetres
(the usual convention for depth data). SEG-Y stores the delay as a whole number: a first sample that is not
a whole millisecond (metre) is rounded in the header (warned; the exact value is in the text header).
"""

from __future__ import annotations

import json
import math
import os
import warnings
from pathlib import Path

import numpy as np

from .geometry import Lattice, SeismicWarning

FORMAT = "logatlas.seismic.Synthetic/1"


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, float) and not math.isfinite(o):
        return str(o)
    return o


def to_npz(syn, path, *, compress: bool = False) -> Path:
    """Every field of ``syn`` in one ``.npz`` (``compress``: zlib, smaller and slower)."""
    path = Path(path)
    arrays = {"format": np.array(FORMAT), "axis": syn.axis, "domain": np.array(syn.domain), "x": syn.x, "y": syn.y,
              "stacks": np.array(syn.stacks, dtype=str), "batch_shape": np.array(syn.batch_shape, dtype=np.int64),
              "report": np.array(json.dumps(_jsonable(syn.report))),
              "lattice": np.array(json.dumps(syn.lattice.to_dict() if syn.lattice is not None else None))}
    if syn.data is not None:
        arrays["data"] = syn.data
    if syn.timeshift is not None:
        arrays["timeshift"] = syn.timeshift
        arrays["timeshift_base"] = syn.timeshift_base
    (np.savez_compressed if compress else np.savez)(path, **arrays)
    return path if path.suffix == ".npz" else path.with_name(path.name + ".npz")


def load_npz(path):
    """A :class:`Synthetic` from :func:`to_npz`."""
    from .synth import Synthetic

    with np.load(path, allow_pickle=False) as z:
        if str(z["format"]) != FORMAT:
            raise ValueError(f"{path}: not a {FORMAT} file")
        lat = json.loads(str(z["lattice"]))
        return Synthetic(z["data"] if "data" in z else None, z["axis"], str(z["domain"]), z["x"], z["y"],
                         [str(s) for s in z["stacks"]], json.loads(str(z["report"])),
                         tuple(int(v) for v in z["batch_shape"]),
                         z["timeshift"] if "timeshift" in z else None,
                         z["timeshift_base"] if "timeshift_base" in z else None,
                         Lattice(**lat) if lat is not None else None)


def _safe(label: str) -> str:
    return "".join(c if c.isalnum() or c in "-." else "_" for c in label)


def to_segy(syn, stem, *, elements=None, stacks=None, timeshift: bool = False) -> list[Path]:
    """SEG-Y files of ``syn`` (see the module docstring for the layout); ``elements`` (batch indices, default
    all) and ``stacks`` (labels or indices, default all) select what is written; ``timeshift=True`` also writes
    the time-shift volume (ms) as ``<stem>[_e..]_timeshift.sgy``. Returns the paths written."""
    try:
        import segyio
    except ImportError as exc:  # pragma: no cover - optional extra
        raise ImportError("SEG-Y output needs segyio: pip install 'logatlas[seismic]' (or segyio)") from exc
    if syn.data is None:
        raise ValueError("this Synthetic was streamed (data is None): write each element in batch_callback")
    stem = Path(stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    nx, ny = syn.x.shape
    lat = syn.lattice
    il = lat.inlines if lat is not None else np.arange(1, nx + 1)
    xl = lat.xlines if lat is not None else np.arange(1, ny + 1)
    step = float(syn.axis[1] - syn.axis[0]) if syn.axis.size > 1 else 0.004
    start = float(syn.axis[0])
    if syn.domain == "time":
        interval = int(round(step * 1e6))
        delay_v = start * 1e3
        samples = syn.axis * 1e3
        unit = "ms"
    else:
        interval = int(round(step * 1e3))
        delay_v = start
        samples = syn.axis.astype(np.float64)
        unit = "m"
    delay = int(round(delay_v))
    if abs(delay - delay_v) > 1e-6:
        warnings.warn(f"SEG-Y delay is a whole number of {unit}: the first sample {delay_v:.6g} {unit} is written as "
                      f"{delay} (exact value in the text header)", SeismicWarning, stacklevel=3)
    if abs(interval - (step * (1e6 if syn.domain == 'time' else 1e3))) > 1e-6:
        warnings.warn("the sample step is not a whole number of microseconds (millimetres): rounded in the headers",
                      SeismicWarning, stacklevel=3)
    ii, jj = np.meshgrid(np.arange(nx), np.arange(ny), indexing="ij")
    cx = np.round(syn.x * 100.0).astype(np.int64).ravel()
    cy = np.round(syn.y * 100.0).astype(np.int64).ravel()
    if np.abs(cx).max(initial=0) >= 2 ** 31 or np.abs(cy).max(initial=0) >= 2 ** 31:
        raise ValueError("coordinates too large for SEG-Y in centimetres")
    stack_idx = list(range(len(syn.stacks)))
    if stacks is not None:
        stack_idx = [syn.stacks.index(s) if isinstance(s, str) else int(s) for s in stacks]
    batch = syn.batch_shape
    elems = [tuple(e) for e in (elements if elements is not None else np.ndindex(*batch))] if batch else [()]
    paths = []

    def write(path, cube, what):
        spec = segyio.spec()
        spec.ilines = [int(v) for v in il]
        spec.xlines = [int(v) for v in xl]
        spec.samples = [float(v) for v in samples]
        spec.format = 5
        spec.sorting = 2  # inline sorting
        text = {1: "LOGATLAS SEISMIC SYNTHETIC (logatlas.seismic)", 2: what,
                3: f"DOMAIN {syn.domain.upper()} FIRST SAMPLE {delay_v:.9g} {unit.upper()} STEP "
                   f"{step * (1e3 if syn.domain == 'time' else 1.0):.9g} {unit.upper()}",
                4: "INLINE BYTE 189 CROSSLINE BYTE 193 CDP X 181 Y 185 SCALAR -100 (CM)",
                5: "LATTICE " + (f"X0 {lat.x0:.3f} Y0 {lat.y0:.3f} AZ {lat.azimuth:.6f} DX {lat.dx:g} DY {lat.dy:g}"
                                 if lat is not None else "NONE (TRACE POSITIONS ONLY)"),
                6: "SAMPLE INTERVAL FIELD: " + ("MICROSECONDS" if syn.domain == "time" else "MILLIMETRES (DEPTH)"),
                7: "METHOD " + str(syn.report.get("method", "")).upper()[:60]}
        with segyio.create(os.fspath(path), spec) as f:
            f.text[0] = segyio.tools.create_text_header(text)
            f.bin.update({segyio.BinField.Interval: interval, segyio.BinField.Samples: len(samples),
                          segyio.BinField.Format: 5, segyio.BinField.MeasurementSystem: 1,
                          segyio.BinField.SEGYRevision: 0x0100, segyio.BinField.SortingCode: 2})
            flat = np.ascontiguousarray(cube.reshape(nx * ny, -1), dtype=np.float32)
            T = segyio.TraceField
            for t in range(nx * ny):
                i, j = int(ii.ravel()[t]), int(jj.ravel()[t])
                f.header[t] = {T.TRACE_SEQUENCE_LINE: t + 1, T.TRACE_SEQUENCE_FILE: t + 1, T.CDP: t + 1,
                               T.INLINE_3D: int(il[i]), T.CROSSLINE_3D: int(xl[j]),
                               T.CDP_X: int(cx[t]), T.CDP_Y: int(cy[t]), T.SourceX: int(cx[t]), T.SourceY: int(cy[t]),
                               T.SourceGroupScalar: -100, T.TRACE_SAMPLE_COUNT: len(samples),
                               T.TRACE_SAMPLE_INTERVAL: interval, T.DelayRecordingTime: delay,
                               T.CoordinateUnits: 1}
            f.trace = flat

    for e in elems:
        tag = ("_e" + "-".join(str(v) for v in e)) if e else ""
        for s in stack_idx:
            path = stem.with_name(f"{stem.name}{tag}_s{_safe(syn.stacks[s])}.sgy")
            write(path, syn.data[e + (s,)], f"STACK {syn.stacks[s]} DEG ELEMENT {e if e else '-'}")
            paths.append(path)
        if timeshift and syn.timeshift is not None:
            path = stem.with_name(f"{stem.name}{tag}_timeshift.sgy")
            write(path, syn.timeshift[e] * 1e3, f"TIME SHIFT (MS) T_OWN - T_BASE ELEMENT {e if e else '-'}")
            paths.append(path)
    return paths
