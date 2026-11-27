#!/usr/bin/env python
"""Benchmark the LogAtlas engine the way the UI drives it.

    python scripts/bench.py --sample drogon                       # quick regression check
    python scripts/bench.py --project ~/fields/MyField --out res.json --md res.md
    python scripts/bench.py --project F --transport stdio --only stats.,map.

Each *scenario* is the set of calls one view fires on open or on one interaction
(recorded from the real UI with the e2e harness: method names and parameter shapes are
the frontend's). A scenario runs three times:

* **cold**   - the first time in the session (variant 0: the UI's default parameters);
* **warm**   - the same interaction with *new* parameters (variant 1: another zone, curve,
  cutoff, well, seed ...), so no cached response can answer it: what the user waits for
  after changing a control;
* **cached** - variant 1 again: answered from the engine's response cache.

Transports: ``inproc`` calls :meth:`Api.call` directly (JSON encoding included, like the
desktop bridge); ``stdio`` runs ``python -m logatlas --stdio`` as a child process and sends
each wave of a scenario at once, as the UI does (so encoding, transport, the worker pool and
the GIL are in the number). Per call it records the server time, the round trip and the
response size; per scenario the wall time and the peak resident memory of the engine process
(Linux: VmHWM, reset before each scenario; elsewhere the process peak).

Also measured: interpreter start-up to the first answer, opening the project (first open,
re-open in the same process, open in a fresh process), opening from DataFrames in-process
(the project's tables through ``logatlas.from_frames``) and opening the columnar folder
saved from it in a fresh process, and, over stdio, a brush drag: a burst of marking updates
40 ms apart, as the plot dock sends them, timed until the last answer.

Output: ``--out`` JSON (all numbers) and ``--md`` Markdown table (also printed).
State-changing scenarios (a modelling run) come last, as they invalidate caches.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

Params = dict[str, Any]
Call = tuple[str, Any]  # (method, params dict | callable(results of earlier waves) -> params)


# ------------------------------------------------------------------ memory probes
def _status(pid: int | str = "self") -> dict[str, int]:
    out = {}
    try:
        with open(f"/proc/{pid}/status") as fh:
            for line in fh:
                if line.startswith(("VmRSS", "VmHWM")):
                    k, v = line.split(":")
                    out[k] = int(v.split()[0]) * 1024
    except OSError:
        pass
    return out


def reset_peak(pid: int | str = "self") -> None:
    try:
        with open(f"/proc/{pid}/clear_refs", "w") as fh:
            fh.write("5")
    except OSError:
        pass


def peak_rss(pid: int | str = "self") -> int | None:
    s = _status(pid)
    if "VmHWM" in s:
        return s["VmHWM"]
    if pid == "self":
        import resource

        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r if sys.platform == "darwin" else r * 1024
    return None


def rss(pid: int | str = "self") -> int | None:
    return _status(pid).get("VmRSS")


# ---------------------------------------------------------------------- transports
@dataclass
class Reply:
    method: str
    ok: bool
    server_ms: float | None
    rtt_ms: float
    bytes: int
    error: str | None = None
    result: Any = None


def _parse(method: str, text: str, t0: float, keep: bool) -> Reply:
    rtt = (time.perf_counter() - t0) * 1000
    env = json.loads(text)
    err = None if env.get("ok") else f"{env['error']['kind']}: {env['error']['message'][:300]}"
    return Reply(method, bool(env.get("ok")), env.get("ms"), rtt, len(text.encode()), err, env.get("result") if keep else None)


class EngineDied(RuntimeError):
    """The stdio engine process ended while answering (e.g. killed when out of memory)."""


class InProc:
    name = "inproc"

    def __init__(self) -> None:
        from logatlas.api import Api
        from logatlas.api.core import warm_up

        self.api = Api()
        warm_up()  # as the app and the stdio bridge do at start: endpoints, then the compiled kernels
        self.pid: int | str = "self"

    def wave(self, calls: list[tuple[str, Params]], keep: bool) -> list[Reply]:
        out = []
        for method, params in calls:
            t0 = time.perf_counter()
            out.append(_parse(method, self.api.call(method, json.dumps(params)), t0, keep))
        return out

    def close(self) -> None:
        """Drop the project so the next transport measures a process that does not hold it too."""
        from logatlas.api.core import release_memory

        self.api.project = None
        self.api.state.clear()
        self.api.invalidate()
        release_memory()


class Stdio:
    name = "stdio"

    def __init__(self, python: str) -> None:
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        self.t_spawn = time.perf_counter()
        self.proc = subprocess.Popen([python, "-m", "logatlas", "--stdio"], cwd=str(REPO), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, text=True, bufsize=1)
        self.pid = self.proc.pid
        self._next = 0
        self._waiting: dict[int, tuple[threading.Event, list]] = {}
        self._lock = threading.Lock()
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self) -> None:
        for line in self.proc.stdout:  # type: ignore[union-attr]
            try:
                rid = json.loads(line[: line.index(",")] + "}")["id"]
            except (ValueError, KeyError):
                continue
            with self._lock:
                w = self._waiting.pop(rid, None)
            if w:
                w[1].append((time.perf_counter(), line))
                w[0].set()

    def send(self, method: str, params: Params) -> tuple[int, threading.Event, list, float]:
        with self._lock:
            self._next += 1
            rid = self._next
            ev, box = threading.Event(), []
            self._waiting[rid] = (ev, box)
        t0 = time.perf_counter()
        self.proc.stdin.write(json.dumps({"id": rid, "method": method, "params": params}) + "\n")  # type: ignore[union-attr]
        self.proc.stdin.flush()  # type: ignore[union-attr]
        return rid, ev, box, t0

    def wave(self, calls: list[tuple[str, Params]], keep: bool, timeout: float = 3600) -> list[Reply]:
        sent = [(m, *self.send(m, p)) for m, p in calls]
        out = []
        for method, _, ev, box, t0 in sent:
            deadline = time.perf_counter() + timeout
            while not ev.wait(0.5):
                if self.proc.poll() is not None:
                    raise EngineDied(f"engine process exited with code {self.proc.returncode} "
                                     f"({'killed - out of memory?' if self.proc.returncode in (-9, 137) else 'crashed'})")
                if time.perf_counter() > deadline:
                    break
            if not ev.is_set():
                out.append(Reply(method, False, None, timeout * 1000, 0, "timeout"))
                continue
            t1, line = box[0]
            env_text = "{" + line[line.index(",") + 1:]
            r = _parse(method, env_text, t0, keep)
            r.rtt_ms = (t1 - t0) * 1000
            out.append(r)
        return out

    def close(self) -> None:
        try:
            self.proc.stdin.close()  # type: ignore[union-attr]
            self.proc.wait(30)
        except Exception:  # noqa: BLE001
            self.proc.kill()


# ---------------------------------------------------------------------- scenarios
@dataclass
class Scenario:
    name: str
    view: str
    what: str
    waves: Callable[[dict, int], list[list[Call]]]  # (context, variant) -> waves of calls
    budget_ms: float | None = None  # warm budget at tier L over stdio (docs/performance.md)
    needs_grid: bool = False
    mutates: bool = False


def _flt(ctx: dict, v: int, **extra) -> Params:
    """The global filter as the UI sends it; variant v > 0 moves a cutoff (a filter change)."""
    f: Params = {"zones": list(ctx["focus"])} if ctx["focus"] else {}
    cut = []
    if v > 0 and ctx["vsh"]:
        cut.append({"curve": ctx["vsh"], "max": round(0.62 - 0.02 * v, 3)})
    if cut:
        f["cutoffs"] = cut
    f.update(extra)
    return f


def _stats_calls(ctx: dict, flt: Params, curve: str | None = None) -> list[Call]:
    c = curve or ctx["curve"]
    perm = ctx["perm"]
    calls: list[Call] = [
        ("statistics", {"curves": [c], "groupBy": "zone", "weighted": True, "filter": flt}),
        ("histogram", {"curve": c, "groupBy": "zone", "weighted": True, "log": False, "filter": flt}),
        ("raincloud", {"curve": c, "groupBy": "zone", "log": False, "weighted": True, "maxPoints": 500, "filter": flt}),
        ("filter_intervals", {"filter": flt, "wells": ctx["wells"], "curve": c}),
    ]
    if curve is None:
        calls += [
            ("crossplot", {"x": c, "y": perm or ctx["curve2"], "color": "zone", "groupBy": "zone", "logX": False,
                           "logY": bool(perm), "fit": "none", "weighted": True, "filter": flt}),
            ("correlation_matrix", {"curves": ctx["corr"], "coefficient": "pearson", "log": [perm] if perm else [],
                                    "weighted": True, "filter": flt}),
            ("zone_table", {"curves": ctx["corr"][:3], "net": [], "filter": flt}),
        ]
    return calls


def _marking(ctx: dict, lo: float) -> Params:
    return {"groups": [{"key": f"range:{ctx['curve']}", "include": [{"kind": "range", "curve": ctx["curve"], "min": lo}], "exclude": []}]}


def _keep(flt: Params, marking: Params) -> Params:
    return {**flt, "selections": [*flt.get("selections", []), {"mode": "keep", "marking": marking}]}


def _marking_calls(ctx: dict, v: int, marking: Params) -> list[Call]:
    flt = _flt(ctx, 0)
    keep = _keep(flt, marking)
    lo, hi = ctx["curve_range"]
    return [
        ("marking_intervals", {"marking": marking, "filter": flt}),
        ("histogram", {"curve": ctx["curve"], "groupBy": "none", "weighted": True, "log": False, "bins": 40,
                       "range": [lo, hi], "filter": keep}),
        ("crossplot", {"x": ctx["curve"], "y": ctx["perm"] or ctx["curve2"], "color": "zone", "logX": False,
                       "logY": bool(ctx["perm"]), "maxPoints": 6000, "filter": keep}),
    ]


def _lasso(ctx: dict, v: int) -> Params:
    lo, hi = ctx["curve_range"]
    a, b = lo + (hi - lo) * (0.45 + 0.05 * v), lo + (hi - lo) * 0.9
    pts = [[a, 1.0], [b, 1.0], [b, 1000.0], [a, 1000.0]] if ctx["perm"] else [[a, 0], [b, 0], [b, 1], [a, 1]]
    return {"groups": [{"key": "xy", "include": [{"kind": "polygon", "x": ctx["curve"], "y": ctx["perm"] or ctx["curve2"],
                                                   "logY": bool(ctx["perm"]), "points": pts}], "exclude": []}]}


def _grid_waves(ctx: dict, v: int) -> list[list[Call]]:
    g = ctx["grid"]
    zones = g["zones"][:3]
    calls: list[Call] = [("grid_summary", {})]
    for z in zones:
        calls.append(("grid_compare", {"property": ctx["prop"], "curve": ctx["prop_curve"], "filter": {"zones": [z]}, "bins": 5}))
    calls += [
        ("grid_blocked_wells", {"curves": [ctx["prop_curve"]], "filter": {} if v == 0 else _flt(ctx, v)}),
        ("grid_compare", {"property": ctx["prop"], "curve": ctx["prop_curve"], "filter": _flt(ctx, v), "bins": 40}),
        ("grid_layer", {"property": ctx["prop"], "k": min(11 + 7 * v, g["nlay"])}),
    ]
    for z in zones:
        calls.append(("grid_vertical_profile", {"property": ctx["prop"], "zone": z, "filter": {} if v == 0 else _flt(ctx, v)}))
        calls.append(("vertical_trend", {"curve": ctx["prop_curve"], "zone": z, "filter": {} if v == 0 else _flt(ctx, v),
                                          "nLayers": g["layers"].get(z, 10)}))
    return [calls]


def _modeling_waves(ctx: dict, v: int) -> list[list[Call]]:
    zone = ctx["grid"]["zones"][0]
    fac = ctx["facies"]
    base: Params = {"zone": zone, "filter": {}, "curve": fac or ctx["curve"], "kind": "facies" if fac else "continuous"}

    def params(prev: list[list[Reply]]) -> Params:
        p = dict(prev[0][0].result["params"])
        p["seed"] = 1 + v
        return p

    return [
        [("modeling_defaults", base)],
        [("modeling_preview", lambda prev: {"params": params(prev), "axis": "k", "index": _mid_k(prev), "realization": 0}),
         ("modeling_data", lambda prev: {"params": params(prev)})],
    ]


def _mid_k(prev: list[list[Reply]]) -> int:
    """A K layer inside the modelled box (1-based, as the UI sends it)."""
    kr = (prev[0][0].result.get("simbox") or {}).get("kRange") or [1, 1]
    return int((int(kr[0]) + int(kr[-1])) // 2)


def _run_waves(ctx: dict, v: int) -> list[list[Call]]:
    zone = ctx["grid"]["zones"][0]
    base: Params = {"zone": zone, "filter": {}, "curve": ctx["prop_curve"], "kind": "continuous"}
    return [[("modeling_defaults", base)],
            [("modeling_run", lambda prev: {"params": {**prev[0][0].result["params"], "seed": 1 + v}, "name": f"BENCH_{v}"})]]


def _volumes(ctx: dict, v: int) -> list[list[Call]]:
    def vol(prev: list[list[Reply]]) -> Params:
        c = json.loads(json.dumps(prev[0][0].result["contacts"]))
        d = c.setdefault("default", {})
        if d.get("fwl") is None:
            d["fwl"] = ctx["fwl"]
            d.setdefault("hydrocarbon", "oil")
        d["fwl"] = float(d["fwl"]) + 5.0 * v
        return {"porosity": ctx["prop"], "contactRule": "partial", "contacts": c, "groupBy": ["zone"]}

    return [[("sat_setup", {})], [("simready_volumetrics", vol)]]


SCENARIOS: list[Scenario] = [
    Scenario("map.open", "map", "Map view opens: paths, wells' zone values, zone tables, spacing, kriged map", lambda c, v: [[
        ("trajectories", {"maxPointsPerWell": 800}),
        ("wells_curve", {"curve": c["curve"], "filter": {"zones": [c["zone_v"][v]]}}),
        ("filter_summary", {"filter": _flt(c, 0)}),
        ("zone_table", {"curves": [c["curve"]], "filter": {"zones": [c["zone_v"][v]]}}),
        ("zone_table", {"curves": ["INCL", "TVDUNC"], "filter": {"zones": [c["zone_v"][v]]}}),
        ("well_spacing", {"zone": c["zone_v"][v], "filter": _flt(c, 0)}),
        ("interpolate_map", {"variable": "mean", "zone": c["zone_v"][v], "curve": c["curve"], "filter": _flt(c, 0),
                             "algorithm": "kriging", "trendOrder": 0}),
    ] + ([("grid_outline", {})] if c["grid"] else [])], budget_ms=1000),
    Scenario("map.kriging", "map", "Kriged zone-average map alone, with a linear trend (zone change)", lambda c, v: [[
        ("interpolate_map", {"variable": "mean", "zone": c["zone_v"][v], "curve": c["curve"], "filter": _flt(c, 0),
                             "algorithm": "kriging", "trendOrder": 1})]], budget_ms=1000),
    Scenario("logs.open", "logs", "Log viewer: one well, all curves", lambda c, v: [[
        ("well_logs", {"well": c["big_wells"][v], "curves": c["all_curves"], "maxSamples": 1500}),
        ("filter_intervals", {"filter": _flt(c, 0), "wells": [c["big_wells"][v]]})]], budget_ms=300),
    Scenario("logs.correlation10", "logs", "Correlation panel of 10 wells", lambda c, v: [[
        *[("well_logs", {"well": w, "curves": c["corr"][:4], "maxSamples": 3000}) for w in c["wells10"][v]],
        ("filter_intervals", {"filter": _flt(c, 0), "wells": c["wells10"][v]})]], budget_ms=1000),
    Scenario("stats.open", "statistics", "Statistics view opens (7 cards); warm = a cutoff change", lambda c, v: [
        _stats_calls(c, _flt(c, v)) + [("filter_summary", {"filter": _flt(c, v)})]], budget_ms=300),
    Scenario("stats.zone", "statistics", "Zone filter change", lambda c, v: [
        _stats_calls(c, _flt(c, 0, zones=[c["zone_v"][v + 1]]))], budget_ms=300),
    Scenario("stats.curve", "statistics", "Curve change (statistics, histogram, raincloud, intervals)", lambda c, v: [
        _stats_calls(c, _flt(c, 0), curve=c["curve_v"][v])], budget_ms=300),
    Scenario("quality.rule", "filter", "Data-quality rule (inclination <= 60, then 55)", lambda c, v: [
        _stats_calls(c, _flt(c, 0, cutoffs=[{"curve": "INCL", "max": 60 - 5 * v}]))
        + [("filter_summary", {"filter": _flt(c, 0, cutoffs=[{"curve": "INCL", "max": 60 - 5 * v}])})]], budget_ms=300),
    Scenario("well.toggle", "filter", "Toggle one well off in the filter", lambda c, v: [
        _stats_calls(c, _flt(c, 0, wells=[w for w in c["wells"] if w != c["big_wells"][v]]))], budget_ms=300),
    Scenario("marking.brush", "dock", "Histogram brush: marking runs + marked histogram + marked crossplot", lambda c, v: [
        _marking_calls(c, v, _marking(c, c["curve_q"][v]))], budget_ms=300),
    Scenario("marking.lasso", "dock", "Crossplot lasso", lambda c, v: [_marking_calls(c, v, _lasso(c, v))], budget_ms=300),
    Scenario("spatial.open", "spatial", "Spatial view: variogram map, horizontal + vertical variograms (fitted), anisotropy",
             lambda c, v: [[
                 ("variogram_map", {"curve": c["curve"], "zone": c["zone_v"][v], "filter": _flt(c, 0), "transform": "none",
                                    "standardize": False, "nLayers": 10}),
                 ("variogram", {"curve": c["curve"], "zone": c["zone_v"][v], "filter": _flt(c, 0), "direction": "horizontal",
                                "transform": "none", "standardize": False, "nLayers": 10, "perWell": False}),
                 ("variogram", {"curve": c["curve"], "zone": c["zone_v"][v], "filter": _flt(c, 0), "direction": "vertical",
                                "transform": "none", "standardize": False, "coordinate": "tvdss", "perWell": True}),
                 ("anisotropy", {"curve": c["curve"], "zone": c["zone_v"][v], "filter": _flt(c, 0), "transform": "none",
                                 "standardize": False, "nLayers": 10})]], budget_ms=1000),
    Scenario("variogram.fit", "spatial", "One fitted horizontal variogram, normal-score transform (zone change)", lambda c, v: [[
        ("variogram", {"curve": c["curve"], "zone": c["zone_v"][v], "filter": _flt(c, 0), "direction": "horizontal",
                       "transform": "nscore", "standardize": False, "nLayers": 10, "perWell": False})]], budget_ms=1000),
    Scenario("view3d.open", "3d", "3D view: paths, INCL/TVDUNC along wells, grid shell mesh", lambda c, v: [[
        ("trajectories", {}),
        ("wells_curve", {"curve": "INCL", "maxPointsPerWell": 800}),
        ("wells_curve", {"curve": "TVDUNC", "maxPointsPerWell": 800}),
    ] + ([("grid_mesh", {"property": c["prop"], "kRange": c["krange_v"][v]}), ("grid_summary", {})] if c["grid"] else [])],
             budget_ms=1000),
    Scenario("gridqc.open", "gridqc", "Grid QC: compare, blocked wells, profiles, a layer, vertical trends", _grid_waves,
             budget_ms=1000, needs_grid=True),
    Scenario("modeling.preview", "modeling", "Modelling: defaults, then a K-slice preview and the data panel (seed change)",
             _modeling_waves, budget_ms=3000, needs_grid=True),
    Scenario("volumes", "simready", "Volumetrics with the saturation set-up (FWL what-if)", _volumes, budget_ms=3000,
             needs_grid=True),
    Scenario("workflow.status", "chain", "Model chain status", lambda c, v: [[("workflow_status", {"filter": _flt(c, v)})]],
             budget_ms=300),
    Scenario("modeling.run", "modeling", "One modelling step into the grid (state-changing)", _run_waves, budget_ms=3000,
             needs_grid=True, mutates=True),
    Scenario("workflow.after", "chain", "Model chain status with modelled properties in it (content fingerprints)",
             lambda c, v: [[("workflow_status", {"filter": _flt(c, v + 2)})]], budget_ms=300),
]


# ---------------------------------------------------------------------- context
def build_context(summary: dict, api_call: Callable[[str, Params], Reply]) -> dict:
    """Choose zones, curves, wells and grid inputs for the scenarios from the project itself."""
    curves = [c["name"] for c in summary["curves"]]
    cont = [c["name"] for c in summary["curves"] if c.get("kind") != "discrete" and c.get("family") != "geometry"]
    fam = {c["name"]: c.get("family") for c in summary["curves"]}

    def pick(*names, family=None):
        for n in names:
            if n in curves:
                return n
        return next((c for c in cont if fam.get(c) == family), None) if family else None

    curve = pick("PHIT", "PHIE", family="porosity") or cont[0]
    perm = pick("KLOGH", family="perm")
    vsh = pick("VSH", family="vsh")
    others = [c for c in cont if c != curve]
    corr = [c for c in [curve, perm, pick("SW", family="sw"), vsh, pick("RHOB", family="density"), pick("GR")] if c][:5]
    zones = [z["name"] for z in summary["zones"]]
    focus = summary.get("focusZones") or []
    wells_info = summary["wells"]
    wells = [w["name"] for w in wells_info]
    by_size = sorted(wells_info, key=lambda w: -(w.get("nSamples") or w.get("samples") or 0))
    big = [w["name"] for w in by_size] or wells
    stats = api_call("statistics", {"curves": [curve], "groupBy": "none", "weighted": True, "filter": {}})
    st = stats.result
    q = None
    try:
        row = st["overall"]["stats"][curve]
        q = (float(row["min"]), float(row["max"]), float(row["p10"]), float(row["p90"]))
    except Exception:  # noqa: BLE001 - fall back to display hints
        meta = next(c for c in summary["curves"] if c["name"] == curve)
        q = (meta.get("displayMin") or 0.0, meta.get("displayMax") or 1.0, 0.1, 0.3)
    rng = (q[0], q[1])
    ctx = {
        "curves": curves, "all_curves": [c for c in curves if fam.get(c) != "zone"][:30], "curve": curve, "perm": perm,
        "vsh": vsh, "curve2": others[0] if others else curve, "corr": corr,
        "curve_v": [c for c in corr[1:] + others if c][:3] or [curve] * 3,
        "zones": zones, "focus": focus, "zone_v": (focus or zones)[:1] + [z for z in zones if z not in (focus or zones)[:1]][:3],
        "wells": wells, "big_wells": big[:3], "wells10": [wells[:10], wells[10:20] or wells[:10]],
        "curve_range": rng, "curve_q": [q[2], (q[2] + q[3]) / 2],
        "facies": "FACIES" if "FACIES" in curves else None, "grid": None, "fwl": None,
    }
    while len(ctx["zone_v"]) < 3:
        ctx["zone_v"].append(ctx["zone_v"][-1] if ctx["zone_v"] else None)
    g = summary.get("grid")
    if g:
        props = g.get("properties") or []
        cont_props = [p for p in props if not p.get("discrete")]
        cont_props = [p for p in props if p.get("kind") != "discrete"]
        prop = next((p for p in cont_props if p.get("curve") == curve), cont_props[0] if cont_props else props[0])
        gz = [z["name"] for z in g.get("zones") or []]
        layers = {z["name"]: int(z.get("nLayers") or (z["k1"] - z["k0"] + 1) if "k1" in z else 10) for z in g.get("zones") or []}
        nlay = int(g["dimensions"][2])
        z1 = (g.get("zones") or [{}])[min(1, len(gz) - 1)] if gz else {}
        ctx["grid"] = {"zones": gz or [None], "layers": layers, "nlay": nlay}
        ctx["prop"], ctx["prop_curve"] = prop["name"], prop.get("curve") or curve
        kr1 = [int(z1["k0"]), int(z1["k1"])] if "k0" in z1 and "k1" in z1 else [1, max(1, nlay // 2)]
        ctx["krange_v"] = [[1, nlay], kr1]
        b = summary.get("bounds") or {}
        ctx["fwl"] = float(b.get("zmax") or 2000.0) - 0.25 * (float(b.get("zmax") or 0) - float(b.get("zmin") or 0))
    return ctx


# ---------------------------------------------------------------------- runner
def resolve(calls: list[Call], prev: list[list[Reply]]) -> list[tuple[str, Params]]:
    return [(m, p(prev) if callable(p) else p) for m, p in calls]


def _resolved(wave: list[Call], prev: list[list[Reply]]) -> list[tuple[str, Params]]:
    try:
        return resolve(wave, prev)
    except Exception:  # noqa: BLE001 - shown as skipped in the calls
        return []


def run_scenario(t, sc: Scenario, ctx: dict, v: int) -> dict:
    waves = sc.waves(ctx, v)
    prev: list[list[Reply]] = []
    t0 = time.perf_counter()
    for w in waves:
        try:
            calls = resolve(w, prev)
        except Exception as exc:  # noqa: BLE001 - a dependency failed
            prev.append([Reply("(chain)", False, None, 0, 0, f"skipped: {type(exc).__name__}: {exc}")])
            break
        prev.append(t.wave(calls, keep=True))
    wall = (time.perf_counter() - t0) * 1000
    replies = [r for w in prev for r in w]
    return {
        "wall_ms": round(wall, 1),
        "calls": [{"method": r.method, "ms": r.server_ms, "rtt_ms": round(r.rtt_ms, 1), "bytes": r.bytes, "ok": r.ok,
                   "error": r.error} for r in replies],
        "sent": [[[m, p] for m, p in _resolved(w, prev)] for w in waves[:len(prev)]],  # what was asked, exactly
        "bytes": sum(r.bytes for r in replies),
        "max_bytes": max((r.bytes for r in replies), default=0),
        "errors": [f"{r.method}: {r.error}" for r in replies if not r.ok],
    }


def open_project(t, args) -> tuple[dict, dict]:
    params = {"path": str(Path(args.project).resolve())} if args.project else {"id": args.sample}
    method = "open_project" if args.project else "open_sample"
    reset_peak(t.pid)
    out: dict[str, Any] = {}
    r = t.wave([(method, params)], keep=True)[0]
    if not r.ok:
        raise SystemExit(f"cannot open the project: {r.error}")
    out["open_ms"] = round(r.rtt_ms, 1)
    out["open_bytes"] = r.bytes
    summary = t.wave([("project_summary", {})], keep=True)[0].result
    if summary.get("gridDeclared") and not summary.get("grid") and not args.no_grid:
        g = t.wave([("grid_load", {})], keep=False)[0]
        out["grid_load_ms"] = round(g.rtt_ms, 1)
        out["grid_error"] = g.error
        summary = t.wave([("project_summary", {})], keep=True)[0].result
    out["rss_after_open"] = rss(t.pid)
    out["peak_rss_open"] = peak_rss(t.pid)
    if args.reopen:
        r2 = t.wave([(method, params)], keep=False)[0]
        out["reopen_ms"] = round(r2.rtt_ms, 1)
        if summary.get("grid"):
            g = t.wave([("grid_load", {})], keep=False)[0]
            out["grid_reload_ms"] = round(g.rtt_ms, 1)
        out["rss_after_reopen"] = rss(t.pid)
    return out, summary


def bench_transport(kind: str, args, scenarios: list[Scenario]) -> dict:
    res: dict[str, Any] = {"transport": kind, "scenarios": []}
    if kind == "inproc":
        t0 = time.perf_counter()
        t = InProc()
        t.wave([("ping", {})], keep=False)
        res["startup_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    else:
        t = Stdio(args.python)
        t.wave([("ping", {})], keep=False)
        res["startup_ms"] = round((time.perf_counter() - t.t_spawn) * 1000, 1)
    try:
        o, summary = open_project(t, args)
        res.update(o)
        res["project"] = {"name": summary.get("name"), "wells": len(summary.get("wells") or []),
                          "samples": sum(int(w.get("nSamples") or 0) for w in summary.get("wells") or []),
                          "zones": len(summary.get("zones") or []), "curves": len(summary.get("curves") or []),
                          "grid": (summary.get("grid") or {}).get("dimensions")}
        ctx = build_context(summary, lambda m, p: t.wave([(m, p)], keep=True)[0])
        for sc in scenarios:
            if sc.needs_grid and not ctx["grid"]:
                continue
            entry: dict[str, Any] = {"name": sc.name, "view": sc.view, "what": sc.what, "budget_ms": sc.budget_ms}
            reset_peak(t.pid)
            base = rss(t.pid)
            try:
                for phase, v in (("cold", 0), ("warm", 1), ("cached", 1)):
                    if phase == "cached" and sc.mutates:
                        continue
                    entry[phase] = run_scenario(t, sc, ctx, v)
                    pk = peak_rss(t.pid)
            except EngineDied as exc:
                # record what happened, start a new engine and carry on with the next scenario
                failed = {"wall_ms": None, "calls": [], "bytes": 0, "max_bytes": 0, "errors": [f"ENGINE DIED: {exc}"]}
                for phase in ("cold", "warm", "cached"):
                    entry.setdefault(phase, failed)
                entry["died"] = str(exc)
                entry["peak_rss"] = locals().get("pk")
                res["scenarios"].append(entry)
                print(f"  [{kind}] {sc.name:20} ENGINE DIED: {exc}", file=sys.stderr, flush=True)
                t.close()
                t = Stdio(args.python)
                t.wave([("ping", {})], keep=False)
                open_project(t, args)
                continue
            pk = peak_rss(t.pid)
            entry["peak_rss"] = pk
            entry["peak_rss_delta"] = (pk - base) if pk and base else None
            res["scenarios"].append(entry)
            print(f"  [{kind}] {sc.name:20} cold {entry['cold']['wall_ms']:9.0f} ms  warm {entry['warm']['wall_ms']:9.0f} ms  "
                  f"max resp {entry['cold']['max_bytes'] / 1e6:7.2f} MB  peak {((pk or 0) / 1e9):5.2f} GB"
                  + (f"  ERR {entry['cold']['errors'][:1]}" if entry["cold"]["errors"] else ""), file=sys.stderr, flush=True)
        if kind == "stdio" and "marking.brush" in [s.name for s in scenarios]:
            res["drag"] = brush_drag(t, ctx)
        res["rss_end"] = rss(t.pid)
    finally:
        t.close()
    return res


def brush_drag(t: "Stdio", ctx: dict, n: int = 10, spacing_ms: float = 40.0) -> dict:
    """A histogram brush dragged across the axis: n marking updates 40 ms apart (the plot dock's
    debounce), each firing the three marking calls. Measures how long after the LAST update its
    answers arrive - superseded requests are not cancelled, so they queue in front of it."""
    lo, hi = ctx["curve_range"]
    pending = []
    t_first = time.perf_counter()
    for i in range(n):
        m = _marking(ctx, lo + (hi - lo) * (0.3 + 0.03 * i))
        for meth, p in _marking_calls(ctx, 0, m):
            pending.append((i, meth, *t.send(meth, p)))
        time.sleep(spacing_ms / 1000)
    t_last = max(x[5] for x in pending if x[0] == n - 1)
    done = []
    for i, meth, _, ev, box, t0 in pending:
        ev.wait(3600)
        done.append((i, box[0][0]))
    last_answer = max(tt for i, tt in done if i == n - 1)
    return {"updates": n, "spacing_ms": spacing_ms, "calls": len(pending),
            "last_update_answered_ms": round((last_answer - t_last) * 1000, 1),
            "all_answered_ms": round((max(tt for _, tt in done) - t_first) * 1000, 1)}


def fresh_reopen(args) -> dict:
    """Open the project in a brand-new engine process (what a restart of the app costs)."""
    t = Stdio(args.python)
    try:
        t.wave([("ping", {})], keep=False)
        start = round((time.perf_counter() - t.t_spawn) * 1000, 1)
        params = {"path": str(Path(args.project).resolve())} if args.project else {"id": args.sample}
        r = t.wave([("open_project" if args.project else "open_sample", params)], keep=False)[0]
        return {"startup_ms": start, "open_ms": round(r.rtt_ms, 1), "rss": rss(t.pid)}
    finally:
        t.close()


FRAMES_PROBE = r"""
import json, sys, time, warnings
sys.path.insert(0, sys.argv[1])
import logatlas
from logatlas.api import Api
from logatlas.io.project import load_project

def rss():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS"):
            return int(line.split()[1]) * 1024
    return None

source = load_project(sys.argv[2]) if sys.argv[2] != "-" else None
frames = logatlas.to_frames(source)
del source
import gc; gc.collect()
before = rss()
t0 = time.perf_counter()
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    project = logatlas.from_frames(**frames)
t1 = time.perf_counter()
api = Api()
api.set_project(project)
r = json.loads(api.call("project_summary", "{}"))
t2 = time.perf_counter()
del frames
gc.collect()
out = {"from_frames_ms": round((t1 - t0) * 1000, 1), "first_answer_ms": round((t2 - t0) * 1000, 1),
       "rss_with_frames": before, "rss_after": rss(), "ok": r["ok"]}
if len(sys.argv) > 3:
    t3 = time.perf_counter()
    logatlas.save(project, sys.argv[3])
    out["save_ms"] = round((time.perf_counter() - t3) * 1000, 1)
print(json.dumps(out))
"""


def frames_open(args, folder: str | None) -> dict:
    """Open from DataFrames, in-process: the project's tables (``logatlas.to_frames``) through
    ``from_frames`` and ``Api.set_project`` to the first answer; then, with ``folder``, saved
    there as a columnar folder (run in a child process so this one stays small)."""
    cmd = [args.python, "-c", FRAMES_PROBE, str(REPO), str(Path(args.project).resolve())] + ([folder] if folder else [])
    r = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True)
    if r.returncode:
        return {"error": r.stderr[-2000:]}
    return json.loads(r.stdout.strip().splitlines()[-1])


def columnar_open(args, folder: str) -> dict:
    """Open the columnar folder in a brand-new engine process (stdio), as ``fresh_reopen``."""
    t = Stdio(args.python)
    try:
        t.wave([("ping", {})], keep=False)
        r = t.wave([("open_project", {"path": folder})], keep=False)[0]
        return {"open_ms": round(r.rtt_ms, 1), "rss": rss(t.pid), "ok": r.ok}
    finally:
        t.close()


LOGATLAS_SETTINGS = {  # every setting that changes speed or memory, and its default (docs/performance.md, settings)
    "LOGATLAS_STORE_MB": "1024", "LOGATLAS_CACHE_MB": "512", "LOGATLAS_CACHE_DIR": "(user cache folder)",
    "LOGATLAS_CACHE_MIN_MB": "20", "LOGATLAS_CACHE_KEEP": "3", "LOGATLAS_LOAD_WORKERS": "(by size)",
    "LOGATLAS_MMAP": "(map unless on a network share)", "LOGATLAS_DATA": "(data/ beside the package)",
}


def environment(python: str, project: str | None) -> dict:
    """The machine, library versions, settings and project format a result was measured with
    (asked of the engine's interpreter, which may differ from this one)."""
    probe = r"""
import json, os, platform, sys
info = {"os": platform.platform(), "python": platform.python_version(), "logical_cpus": os.cpu_count()}
try:
    info["physical_cpus"] = len({(l.split(":")[1].strip()) for l in open("/proc/cpuinfo") if l.startswith("core id")}) or None
    info["cpu"] = next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), None)
    mem = {l.split(":")[0]: int(l.split()[1]) * 1024 for l in open("/proc/meminfo")}
    info["ram_total"], info["ram_available"] = mem.get("MemTotal"), mem.get("MemAvailable")
except OSError:
    info["cpu"] = platform.processor()
versions = {}
for m in ("numpy", "pandas", "scipy", "pyarrow", "xtgeo", "lasio", "polars"):
    try:
        versions[m] = __import__(m).__version__
    except Exception:
        versions[m] = None
info["versions"] = versions
print(json.dumps(info))
"""
    try:
        out = json.loads(subprocess.run([python, "-c", probe], capture_output=True, text=True, check=True).stdout)
    except (OSError, subprocess.CalledProcessError, ValueError):
        out = {}
    out["settings"] = {k: os.environ.get(k) for k in LOGATLAS_SETTINGS}
    out["defaults"] = LOGATLAS_SETTINGS
    fmt = None
    if project:
        pp = Path(project)
        fmt = "columnar folder" if (pp / "manifest.json").is_file() else "files folder (LAS / CSV / RMS)"
    out["source_format"] = fmt
    return out


def _git_rev() -> str:
    for args in (["git", "rev-parse", "--short", "HEAD"], ["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"]):
        try:
            r = subprocess.run(args, cwd=str(REPO), capture_output=True, text=True)
            if r.returncode == 0 and r.stdout.strip():
                dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=str(REPO),
                                       capture_output=True, text=True).stdout.strip()
                return r.stdout.strip() + ("+changes" if dirty else "")
        except OSError:
            pass
    return "unknown (not a git checkout)"


def compare(a_path: str, b_path: str) -> str:
    """Side by side table of two result files: open numbers and per scenario wall times, with b / a."""
    a, b = (json.loads(Path(x).read_text()) for x in (a_path, b_path))
    lines = [f"a = {a_path} ({a['meta'].get('git')}, {a['meta'].get('when')}); b = {b_path} ({b['meta'].get('git')}, "
             f"{b['meta'].get('when')})", "", "| | transport | a | b | b / a |", "|---|---|---|---|---|"]

    def row(label, transport, x, y):
        ratio = f"{y / x:.2f}" if x and y is not None else "-"
        lines.append(f"| {label} | {transport} | {_fmt_ms(x)} | {_fmt_ms(y)} | {ratio} |")

    runs_b = {r["transport"]: r for r in b["runs"]}
    for ra in a["runs"]:
        rb = runs_b.get(ra["transport"])
        if rb is None:
            continue
        for key in ("startup_ms", "open_ms", "reopen_ms", "grid_load_ms"):
            if ra.get(key) is not None or rb.get(key) is not None:
                row(key, ra["transport"], ra.get(key), rb.get(key))
        sb = {s["name"]: s for s in rb["scenarios"]}
        for sa in ra["scenarios"]:
            o = sb.get(sa["name"])
            if o is None:
                continue
            for phase in ("cold", "warm", "cached"):
                x, y = (sa.get(phase) or {}).get("wall_ms"), (o.get(phase) or {}).get("wall_ms")
                if x is not None or y is not None:
                    row(f"{sa['name']} {phase}", ra["transport"], x, y)
    for key, sub in (("fresh", "open_ms"), ("columnar", "open_ms"), ("frames", "from_frames_ms")):
        x, y = (a.get(key) or {}).get(sub), (b.get(key) or {}).get(sub)
        if x is not None or y is not None:
            row(f"{key} {sub}", "", x, y)
    return "\n".join(lines)


def import_time(python: str) -> float:
    t0 = time.perf_counter()
    subprocess.run([python, "-c", "import logatlas.api.core as c; c._discover()"], cwd=str(REPO), check=True)
    return round((time.perf_counter() - t0) * 1000, 1)


# ---------------------------------------------------------------------- report
def _fmt_ms(x) -> str:
    if x is None:
        return "-"
    return f"{x / 1000:.1f} s" if x >= 10000 else f"{x:.0f}"


def markdown(report: dict) -> str:
    lines = []
    by = {r["transport"]: r for r in report["runs"]}
    p = next(iter(by.values())).get("project", {})
    lines.append(f"**{p.get('name')}** - {p.get('wells')} wells, {p.get('samples'):,} samples, {p.get('zones')} zones, "
                 f"{p.get('curves')} curves, grid {p.get('grid')}; {report['meta']['when']}, {report['meta']['machine']}")
    lines.append("")
    lines.append("| | " + " | ".join(by) + " |")
    lines.append("|---|" + "---|" * len(by))
    for key, label in (("startup_ms", "start-up to first answer (ms)"), ("open_ms", "open project (ms)"),
                       ("grid_load_ms", "load grid (ms)"), ("reopen_ms", "re-open, same process (ms)")):
        lines.append(f"| {label} | " + " | ".join(_fmt_ms(r.get(key)) for r in by.values()) + " |")
    lines.append("| resident memory after open (GB) | " + " | ".join(
        f"{(r.get('rss_after_open') or 0) / 1e9:.2f}" for r in by.values()) + " |")
    if report.get("fresh"):
        lines.append(f"| open in a fresh process (ms) | {_fmt_ms(report['fresh']['open_ms'])} (stdio) | |")
    fr = report.get("frames") or {}
    if fr.get("from_frames_ms") is not None:
        lines.append(f"| open from frames, in-process: from_frames / to the first answer (ms) | "
                     f"{_fmt_ms(fr['from_frames_ms'])} / {_fmt_ms(fr['first_answer_ms'])} | |")
        lines.append(f"| resident memory: frames alone / frames + project (GB) | "
                     f"{(fr.get('rss_with_frames') or 0) / 1e9:.2f} / {(fr.get('rss_after') or 0) / 1e9:.2f} | |")
    co = report.get("columnar") or {}
    if co.get("open_ms") is not None:
        lines.append(f"| open the columnar folder, fresh process (ms) | {_fmt_ms(co['open_ms'])} (stdio) | |")
        lines.append(f"| resident memory after that open (GB) | {(co.get('rss') or 0) / 1e9:.2f} | |")
    if report.get("import_ms"):
        lines.append(f"| import engine + endpoints (ms, incl. interpreter) | {_fmt_ms(report['import_ms'])} | |")
    lines.append("")
    names = [s["name"] for s in next(iter(by.values()))["scenarios"]]
    cols = []
    for k in by:
        cols += [f"{k} cold", f"{k} warm"]
    lines.append("| scenario | calls | " + " | ".join(cols) + " | cached | largest response | peak RSS | budget |")
    lines.append("|---|---|" + "---|" * len(cols) + "---|---|---|---|")
    for n in names:
        row = [n]
        ref = None
        for k, r in by.items():
            s = next((x for x in r["scenarios"] if x["name"] == n), None)
            if s is None:
                row_vals = ["-", "-"]
            else:
                ref = s
                row_vals = [_fmt_ms(s["cold"]["wall_ms"]), _fmt_ms(s["warm"]["wall_ms"])]
            row += row_vals
        if ref is None:
            continue
        s_last = ref
        calls = len(s_last["cold"]["calls"])
        cached = _fmt_ms(s_last["cached"]["wall_ms"]) if s_last.get("cached") else "-"
        budget = s_last.get("budget_ms")
        warm = s_last["warm"]["wall_ms"]
        if s_last.get("died"):
            verdict = "engine died"
        else:
            verdict = "-" if budget is None else (f"{'ok' if warm <= budget else 'MISS'} ({budget:.0f})")
        err = " (errors)" if s_last["cold"]["errors"] or s_last["warm"]["errors"] else ""
        lines.append(f"| {n}{err} | {calls} | " + " | ".join(row[1:]) + f" | {cached} | {s_last['cold']['max_bytes'] / 1e6:.2f} MB"
                     f" | {(s_last.get('peak_rss') or 0) / 1e9:.2f} GB | {verdict} |")
    st = by.get("stdio", {})
    if st.get("drag"):
        d = st["drag"]
        lines.append("")
        lines.append(f"Brush drag over stdio: {d['updates']} updates {d['spacing_ms']:.0f} ms apart ({d['calls']} calls); "
                     f"the last update was answered {d['last_update_answered_ms']:.0f} ms after it was sent.")
    lines.append("")
    lines.append("Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm "
                 "target at tier L over stdio; the verdict uses the last transport's warm time.")
    return "\n".join(lines)


def _kernels_status() -> dict:
    """Whether the compiled kernels are on (LOGATLAS_NUMBA), Numba's version, compile times."""
    try:
        from logatlas import kernels
    except ImportError:  # a checkout from before the kernels
        return {"wanted": None, "note": "no logatlas.kernels in this checkout"}
    kernels.warm_up(background=False)
    return {**kernels.status(), "LOGATLAS_NUMBA": os.environ.get("LOGATLAS_NUMBA")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--project", help="project folder (files or a columnar .logatlas folder)")
    src.add_argument("--sample", help="bundled sample id (drogon, volve)")
    ap.add_argument("--transport", choices=["inproc", "stdio", "both"], default="both")
    ap.add_argument("--only", help="comma-separated scenario name prefixes")
    ap.add_argument("--skip", help="comma-separated scenario name prefixes to leave out")
    ap.add_argument("--no-grid", action="store_true", help="do not load the declared grid")
    ap.add_argument("--no-reopen", dest="reopen", action="store_false", help="skip the re-open measurements")
    ap.add_argument("--python", default=os.environ.get("LOGATLAS_PYTHON", sys.executable))
    ap.add_argument("--out", help="write all numbers as JSON")
    ap.add_argument("--md", help="write the Markdown table")
    ap.add_argument("--label", default="", help="free text stored with the results (e.g. 'baseline')")
    ap.add_argument("--compare", nargs=2, metavar=("A.json", "B.json"), help="print two result files side by side and exit")
    ap.add_argument("--no-frames", dest="frames", action="store_false",
                    help="skip 'open from frames (in-process)' and 'open the columnar folder (fresh process)'")
    ap.add_argument("--keep-cache", action="store_true",
                    help="use the user's project cache (default: a fresh, empty one, so 'open' is a first open)")
    if argv is None and "--compare" in sys.argv or argv is not None and "--compare" in argv:
        rest = (sys.argv[1:] if argv is None else argv)
        i = rest.index("--compare")
        print(compare(rest[i + 1], rest[i + 2]))
        return 0
    args = ap.parse_args(argv)
    scenarios = SCENARIOS
    if args.only:
        pre = [s.strip() for s in args.only.split(",") if s.strip()]
        scenarios = [s for s in scenarios if any(s.name.startswith(p) for p in pre)]
    if args.skip:
        pre = [s.strip() for s in args.skip.split(",") if s.strip()]
        scenarios = [s for s in scenarios if not any(s.name.startswith(p) for p in pre)]
    try:  # compiled kernels: keep the user's on-disk compile cache (not the empty bench cache below)
        from logatlas import kernels as _k

        os.environ.setdefault("NUMBA_CACHE_DIR", str(_k.cache_root() / "numba"))
    except ImportError:
        pass
    if not args.keep_cache:
        import tempfile

        os.environ["LOGATLAS_CACHE_DIR"] = tempfile.mkdtemp(prefix="logatlas-bench-cache-")
    kinds = ["inproc", "stdio"] if args.transport == "both" else [args.transport]
    rev = _git_rev()
    report: dict[str, Any] = {
        "meta": {"when": time.strftime("%Y-%m-%d %H:%M"), "label": args.label, "git": rev,
                 "machine": f"{platform.system()} {platform.machine()}, {os.cpu_count()} cpu, Python {platform.python_version()}",
                 "project": args.project or args.sample,
                 "environment": environment(args.python, args.project),
                 "command": " ".join(["scripts/bench.py", *(sys.argv[1:] if argv is None else argv)]),
                 "kernels": _kernels_status(),
                 "scenarios": [{"name": sc.name, "view": sc.view, "user_action": sc.what, "budget_ms": sc.budget_ms,
                                "needs_grid": sc.needs_grid, "mutates": sc.mutates} for sc in scenarios]},
        "import_ms": import_time(args.python),
        "runs": [],
    }
    for k in kinds:
        if not args.keep_cache:  # each transport starts with an empty cache: its "open" is a first open
            import shutil

            shutil.rmtree(os.environ["LOGATLAS_CACHE_DIR"], ignore_errors=True)
            os.makedirs(os.environ["LOGATLAS_CACHE_DIR"], exist_ok=True)
        print(f"== {k}", file=sys.stderr, flush=True)
        report["runs"].append(bench_transport(k, args, scenarios))
    if args.reopen:
        report["fresh"] = fresh_reopen(args)
    if args.frames and args.project:
        import shutil
        import tempfile

        tmp = tempfile.mkdtemp(prefix="logatlas-bench-columnar-")
        folder = str(Path(tmp) / "project.logatlas")
        print("== frames / columnar", file=sys.stderr, flush=True)
        report["frames"] = frames_open(args, folder)
        if Path(folder).is_dir():
            report["columnar"] = columnar_open(args, folder)
        shutil.rmtree(tmp, ignore_errors=True)
    if not args.keep_cache:
        import shutil

        shutil.rmtree(os.environ["LOGATLAS_CACHE_DIR"], ignore_errors=True)
    md = markdown(report)
    print(md)
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1))
    if args.md:
        Path(args.md).write_text(md + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
