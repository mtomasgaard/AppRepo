"""RMS ASCII well format (``.rmswell``, ``.w``, ``.rmsw``) - read and write.

Layout::

    1.0                                  version
    Unknown                              well type / free text
    55_33-A-4 463256.9 5930542.3 49.0    name, wellhead x, y, [rkb]
    3                                    number of logs
    MDepth UNK lin                       one line per log: name, unit, scale ...
    PHIT UNK lin
    Zone DISC 1 Valysar 2 Therys         ... or name DISC code label code label ...
    463256.9 5930542.3 -49.0 0.0 -999 -999   rows: X Y Z log1 log2 ...

Z is TVDSS **positive down** (the Drogon wells start at Z = -rkb at MD 0);
-999 marks missing values.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .raw import RawCurve, RawWell, clean_well_name

MD_LOG_NAMES = ("MDEPTH", "MD", "M_MDEPTH", "MDEPTH_M", "MEASDEPTH")
NULL = -999.0


def read_rms_well(path: str | Path) -> RawWell:
    path = Path(path)
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    pos = 0

    def next_line() -> str:
        nonlocal pos
        while pos < len(lines) and not lines[pos].strip():
            pos += 1
        if pos >= len(lines):
            raise ValueError(f"{path.name}: unexpected end of RMS well header")
        line = lines[pos]
        pos += 1
        return line

    next_line()  # version
    next_line()  # well type
    head = next_line().split()
    if len(head) < 3:
        raise ValueError(f"{path.name}: bad RMS well header line (expected 'name x y [rkb]')")
    # the name may contain spaces: the last 2-3 tokens are numbers
    nums = []
    while head and len(nums) < 3:
        try:
            nums.insert(0, float(head[-1]))
            head.pop()
        except ValueError:
            break
    if len(nums) < 2:
        raise ValueError(f"{path.name}: bad RMS well header line")
    if len(nums) == 2:
        x, y, rkb = nums[0], nums[1], None
    else:
        x, y, rkb = nums
    name = " ".join(head) or path.stem
    nlogs = int(next_line().split()[0])
    log_defs: list[tuple[str, str, dict[int, str] | None]] = []
    for _ in range(nlogs):
        tok = next_line().split()
        lname = tok[0]
        if len(tok) > 1 and tok[1].upper() == "DISC":
            codes: dict[int, str] = {}
            rest = tok[2:]
            for i in range(0, len(rest) - 1, 2):
                try:
                    codes[int(float(rest[i]))] = rest[i + 1]
                except ValueError:
                    continue
            log_defs.append((lname, "", codes))
        else:
            unit = tok[1] if len(tok) > 1 and tok[1].upper() not in ("UNK", "UNKNOWN") else ""
            log_defs.append((lname, unit, None))
    data_text = "\n".join(lines[pos:])
    arr = np.loadtxt(data_text.splitlines(), dtype=float, ndmin=2) if data_text.strip() else np.zeros((0, 3 + nlogs))
    if arr.shape[1] < 3 + nlogs:
        raise ValueError(f"{path.name}: data rows have {arr.shape[1]} columns, expected {3 + nlogs}")
    arr[np.isclose(arr, NULL)] = np.nan
    px, py, pz = arr[:, 0], arr[:, 1], arr[:, 2]
    curves: dict[str, RawCurve] = {}
    md = None
    for i, (lname, unit, codes) in enumerate(log_defs):
        v = arr[:, 3 + i].copy()
        if md is None and lname.upper() in MD_LOG_NAMES:
            md = v
            continue
        curves[lname] = RawCurve(v, unit=unit, codes=codes)
    rw = RawWell(name=clean_well_name(name), md=np.zeros(0), curves=curves, x=x, y=y, kb=rkb, source=str(path))
    if md is None or not np.isfinite(md).any():
        # measured depth = along-hole length from the depth reference
        seg = np.sqrt(np.diff(px) ** 2 + np.diff(py) ** 2 + np.diff(pz) ** 2) if len(px) else np.zeros(0)
        start = (pz[0] + (rkb or 0.0)) if len(pz) else 0.0
        md = start + np.r_[0.0, np.nancumsum(seg)]
        rw.notes.append(f"{path.name}: no MD log; MD computed along the well path")
    rw.md = md
    rw.pos_x, rw.pos_y, rw.pos_tvdss = px, py, pz
    rw.sort_and_dedupe()
    return rw


def write_rms_well(
    path: str | Path,
    name: str,
    x: float,
    y: float,
    rkb: float,
    px: np.ndarray,
    py: np.ndarray,
    tvdss: np.ndarray,
    logs: dict[str, tuple[np.ndarray, dict[int, str] | None]],
    well_type: str = "Unknown",
) -> None:
    """Write an RMS ASCII well. ``logs`` maps name -> (values, codes or None), in file order."""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("1.0\n")
        fh.write(f"{well_type}\n")
        fh.write(f"{name} {x:.3f} {y:.3f} {rkb:.4f}\n")
        fh.write(f"{len(logs)}\n")
        for lname, (_, codes) in logs.items():
            if codes is not None:
                fh.write(f"{lname} DISC " + " ".join(f"{k} {v}" for k, v in sorted(codes.items())) + "\n")
            else:
                fh.write(f"{lname} UNK lin\n")
        cols = [np.asarray(px), np.asarray(py), np.asarray(tvdss)] + [np.asarray(v, dtype=float) for v, _ in logs.values()]
        discrete = [False, False, False] + [c is not None for _, c in logs.values()]
        for i in range(len(px)):
            parts = []
            for j, col in enumerate(cols):
                v = col[i]
                if not np.isfinite(v):
                    parts.append("-999")
                elif discrete[j]:
                    parts.append(str(int(round(v))))
                elif j < 2:
                    parts.append(f"{v:.3f}")
                else:
                    parts.append(f"{v:.5g}" if j > 3 else f"{v:.4f}")
            fh.write(" ".join(parts) + "\n")
