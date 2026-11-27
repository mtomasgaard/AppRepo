"""What the assistant's read tools cost on a project: time, bytes sent to the model, and whether
the result was cut - the numbers behind the result caps (docs/assistant.md, decision D6).

    python scripts/assistant_tool_sizes.py <project folder> [--out file.md] [--result-bytes N] [--table-rows N]

Runs each read tool once through the assistant service (policy, handler, reduction, cap), like a
model's tool call, with no model and no SDK. Nothing is changed in the project. Logs only: the
3D grid is not loaded.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

from logatlas.api.core import Api
from logatlas.assistant import config as cfg
from logatlas.assistant.service import AssistantService


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--out")
    ap.add_argument("--result-bytes", type=int)
    ap.add_argument("--table-rows", type=int)
    a = ap.parse_args(argv)

    api = Api()
    t0 = time.perf_counter()
    env = json.loads(api.call("open_project", json.dumps({"path": a.project})))
    if not env["ok"]:
        print(env["error"]["message"], file=sys.stderr)
        return 1
    opened = time.perf_counter() - t0
    p = api.project
    s = cfg.load(environ={})
    s.mode = "simulated"
    if a.result_bytes:
        s.result_bytes = a.result_bytes
    if a.table_rows:
        s.table_rows = a.table_rows
    cfg.validate(s)
    svc = AssistantService(api, s)

    cont = [c for c, info in p.curves.items() if getattr(info, "kind", "continuous") != "discrete"]
    curve = next((c for c in ("PHIT", "PHIE", "PHI") if c in p.curves), cont[0])
    zones = [z.name for z in p.zones]
    wells = sorted(p.wells)
    calls = [
        ("app_state", {}),
        ("data_summary", {}),
        ("data_summary", {"zones": zones[:1]}),
        ("curve_statistics", {"curves": [curve], "groupBy": "zone"}),
        ("curve_statistics", {"curves": [curve], "groupBy": "well"}),
        ("curve_statistics", {"curves": [curve], "groupBy": "well", "sortBy": "mean", "top": 10}),
        ("zone_table", {"curves": [curve]}),
        ("well_info", {"well": wells[0]}),
        ("compare", {"curve": curve, "by": "zone", "items": zones[:2]}),
        ("compare", {"curve": curve, "by": "well", "items": wells[:5]}),
        ("variogram_summary", {"curve": curve, "zone": zones[0], "direction": "vertical"}),
        ("variogram_summary", {"curve": curve, "zone": zones[0], "direction": "horizontal"}),
        ("api_call", {"method": "well_spacing", "params": {"zone": zones[0]}}),
        ("api_call", {"method": "trajectories", "params": {}}),
        ("api_call", {"method": "well_logs", "params": {"well": wells[0], "curves": [curve]}}),
        ("show_chart", {"spec": {"kind": "box", "curve": curve, "groupBy": "zone"}}),
        ("show_chart", {"spec": {"kind": "bar", "curve": curve, "groupBy": "well"}}),
        ("show_chart", {"spec": {"kind": "map", "curve": curve}}),
    ]
    turn = {"id": "sizes", "ui": {"view": "statistics", "filter": {}}, "cancelled": False}

    def run(i, name, args, tag):
        t = time.perf_counter()
        fut = asyncio.run_coroutine_threadsafe(svc.execute_tool(turn, name, args, f"{tag}{i}"), svc._loop.ensure())
        status, text = fut.result(timeout=1800)
        return status, text, round(time.perf_counter() - t, 2)

    rows = []
    for i, (name, args) in enumerate(calls):  # first: nothing is warm, as right after opening the project
        status, text, sec = run(i, name, args, "a")
        more = re.findall(r'"_truncated":"(\d+) more of (\d+)"', text)
        cut = []
        if more:  # lists cut at tableRows
            cut.append("rows: " + ", ".join(f"{int(b) - int(a_)} of {b}" for a_, b in more[:3]))
        if "[cut at " in text:  # the byte cap
            cut.append("bytes")
        rows.append([name, json.dumps(args)[:70], status, sec, None, len(text.encode()), "; ".join(cut) or "no"])
    for i, (name, args) in enumerate(calls):  # again: what a second question pays
        rows[i][4] = run(i, name, args, "b")[2]
    svc.shutdown()

    n_samples = sum(len(w.data) for w in p.wells.values())
    lines = [f"# Assistant read tools on {p.name}", "",
             f"{len(p.wells)} wells, {n_samples:,} samples, {len(zones)} zones, {len(p.curves)} curves; opened in "
             f"{opened:.1f} s. Caps: resultBytes {s.result_bytes}, tableRows {s.table_rows}. Logs only (no grid).", "",
             "First = right after opening the project, nothing warm (in the app the views have usually "
             "computed part of it already). Again = the same call a second time. Cut = what the model did "
             "not get: rows (shown of total) and / or bytes.", "",
             "| Tool | Arguments | Status | Seconds first | Seconds again | Bytes to the model | Cut |",
             "|---|---|---|---|---|---|---|"]
    lines += [f"| {n} | `{a_}` | {st} | {sec} | {again} | {b:,} | {cut} |" for n, a_, st, sec, again, b, cut in rows]
    total = sum(r[5] for r in rows)
    lines += ["", f"Sum of the results: {total:,} bytes (about {total // 4:,} tokens at 4 bytes per token)."]
    try:  # peak memory of this process (not available on Windows)
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024 if sys.platform != "darwin" else 1024 ** 3)
        lines.append(f"Peak memory of the process: {peak:.1f} GB.")
    except ImportError:
        pass
    text = "\n".join(lines) + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
