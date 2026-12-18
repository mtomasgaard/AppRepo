"""Convert Eclipse / OPM binary output into a SimAtlas store (reader: ``resfo``, pure Python).

Reads ``<case>.EGRID``, ``.INIT``, ``.UNRST`` and ``.SMSPEC`` / ``.UNSMRY`` (unified files; the
formatted variants ``.FEGRID`` ... work as well). Memory stays bounded: restart arrays are streamed
step by step into memory-mapped files.

    python -m simatlas convert path/to/CASE.DATA out.simatlas            # new store
    python -m simatlas convert path/to/SENS1.DATA out.simatlas --append  # another run, same grid
"""

from __future__ import annotations

import datetime as _dt
import os
import re
from pathlib import Path
from typing import Callable

import numpy as np

from .. import store

UNDEF = -1e19  # Eclipse writes -1e20 for undefined values
_SKIP_STATIC_PREFIX = ("MULT", "MINPV", "TAB", "CON", "TRANNNC")
_SKIP_DYNAMIC_PREFIX = ("FLO", "FLR")
_SKIP_DYNAMIC_SUFFIX = ("QUIES",)
_WELL_TYPE = {1: "prod", 2: "oinj", 3: "winj", 4: "ginj"}
_UNITS = {1: "METRIC", 2: "FIELD", 3: "LAB", 4: "PVT-M"}

# INTEHEAD positions (0-based) used for well arrays and dates
IH_UNITS, IH_NWELLS, IH_NCWMAX, IH_PHASE = 2, 16, 17, 14
IH_NIWELZ, IH_NZWELZ, IH_NICONZ, IH_NXCONZ = 24, 27, 32, 34
# XCON items per connection (checked on Reek: they sum to WOPR / WWPR / WGPR; injection < 0)
XC_ORAT, XC_WRAT, XC_GRAT = 0, 1, 2
IH_DAY, IH_MONTH, IH_YEAR = 64, 65, 66


def _read():
    try:
        import resfo
    except ImportError as e:  # pragma: no cover
        raise store.StoreError("reading Eclipse files needs resfo: pip install resfo") from e
    return resfo


def _kw(k) -> str:
    return k.decode("ascii", "replace").strip() if isinstance(k, bytes) else str(k).strip()


def _strs(a) -> list[str]:
    return [(x.decode("ascii", "replace") if isinstance(x, bytes) else str(x)).strip() for x in np.asarray(a).reshape(-1)]


def case_files(case: str | os.PathLike) -> dict[str, Path]:
    """Find the result files of a case given its DATA file or base name."""
    p = Path(case)
    base = p.with_suffix("") if p.suffix.upper() in (".DATA", ".EGRID", ".FEGRID", ".UNRST", ".INIT", ".SMSPEC") else p
    out: dict[str, Path] = {}
    for key, exts in {
        "egrid": (".EGRID", ".FEGRID"), "init": (".INIT", ".FINIT"), "unrst": (".UNRST", ".FUNRST"),
        "smspec": (".SMSPEC", ".FSMSPEC"), "unsmry": (".UNSMRY", ".FUNSMRY"), "rft": (".RFT", ".FRFT"),
    }.items():
        for e in exts:
            for cand in (base.with_name(base.name + e), base.with_name(base.name + e.lower())):
                if cand.exists():
                    out[key] = cand
                    break
            if key in out:
                break
    if "egrid" not in out:
        raise store.StoreError(f"no EGRID file for case {base} (looked for {base.name}.EGRID / .FEGRID)")
    return out


# --------------------------------------------------------------------------------------------
# Grid
# --------------------------------------------------------------------------------------------


def read_egrid(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(coord (ny+1, nx+1, 6), zcorn (nz, ny, nx, 8), actnum (nz, ny, nx)) in world coordinates."""
    resfo = _read()
    kw: dict[str, np.ndarray] = {}
    for name, arr in resfo.read(str(path)):
        k = _kw(name)
        if k in ("GRIDHEAD", "COORD", "ZCORN", "ACTNUM", "MAPAXES", "GRIDUNIT") and k not in kw:
            kw[k] = arr
        if k == "ENDGRID":
            break  # the first (global) grid only; LGRs follow
    if "GRIDHEAD" not in kw or "COORD" not in kw or "ZCORN" not in kw:
        raise store.StoreError(f"{path.name}: not a corner-point EGRID (GRIDHEAD / COORD / ZCORN missing)")
    gh = np.asarray(kw["GRIDHEAD"])
    nx, ny, nz = int(gh[1]), int(gh[2]), int(gh[3])
    coord = np.asarray(kw["COORD"], dtype=np.float64).reshape(ny + 1, nx + 1, 6)
    z = np.asarray(kw["ZCORN"], dtype=np.float32).reshape(nz, 2, ny, 2, nx, 2)
    zcorn = np.ascontiguousarray(z.transpose(0, 2, 4, 1, 3, 5).reshape(nz, ny, nx, 8))
    if "ACTNUM" in kw:
        actnum = (np.asarray(kw["ACTNUM"]).reshape(nz, ny, nx) > 0).astype(np.uint8)
    else:
        actnum = np.ones((nz, ny, nx), dtype=np.uint8)
    unit = _strs(kw["GRIDUNIT"]) if "GRIDUNIT" in kw else []
    if "MAPAXES" in kw and not (len(unit) > 1 and unit[1].upper().startswith("MAP")):
        coord = apply_mapaxes(coord, np.asarray(kw["MAPAXES"], dtype=np.float64))
    return coord.astype(np.float64), zcorn, actnum


def apply_mapaxes(coord: np.ndarray, mapaxes: np.ndarray) -> np.ndarray:
    """Grid-local x, y -> map coordinates (MAPAXES: a point on the y axis, the origin, a point on the x axis)."""
    y1x, y1y, ox, oy, x1x, x1y = (float(v) for v in mapaxes[:6])
    ex = np.array([x1x - ox, x1y - oy])
    ey = np.array([y1x - ox, y1y - oy])
    nex, ney = np.linalg.norm(ex), np.linalg.norm(ey)
    if nex == 0 or ney == 0:
        return coord
    ex, ey = ex / nex, ey / ney
    out = coord.copy()
    for q in (0, 3):
        x, y = coord[..., q], coord[..., q + 1]
        out[..., q] = ox + x * ex[0] + y * ey[0]
        out[..., q + 1] = oy + x * ex[1] + y * ey[1]
    return out


# --------------------------------------------------------------------------------------------
# INIT
# --------------------------------------------------------------------------------------------


def read_init(path: Path, nactive: int, actnum_flat: np.ndarray) -> tuple[dict[str, np.ndarray], dict]:
    resfo = _read()
    props: dict[str, np.ndarray] = {}
    info: dict = {}
    for name, arr in resfo.read(str(path)):
        k = _kw(name)
        if k == "INTEHEAD" and "units" not in info:
            ih = np.asarray(arr)
            info["units"] = _UNITS.get(int(ih[IH_UNITS]), "METRIC")
            info["phase"] = int(ih[IH_PHASE])
            continue
        if not isinstance(arr, np.ndarray) or arr.dtype.kind not in "fi" or k in props:
            continue
        if k.startswith(_SKIP_STATIC_PREFIX):
            continue
        a = np.asarray(arr)
        if a.size == actnum_flat.size and a.size != nactive:
            a = a[actnum_flat]
        if a.size != nactive:
            continue
        if a.dtype.kind == "f":
            a = a.astype(np.float32)
            if np.all(a <= UNDEF):
                continue
            a = np.where(a <= UNDEF, np.nan, a).astype(np.float32)
        else:
            a = a.astype(np.int32)
        props[k] = a
    return props, info


# --------------------------------------------------------------------------------------------
# Restart
# --------------------------------------------------------------------------------------------


def _scan_unrst(path: Path):
    """First pass: report steps (dates, days) and the dynamic keywords present."""
    resfo = _read()
    steps: list[dict] = []
    names: dict[str, None] = {}
    for entry in resfo.lazy_read(str(path)):
        k = _kw(entry.read_keyword())
        if k == "SEQNUM":
            steps.append({"seqnum": int(np.asarray(entry.read_array())[0])})
        elif not steps:
            continue
        elif k == "INTEHEAD":
            ih = np.asarray(entry.read_array())
            steps[-1]["date"] = _dt.date(int(ih[IH_YEAR]), int(ih[IH_MONTH]), int(ih[IH_DAY]))
            steps[-1]["phase"] = int(ih[IH_PHASE])
        elif k == "DOUBHEAD":
            steps[-1]["days"] = float(np.asarray(entry.read_array())[0])
        else:
            names.setdefault(k, None)
    return steps, list(names)


def _want_dynamic(k: str) -> bool:
    return not (k.startswith(_SKIP_DYNAMIC_PREFIX) or k.endswith(_SKIP_DYNAMIC_SUFFIX))


def convert_restart(path: Path, out: Path, run_id: str, nactive: int, active_index: np.ndarray,
                    nx: int, ny: int, progress: Callable[[str, float], None] | None = None):
    """Stream UNRST into ``runs/<run_id>/dynamic`` and return (dates, days, wells, connections)."""
    import pandas as pd

    resfo = _read()
    steps, names = _scan_unrst(path)
    nsteps = len(steps)
    if nsteps == 0:
        raise store.StoreError(f"{path.name}: no report steps")
    writers: dict[str, store.DynamicWriter] = {}
    seen: dict[str, np.ndarray] = {}
    wells_rows: list[dict] = []
    conn_rows: list[tuple] = []
    t = -1
    cur: dict[str, np.ndarray] = {}

    def flush_step(t: int, cur: dict[str, np.ndarray]):
        if t < 0:
            return
        phase = steps[t].get("phase", 7)
        if "SOIL" not in cur and "SWAT" in cur and phase in (1, 3, 5, 7):
            so = 1.0 - cur["SWAT"] - (cur["SGAS"] if "SGAS" in cur else 0.0)
            cur["SOIL"] = np.clip(so, 0.0, 1.0).astype(np.float32)
        for k, a in cur.items():
            w = writers.get(k)
            if w is None:
                w = store.DynamicWriter(out, run_id, k, nsteps)
                # steps before a keyword first appears stay NaN
                for s in range(t):
                    w[s] = np.full(nactive, np.nan, dtype=np.float32)
                writers[k] = w
            w[t] = a
            seen[k] = np.ones(1)
        for k, w in writers.items():
            if k not in cur:
                w[t] = np.full(nactive, np.nan, dtype=np.float32)

    ih = iwel = zwel = icon = xcon = None
    for entry in resfo.lazy_read(str(path)):
        k = _kw(entry.read_keyword())
        if k == "SEQNUM":
            if t >= 0:
                _wells_of_step(t, ih, iwel, zwel, icon, xcon, active_index, nx, ny, wells_rows, conn_rows)
            flush_step(t, cur)
            t += 1
            cur = {}
            ih = iwel = zwel = icon = xcon = None
            if progress:
                progress("restart", t / nsteps)
            continue
        if t < 0:
            continue
        if k == "INTEHEAD":
            ih = np.asarray(entry.read_array())
        elif k == "IWEL":
            iwel = np.asarray(entry.read_array())
        elif k == "ZWEL":
            zwel = entry.read_array()
        elif k == "ICON":
            icon = np.asarray(entry.read_array())
        elif k == "XCON":
            xcon = np.asarray(entry.read_array())
        elif _want_dynamic(k):
            a = entry.read_array()
            if isinstance(a, np.ndarray) and a.dtype.kind == "f" and a.size == nactive:
                a = a.astype(np.float32)
                a[a <= UNDEF] = np.nan
                cur[k] = a
    _wells_of_step(t, ih, iwel, zwel, icon, xcon, active_index, nx, ny, wells_rows, conn_rows)
    flush_step(t, cur)
    for w in writers.values():
        w.close()
    dates = [s.get("date") for s in steps]
    days = [s.get("days", 0.0) for s in steps]
    wells = pd.DataFrame(wells_rows, columns=["step", "well", "type", "open", "head_i", "head_j"])
    conns = pd.DataFrame(conn_rows, columns=["step", "well", "i", "j", "k", "active", "open", "order",
                                             "orat", "wrat", "grat"])
    if conns.empty or conns[["orat", "wrat", "grat"]].isna().all().all():
        conns = conns.drop(columns=["orat", "wrat", "grat"])
    return dates, days, wells, conns


def _wells_of_step(t, ih, iwel, zwel, icon, xcon, active_index, nx, ny, wells_rows, conn_rows):
    if ih is None or iwel is None or zwel is None:
        return
    nw = int(ih[IH_NWELLS])
    if nw <= 0:
        return
    niw, nzw, nic, ncw = int(ih[IH_NIWELZ]), int(ih[IH_NZWELZ]), int(ih[IH_NICONZ]), int(ih[IH_NCWMAX])
    iw = iwel.reshape(nw, niw)
    names = _strs(zwel)
    has_icon = icon is not None and icon.size >= nw * ncw * nic
    ic = icon[: nw * ncw * nic].reshape(nw, ncw, nic) if has_icon else None
    nxc = int(ih[IH_NXCONZ]) if ih.size > IH_NXCONZ else 0
    xc = xcon[: nw * ncw * nxc].reshape(nw, ncw, nxc) if (xcon is not None and nxc > XC_GRAT
                                                              and xcon.size >= nw * ncw * nxc) else None
    for w in range(nw):
        name = names[w * nzw] if w * nzw < len(names) else f"W{w + 1}"
        wtype = _WELL_TYPE.get(int(iw[w, 6]), "unknown")
        wopen = int(iw[w, 10]) > 0 if niw > 10 else True
        wells_rows.append({"step": t, "well": name, "type": wtype, "open": wopen,
                           "head_i": int(iw[w, 0]) - 1, "head_j": int(iw[w, 1]) - 1})
        if ic is None:
            continue
        nconn = int(iw[w, 4])
        for c in range(min(nconn, ncw)):
            row = ic[w, c]
            i, j, k = int(row[1]) - 1, int(row[2]) - 1, int(row[3]) - 1
            if i < 0 or j < 0 or k < 0:
                continue
            g = (k * ny + j) * nx + i
            a = int(active_index[g]) if g < active_index.size else -1
            rates = (float(xc[w, c, XC_ORAT]), float(xc[w, c, XC_WRAT]), float(xc[w, c, XC_GRAT])) \
                if xc is not None else (np.nan, np.nan, np.nan)
            conn_rows.append((t, name, i, j, k, a, int(row[5]) > 0, c) + rates)


# --------------------------------------------------------------------------------------------
# RFT
# --------------------------------------------------------------------------------------------


def read_rft(path: Path):
    """RFT / PLT file -> DataFrame (well, date, i, j, k 0-based, depth, pressure, swat, sgas).
    Each record block starts with TIME; WELLETC item 1 is the well name."""
    import pandas as pd

    resfo = _read()
    rows: list[dict] = []
    cur: dict = {}

    def flush():
        if not cur or "PRESSURE" not in cur or "DEPTH" not in cur or "DATE" not in cur:
            return
        d = cur["DATE"]
        date = pd.Timestamp(year=int(d[2]), month=int(d[1]), day=int(d[0]))
        well = _strs(cur.get("WELLETC", ["", "?"]))[1]
        n = len(cur["PRESSURE"])
        cols = {c: np.asarray(cur[c]).reshape(-1)[:n] for c in ("CONIPOS", "CONJPOS", "CONKPOS", "DEPTH",
                                                                "PRESSURE", "SWAT", "SGAS") if c in cur}
        for r in range(n):
            rows.append({"well": well, "date": date,
                         "i": int(cols["CONIPOS"][r]) - 1 if "CONIPOS" in cols else -1,
                         "j": int(cols["CONJPOS"][r]) - 1 if "CONJPOS" in cols else -1,
                         "k": int(cols["CONKPOS"][r]) - 1 if "CONKPOS" in cols else -1,
                         "depth": float(cols["DEPTH"][r]), "pressure": float(cols["PRESSURE"][r]),
                         "swat": float(cols["SWAT"][r]) if "SWAT" in cols else np.nan,
                         "sgas": float(cols["SGAS"][r]) if "SGAS" in cols else np.nan})

    for entry in resfo.lazy_read(str(path)):
        k = _kw(entry.read_keyword())
        if k == "TIME":
            flush()
            cur = {}
        if k in ("DATE", "WELLETC", "CONIPOS", "CONJPOS", "CONKPOS", "DEPTH", "PRESSURE", "SWAT", "SGAS"):
            cur[k] = entry.read_array()
    flush()
    return pd.DataFrame(rows, columns=["well", "date", "i", "j", "k", "depth", "pressure", "swat", "sgas"])


# --------------------------------------------------------------------------------------------
# Summary
# --------------------------------------------------------------------------------------------


def vector_name(kw: str, wg: str, num: int, nx: int, ny: int) -> str | None:
    """Eclipse summary key -> SimAtlas vector name (None to drop)."""
    wg = wg.strip()
    dummy = wg in ("", ":+:+:+:+")
    c = kw[:1]

    def ijk(n: int) -> str:
        n -= 1
        k = n // (nx * ny)
        r = n - k * nx * ny
        j = r // nx
        i = r - j * nx
        return f"{i + 1},{j + 1},{k + 1}"

    if kw in ("TIME", "DAY", "MONTH", "YEAR", "YEARS"):
        return None
    if c == "L":  # local grids
        return None
    if c == "W":
        return None if dummy else f"{kw}:{wg}"
    if c == "G":
        return None if dummy else f"{kw}:{wg}"
    if c == "C":
        return None if dummy or num <= 0 else f"{kw}:{wg}:{ijk(num)}"
    if c == "B":
        return None if num <= 0 else f"{kw}:{ijk(num)}"
    if c == "R":
        return None if num <= 0 else f"{kw}:{num}"
    if c == "A":
        return f"{kw}:{num}" if num > 0 else kw
    if c == "S":
        return None if dummy else f"{kw}:{wg}:{num}"
    return kw


def read_summary(smspec: Path, unsmry: Path):
    """(DataFrame with DATE, DAYS and vectors, units dict)."""
    import pandas as pd

    resfo = _read()
    spec: dict[str, np.ndarray] = {}
    for name, arr in resfo.read(str(smspec)):
        spec[_kw(name)] = arr
    kws = _strs(spec["KEYWORDS"])
    wgs = _strs(spec["NAMES"] if "NAMES" in spec else spec["WGNAMES"])
    nums = np.asarray(spec.get("NUMS", np.zeros(len(kws), dtype=np.int32)))
    units = _strs(spec["UNITS"]) if "UNITS" in spec else [""] * len(kws)
    dimens = np.asarray(spec["DIMENS"])
    nx, ny = int(dimens[1]), int(dimens[2])
    sd = np.asarray(spec["STARTDAT"])
    start = _dt.datetime(int(sd[2]), int(sd[1]), int(sd[0]), *(int(v) for v in sd[3:5])) if sd.size >= 5 \
        else _dt.datetime(int(sd[2]), int(sd[1]), int(sd[0]))
    rows: list[np.ndarray] = []
    for name, arr in resfo.read(str(unsmry)):
        if _kw(name) == "PARAMS":
            rows.append(np.asarray(arr, dtype=np.float32))
    if not rows:
        raise store.StoreError(f"{unsmry.name}: no summary data")
    data = np.vstack(rows)
    try:
        itime = kws.index("TIME")
    except ValueError:
        raise store.StoreError(f"{smspec.name}: no TIME vector") from None
    days = data[:, itime].astype(np.float64)
    cols: dict[str, np.ndarray] = {}
    uout: dict[str, str] = {}
    for c, (kw, wg, num, u) in enumerate(zip(kws, wgs, nums, units)):
        name = vector_name(kw, wg, int(num), nx, ny)
        if name is None or name in cols:
            continue
        cols[name] = data[:, c]
        if u:
            uout[name] = u
    df = pd.DataFrame(cols)
    df.insert(0, "DAYS", days)
    df.insert(0, "DATE", pd.Timestamp(start) + pd.to_timedelta(days, unit="D"))
    return df, uout, start


# --------------------------------------------------------------------------------------------
# Whole case
# --------------------------------------------------------------------------------------------


def convert(case: str | os.PathLike, out: str | os.PathLike, *, name: str | None = None,
            run_id: str | None = None, run_name: str | None = None, append: bool = False,
            overwrite: bool = False, crs: str | None = None, ensemble: str | None = None,
            realization: int | None = None, progress: Callable[[str, float], None] | None = None) -> Path:
    """Convert one Eclipse / OPM case. With ``append`` the case becomes another run of an existing
    store (its grid must have the same dimensions and active cells). ``ensemble`` / ``realization``
    tag the run as a realisation of an ensemble (see :func:`convert_ensemble`)."""
    files = case_files(case)
    base = files["egrid"].with_suffix("").name
    rid = run_id or _run_id(base)
    out = Path(out)
    coord, zcorn, actnum = read_egrid(files["egrid"])
    nz, ny, nx = actnum.shape
    flat = actnum.reshape(-1) > 0
    nactive = int(flat.sum())
    if append:
        m = store._read_manifest(out)
        g = m.get("grid") or {}
        if (g.get("nx"), g.get("ny"), g.get("nz"), g.get("nactive")) != (nx, ny, nz, nactive):
            raise store.StoreError(f"{base}: grid {nx}x{ny}x{nz} ({nactive} active) differs from the store's {g}")
    else:
        store.create_project(out, name or base, crs=crs, overwrite=overwrite)
        store.write_grid(out, coord, zcorn, actnum)
    if progress:
        progress("grid", 1.0)
    info: dict = {}
    if "init" in files:
        props, info = read_init(files["init"], nactive, flat)
        if not append:
            for k, v in props.items():
                store.write_static(out, k, v)
            m = store._read_manifest(out)
            m["units"] = info.get("units", "METRIC")
            store._write_manifest(out, m)
    if progress:
        progress("init", 1.0)
    active_index = np.full(flat.size, -1, dtype=np.int32)
    active_index[flat] = np.arange(nactive, dtype=np.int32)
    dates: list = []
    days: list = []
    wells = conns = None
    if "unrst" in files:
        dates, days, wells, conns = convert_restart(files["unrst"], out, rid, nactive, active_index, nx, ny, progress)
    summary = units = None
    start = None
    if "smspec" in files and "unsmry" in files:
        summary, units, start = read_summary(files["smspec"], files["unsmry"])
    if not dates and summary is not None:
        dates = [summary["DATE"].iloc[0]]
    store.write_run(out, rid, dates=dates, name=run_name or base, summary=summary, wells=wells,
                    connections=conns, start=start or (dates[0] if dates else None), units=units,
                    extra={"source": str(files["egrid"].with_suffix("")), "restart_days": days,
                           **({"ensemble": ensemble, "realization": None if realization is None else int(realization)}
                              if ensemble else {})})
    if "rft" in files:
        rft = read_rft(files["rft"])
        if not rft.empty:
            store.write_rft(out, rid, rft)
    return out


_REAL = re.compile(r"realization-(\d+)", re.IGNORECASE)


def ensemble_cases(pattern: str) -> list[tuple[int, Path]]:
    """Cases matching a glob (``.../realization-*/iter-0/eclipse/model/CASE.DATA``), each with its
    realisation number: from a ``realization-N`` folder in the path (the FMU / ERT layout), else the
    position in name order."""
    import glob

    paths = sorted(Path(x) for x in glob.glob(str(Path(pattern).expanduser()), recursive=True))
    out = []
    for n, path in enumerate(paths):
        m = _REAL.search(str(path))
        out.append((int(m.group(1)) if m else n, path))
    return sorted(out)


def convert_ensemble(pattern: str, out: str | os.PathLike, *, ensemble: str, name: str | None = None,
                     append: bool = False, overwrite: bool = False, crs: str | None = None,
                     progress: Callable[[str, float], None] | None = None) -> Path:
    """Convert every case matching ``pattern`` as realisations of ``ensemble`` (run ids
    ``<ensemble>-r000``...). The first case writes the grid unless ``append``; every case must share it."""
    cases = ensemble_cases(pattern)
    if not cases:
        raise store.StoreError(f"no case matches {pattern}")
    for n, (real, path) in enumerate(cases):
        rid = f"{_run_id(ensemble)}-r{real:03d}"

        def prog(stage: str, f: float, n=n, real=real):
            if progress:
                progress(f"realisation {real} ({n + 1}/{len(cases)}) {stage}", (n + f) / len(cases))

        convert(path, out, name=name, run_id=rid, run_name=f"{ensemble} r{real}", append=append or n > 0,
                overwrite=overwrite and n == 0 and not append, crs=crs, ensemble=ensemble, realization=real,
                progress=prog)
    return Path(out)


def _run_id(base: str) -> str:
    keep = "".join(c if (c.isalnum() or c in "-_") else "_" for c in base)
    return keep or "run"
