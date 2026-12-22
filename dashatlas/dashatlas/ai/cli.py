"""``python -m dashatlas canvas FILE OP ['JSON args']``: build and edit a dashboard from a shell.

Any agent (or script) that can run commands can build dashboards with this and the skill
(``dashatlas/ai/skills/dashatlas-canvas/SKILL.md``). Every operation is validated by
:class:`~dashatlas.ai.canvas.Canvas`; a refused call prints the reason and the valid choices.

    python -m dashatlas canvas work.json ops                         # the operations and their arguments
    python -m dashatlas canvas work.json help add_widget              # one op in full (a plot id: its roles and options)
    python -m dashatlas canvas work.json find '{"need": "oil rate per well over time"}'
    python -m dashatlas canvas work.json add_app_visual '{"app": "simatlas", "sample": "synthetic", "visual": "well_wopr"}'
    python -m dashatlas canvas work.json batch '[{"op": "add_heading", "args": {"text": "Field"}}, ...]'
    python -m dashatlas canvas work.json render out.png [--page N] [--width 1560] [--theme light|dark]
    python -m dashatlas canvas work.json install                    # save into the app's dashboards

FILE is the working dashboard (JSON); it is created on the first change. Output is JSON:
``{"ok": true, "result": ...}`` or ``{"ok": false, "error": "..."}`` (exit code 1).
"""

from __future__ import annotations

import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .canvas import Canvas, OpError, load_catalog
from .sources import ApiSources, canvas_for

READ_ONLY = {"list_datasets", "describe_dataset", "list_plots", "describe_plot", "describe_widget", "get_dashboard", "summary",
             "list_app_sources", "list_app_visuals", "find", "spec_help", "validate", "check_spec", "peek"}
HIDDEN = {"columns", "know_source", "calc_kind"}
ROOT = Path(__file__).resolve().parents[2]  # dashatlas/ (the folder with tests/ and frontend/)


def pretty(obj: Any, ind: int = 0, width: int = 150) -> str:
    """JSON with short objects and lists on one line (easier to read for people and models)"""
    flat = json.dumps(obj, ensure_ascii=False, default=str)
    if len(flat) + ind <= width or not isinstance(obj, (dict, list)) or not obj:
        return flat
    pad, sub = " " * ind, " " * (ind + 1)
    if isinstance(obj, dict):
        items = [f"{sub}{json.dumps(k)}: {pretty(v, ind + 1, width).lstrip()}" for k, v in obj.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    items = [sub + pretty(v, ind + 1, width).lstrip() for v in obj]
    return "[\n" + ",\n".join(items) + "\n" + pad + "]"


def _blank(name: str) -> dict:
    return {"format": "dashatlas/1", "name": name, "description": "", "pages": [{"id": "p1", "name": "Overview", "widgets": []}],
            "calc": [], "filters": []}


def _canvas(file: Path) -> Canvas:
    from ..api.core import Api

    doc = json.loads(file.read_text(encoding="utf-8")) if file.exists() else _blank(file.stem.replace("_", " ").replace("-", " ").title())
    return canvas_for(Api(), doc, doc.get("page", 0), warn=lambda m: print(json.dumps({"warning": m}), file=sys.stderr))


def _ops() -> dict[str, Any]:
    out = {}
    for name, fn in inspect.getmembers(Canvas, inspect.isfunction):
        if name.startswith("_") or name in HIDDEN:
            continue
        sig = inspect.signature(fn)
        params = []
        for p in list(sig.parameters.values())[1:]:
            ann = str(p.annotation).replace("typing.", "").replace("'", "")
            params.append(f"{p.name}: {ann}" + ("" if p.default is inspect.Parameter.empty else f" = {p.default!r}"))
        doc = inspect.getdoc(fn) or ""
        out[name] = {"args": params, "about": doc.split("\n\n")[0].replace("\n", " "), "changes": name not in READ_ONLY}
    return out


CLI_OPS = {
    "new": "new '{\"name\": \"Field review\"}' [--force]: start a blank dashboard in FILE",
    "batch": "batch '[{\"op\": ..., \"args\": {...}}, ...]' [--keep-going]: several ops as one change (all or nothing)",
    "render": "render out.png [--page N] [--width 1560] [--theme light|dark]: a picture of a page, and the problems it shows",
    "install": "install: save FILE into the app's dashboards",
    "help": "help OP: one op's arguments and full description (a plot id: its roles and options)",
    "ops": "ops: every op with its arguments",
}


def _help(arg: str | None) -> Any:
    """one op in full; a plot id gives its description (describe_plot); nothing gives the list"""
    name = (arg or "").strip().strip("'\"")
    if name.startswith("{"):
        try:
            name = str(json.loads(name).get("op") or json.loads(name).get("plot") or "")
        except (ValueError, AttributeError):
            name = ""
    ops = _ops()
    if name in ops:
        fn = getattr(Canvas, name)
        return {"op": name, "args": ops[name]["args"], "changes": ops[name]["changes"], "about": inspect.getdoc(fn) or "",
                "example": f"dashatlas canvas FILE {name} '{{...}}'"}
    if name in CLI_OPS:
        return {"op": name, "about": CLI_OPS[name]}
    plots = {p["id"]: p for p in load_catalog().get("plots", [])}
    if name in plots:
        return {"plot": name, "see": f"describe_plot '{{\"plot\": \"{name}\"}}' (this is it)", **plots[name]}
    if name:
        raise OpError(f"no op or plot {name!r}; ops: {sorted([*ops, *CLI_OPS])}; plots: list_plots")
    return {"ops": {k: v["about"] for k, v in ops.items()}, "cli": CLI_OPS, "more": "help OP for one in full"}


def _run(cv: Canvas, op: str, args: dict) -> Any:
    if op not in _ops() and op != "check_spec":
        raise OpError(f"unknown op {op!r}; run `ops` for the list")
    fn = getattr(cv, op)
    sig = inspect.signature(fn)
    unknown = [k for k in args if k not in sig.parameters]
    if unknown:
        raise OpError(f"{op}: unknown argument(s) {unknown}; it takes {list(sig.parameters)}")
    r = fn(**args)
    if op == "check_spec":
        r = {"spec": r[0], "fields": r[1]}
    return r


def _args_for(op: str, arg: str | None, load: Any) -> Any:
    """the op's arguments: JSON, @file, - (stdin), or a bare word for an op's first required argument
    (`describe_plot kpi`, `describe_dataset logs`, `find 'oil rate per well'`)"""
    if arg and not arg.lstrip().startswith(("{", "[", "@", '"')) and arg != "-" and hasattr(Canvas, op):
        req = [p for p in list(inspect.signature(getattr(Canvas, op)).parameters.values())[1:] if p.default is inspect.Parameter.empty]
        if req:
            return {req[0].name: arg}
    return load(arg)


def _flags(rest: list[str]) -> tuple[str | None, dict[str, str | bool]]:
    """the JSON argument (the first word that is not a flag or a flag's value) and the --flags"""
    arg, flags, i = None, {}, 0
    valued = {"--page", "--width", "--theme"}
    while i < len(rest):
        r = rest[i]
        if r in valued and i + 1 < len(rest):
            flags[r[2:]] = rest[i + 1]
            i += 2
            continue
        if r.startswith("--") and len(r) > 2:
            flags[r[2:]] = True
        elif arg is None:
            arg = r
        i += 1
    return arg, flags


def _render(file: Path, out: Path, page: int | None, width: int, theme: str = "light") -> dict:
    """Screenshot the dashboard in the real UI (headless Chromium over the stdio bridge; no port)."""
    doc = json.loads(file.read_text(encoding="utf-8"))
    pages = doc.get("pages") or [{}]
    pi = page if page is not None else doc.get("page", 0)
    pi = max(0, min(pi, len(pages) - 1))
    pg = pages[pi]
    rows = max([w["y"] + w["h"] for w in pg.get("widgets", [])] or [20])
    height = 960 if pg.get("fit") else max(700, min(6000, 150 + rows * 38))
    node = shutil.which("node")
    shot = ROOT / "tests" / "e2e" / "shot.mjs"
    if not node or not shot.exists():
        raise OpError("render needs node and tests/e2e/shot.mjs (Playwright with Chromium)")
    with tempfile.TemporaryDirectory(prefix="dashatlas-render-") as home:
        (Path(home) / "dashboards").mkdir()
        doc_id = "render-" + re.sub(r"[^a-z0-9]+", "-", file.stem.lower()).strip("-")[:40]
        (Path(home) / "dashboards" / f"{doc_id}.json").write_text(json.dumps({**doc, "id": doc_id}), encoding="utf-8")
        env = {**os.environ, "DASHATLAS_HOME": home}
        if theme not in ("light", "dark"):
            raise OpError("--theme must be light or dark")
        cmd = [node, str(shot), "--view", "dashboard", "--dashboard", doc_id, "--size", f"{width}x{height}", "--wait", "600",
               "--theme", theme, "--out", str(out)]
        if pi:
            cmd += ["--page", str(pi)]
        p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    problems = [ln for ln in (p.stderr or "").splitlines() if ln.strip()][-20:]
    if p.returncode and not out.exists():
        raise OpError("render failed: " + " | ".join(problems[-6:]))
    # tiles drawn as an empty state (shot.mjs prints "EMPTY id<TAB>title<TAB>message")
    empty, seen = [], set()
    for ln in (p.stdout or "").splitlines():
        if ln.startswith("EMPTY "):
            wid, title, msg = (ln[6:].split("\t") + ["", ""])[:3]
            if (wid, msg) not in seen:
                seen.add((wid, msg))
                empty.append({"id": wid, "title": title, "message": msg})
    res = {"png": str(out), "page": pi, "size": [width, height], "problems": problems}
    if empty:
        res["empty_tiles"] = empty
        res["note"] = f"{len(empty)} tile(s) drew an empty state instead of data; fix their bind, where or options"
    return res


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    file, op, rest = Path(argv[0]), argv[1], argv[2:]

    def emit(ok: bool, payload: Any) -> int:
        try:
            print(pretty({"ok": True, "result": payload} if ok else {"ok": False, "error": payload}))
            sys.stdout.flush()
        except BrokenPipeError:  # piped into head: the reader has what it wanted
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0 if ok else 1

    def load_args(s: str | None) -> Any:
        if not s:
            return {}
        if s == "-":
            s = sys.stdin.read()
        elif s.startswith("@"):
            s = Path(s[1:]).read_text(encoding="utf-8")
        return json.loads(s)

    try:
        arg, flags = _flags(rest)
        if op == "ops":
            return emit(True, _ops())
        if op == "help":
            return emit(True, _help(arg))
        if op == "render":
            if not file.exists():
                raise OpError(f"{file} does not exist yet")
            out = Path(arg) if arg else file.with_suffix(".png")
            return emit(True, _render(file, out.resolve(), int(flags["page"]) if "page" in flags else None, int(flags.get("width", 1560)), flags.get("theme", "light")))
        if op == "new":
            if file.exists() and not flags.get("force"):
                raise OpError(f"{file} exists (add --force to start over)")
            name = arg or file.stem.replace("_", " ").replace("-", " ").title()
            if arg and arg.lstrip().startswith("{"):  # 'new {"name": "..."}' as for the other ops
                try:
                    name = str(json.loads(arg).get("name") or file.stem)
                except (ValueError, AttributeError):
                    pass
            file.write_text(json.dumps(_blank(name), indent=1), encoding="utf-8")
            return emit(True, {"file": str(file), "name": name})
        if op == "install":
            from .. import dashboards

            doc = json.loads(file.read_text(encoding="utf-8"))
            # the file keeps the id, so installing again updates the same dashboard
            r = dashboards.save(doc, doc.get("id"))
            if doc.get("id") != r["id"]:
                file.write_text(json.dumps({**doc, "id": r["id"]}, indent=1), encoding="utf-8")
            return emit(True, {"installed": r, "home": str(dashboards.home())})
        cv = _canvas(file)
        before = json.dumps(cv.doc, sort_keys=True)
        if op == "batch":
            steps = load_args(arg or "-")
            if not isinstance(steps, list):
                raise OpError('batch takes a JSON list: [{"op": "...", "args": {...}}, ...]')
            results, failed = [], None
            for i, st in enumerate(steps):
                try:
                    if not isinstance(st, dict) or "op" not in st:
                        raise OpError('each step is {"op": "...", "args": {...}}')
                    results.append({"op": st["op"], "ok": True, "result": _run(cv, st["op"], st.get("args") or {})})
                except (OpError, KeyError, TypeError, ValueError) as exc:
                    results.append({"op": st.get("op") if isinstance(st, dict) else None, "ok": False, "error": str(exc)})
                    if failed is None:
                        failed = i
                    if not flags.get("keep-going"):
                        break
            if failed is not None and not flags.get("keep-going"):
                # all or nothing: the file is left as it was
                print(pretty({"ok": False, "error": f"step {failed} ({results[-1]['op']}) failed: {results[-1]['error']}. Nothing was saved: "
                              "fix that step and send the whole batch again (--keep-going saves the steps that work).", "steps": results}))
                return 1
            result: Any = results
        else:
            result = _run(cv, op, _args_for(op, arg, load_args))
        cv.doc["page"] = cv.page
        if json.dumps(cv.doc, sort_keys=True) != before:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(cv.doc, indent=1, ensure_ascii=False), encoding="utf-8")
        return emit(True, result)
    except OpError as exc:
        return emit(False, str(exc))
    except json.JSONDecodeError as exc:
        return emit(False, f"arguments are not JSON: {exc}")
    except TypeError as exc:
        return emit(False, f"{op}: {exc}")
