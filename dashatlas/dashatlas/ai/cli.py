"""``python -m dashatlas canvas FILE OP ['JSON args']``: build and edit a dashboard from a shell.

Any agent (or script) that can run commands can build dashboards with this and the skill
(``dashatlas/ai/skills/dashatlas-canvas/SKILL.md``). Every operation is validated by
:class:`~dashatlas.ai.canvas.Canvas`; a refused call prints the reason and the valid choices.

    python -m dashatlas canvas work.json ops                         # the operations and their arguments
    python -m dashatlas canvas work.json find '{"need": "oil rate per well over time"}'
    python -m dashatlas canvas work.json add_app_visual '{"app": "simatlas", "sample": "synthetic", "visual": "well_wopr"}'
    python -m dashatlas canvas work.json batch '[{"op": "add_heading", "args": {"text": "Field"}}, ...]'
    python -m dashatlas canvas work.json render out.png [--page N] [--width 1560]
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

READ_ONLY = {"list_datasets", "describe_dataset", "list_plots", "describe_plot", "get_dashboard", "summary", "list_app_sources",
             "list_app_visuals", "find", "spec_help", "validate", "check_spec"}
HIDDEN = {"columns", "check_spec"}
ROOT = Path(__file__).resolve().parents[2]  # dashatlas/ (the folder with tests/ and frontend/)


class ApiSources:
    """App sources through the engine's API, with each source's listing (dataset metas and visuals)
    cached on disk so `find` and the checks need not open the projects again."""

    def __init__(self, api, cache: Path):
        self.api = api
        self.cache = cache
        self._apps: list[dict] | None = None
        from ..api import endpoints_sources

        self._stamp = f"{Path(endpoints_sources.__file__).stat().st_mtime:.0f}"

    def apps(self) -> list[dict]:
        if self._apps is None:
            self._apps = self.api.invoke("app_info")["apps"]
        return self._apps

    def visuals(self, app: str, sample: str | None = None, path: str | None = None) -> dict:
        key = f"{app}|{sample or ''}|{path or ''}"
        f = self.cache / (re.sub(r"[^a-zA-Z0-9_.-]+", "_", key) + ".json")
        stamp = self._stamp + (f"|{Path(path).stat().st_mtime:.0f}" if path and Path(path).exists() else "")
        if f.exists():
            try:
                hit = json.loads(f.read_text(encoding="utf-8"))
                if hit.get("stamp") == stamp:
                    return hit
            except ValueError:
                pass
        metas = self.api.invoke("source_open", app=app, sample=sample, path=path)
        r = self.api.invoke("source_visuals", app=app, sample=sample, path=path)
        out = {"stamp": stamp, "source": r["source"], "metas": metas, "visuals": r["visuals"]}
        self.cache.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out), encoding="utf-8")
        return out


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
    from .. import dashboards
    from ..api.core import Api

    doc = json.loads(file.read_text(encoding="utf-8")) if file.exists() else _blank(file.stem.replace("_", " ").replace("-", " ").title())
    api = Api()
    sources = ApiSources(api, dashboards.home() / "cache" / "sources")
    metas = {m["id"]: m for m in api.invoke("datasets")}
    for s in doc.get("sources", []):
        try:
            for m in sources.visuals(s.get("app"), s.get("sample"), s.get("path"))["metas"]:
                metas[m["id"]] = m
        except Exception as exc:  # noqa: BLE001 - say which source failed, keep going
            print(json.dumps({"warning": f"source {s} could not be opened: {exc}"}), file=sys.stderr)
    return Canvas(doc, catalog=load_catalog(), datasets=list(metas.values()), page=doc.get("page", 0), sources=sources)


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


def _render(file: Path, out: Path, page: int | None, width: int) -> dict:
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
        cmd = [node, str(shot), "--view", "dashboard", "--dashboard", doc_id, "--size", f"{width}x{height}", "--wait", "600", "--out", str(out)]
        if pi:
            cmd += ["--page", str(pi)]
        p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    problems = [ln for ln in (p.stderr or "").splitlines() if ln.strip()][-20:]
    if p.returncode and not out.exists():
        raise OpError("render failed: " + " | ".join(problems[-6:]))
    return {"png": str(out), "page": pi, "size": [width, height], "problems": problems}


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    file, op, rest = Path(argv[0]), argv[1], argv[2:]

    def emit(ok: bool, payload: Any) -> int:
        print(pretty({"ok": True, "result": payload} if ok else {"ok": False, "error": payload}))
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
        if op == "ops":
            return emit(True, _ops())
        if op == "render":
            if not file.exists():
                raise OpError(f"{file} does not exist yet")
            out = Path(rest[0]) if rest and not rest[0].startswith("--") else file.with_suffix(".png")
            opt = {rest[i][2:]: rest[i + 1] for i in range(len(rest) - 1) if rest[i].startswith("--")}
            return emit(True, _render(file, out.resolve(), int(opt["page"]) if "page" in opt else None, int(opt.get("width", 1560))))
        if op == "new":
            if file.exists() and "--force" not in rest:
                raise OpError(f"{file} exists (add --force to start over)")
            name = next((r for r in rest if not r.startswith("--")), None) or file.stem.replace("_", " ").replace("-", " ").title()
            file.write_text(json.dumps(_blank(name), indent=1), encoding="utf-8")
            return emit(True, {"file": str(file), "name": name})
        if op == "install":
            from .. import dashboards

            doc = json.loads(file.read_text(encoding="utf-8"))
            r = dashboards.save(doc, None)
            return emit(True, {"installed": r, "home": str(dashboards.home())})
        cv = _canvas(file)
        before = json.dumps(cv.doc, sort_keys=True)
        if op == "batch":
            steps = load_args(rest[0] if rest else "-")
            if not isinstance(steps, list):
                raise OpError('batch takes a JSON list: [{"op": "...", "args": {...}}, ...]')
            results = []
            for i, st in enumerate(steps):
                try:
                    results.append({"op": st["op"], "ok": True, "result": _run(cv, st["op"], st.get("args") or {})})
                except (OpError, KeyError, TypeError) as exc:
                    results.append({"op": st.get("op"), "ok": False, "error": str(exc)})
                    if "--keep-going" not in rest:
                        results.append({"stopped": f"step {i} failed; later steps were not run"})
                        break
            result: Any = results
        else:
            result = _run(cv, op, load_args(rest[0] if rest else None))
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
