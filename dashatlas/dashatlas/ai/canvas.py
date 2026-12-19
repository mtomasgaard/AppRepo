"""Validated canvas operations on a dashboard document.

Every change an assistant (or a script, or the ``python -m dashatlas canvas`` command) makes to
a dashboard goes through :class:`Canvas`. Each operation checks its arguments against the plot
catalog (``plots.json``, generated from the TypeScript registry) and the datasets, so a model
that guesses a wrong column or option gets a precise error with the valid choices and can
correct itself; the document never holds a binding the UI cannot draw.

    cv = Canvas(doc, catalog=load_catalog(), datasets=api_metas)
    wid = cv.add_widget(kind="plot", plot="decline", dataset="production", options={"well": "A-03"})
    cv.resize_widget(wid["id"], w=12, h=10)
    new_doc = cv.doc

The layout rules are the UI's (``model.svelte.ts``): a 24-column grid, rows of 30 px, gravity
(tiles float up; a moved or resized tile pushes the others down).
"""

from __future__ import annotations

import copy
import json
import random
import re
import string
from pathlib import Path
from typing import Any

COLS = 24
MAX_H = 80
KINDS = ("plot", "text", "kpi", "table", "crosstab", "filter", "app")
SIZE = {"plot": (8, 10), "text": (8, 3), "kpi": (4, 4), "table": (12, 9), "crosstab": (8, 8), "filter": (5, 10), "app": (12, 14)}
PALETTES = ("atlas", "ember", "forest", "lagoon", "dusk", "bloom")
HUES = ("blue", "orange", "aqua", "yellow", "magenta", "green", "violet", "red")
AGGS = ("sum", "mean", "max", "min", "count", "median", "last")
APP_VIEWS = {
    "simatlas": ("overview", "map", "view3d", "series", "wells", "section", "compare", "scenarios"),
    "logatlas": ("overview", "map", "logs", "statistics", "spatial", "view3d", "gridqc"),
}
# roles of the non-plot widgets (same shape as a plot's roles)
WIDGET_ROLES = {
    "kpi": [{"key": "value", "kind": "num", "required": False, "multi": False}, {"key": "x", "kind": "numdate", "required": False, "multi": False}],
    "table": [{"key": "columns", "kind": "any", "required": False, "multi": True}],
    "filter": [{"key": "columns", "kind": "any", "required": False, "multi": True}],
    "crosstab": [{"key": "rows", "kind": "cat", "required": True, "multi": False}, {"key": "cols", "kind": "cat", "required": False, "multi": False},
                 {"key": "value", "kind": "num", "required": False, "multi": False}],
}
WIDGET_OPTIONS = {
    "kpi": [{"key": "agg", "type": "select", "choices": list(AGGS), "default": "sum"}, {"key": "at", "type": "select", "choices": ["last", "all"], "default": "last"}],
    "crosstab": [{"key": "agg", "type": "select", "choices": list(AGGS), "default": "sum"}],
}
EXPR_WORDS = {"abs", "sqrt", "exp", "ln", "log10", "log", "pow", "min", "max", "clamp", "round", "floor", "ceil", "if", "isnan",
              "coalesce", "year", "month", "day", "and", "or", "not", "nan", "pi", "e", "true", "false"}


class OpError(ValueError):
    """An operation was refused; the message says what is valid."""


def load_catalog(path: Path | None = None) -> dict:
    p = path or Path(__file__).resolve().parent.parent / "plots.json"
    return json.loads(p.read_text(encoding="utf-8"))


def _uid(prefix: str = "w") -> str:
    return prefix + "".join(random.choices(string.ascii_lowercase + string.digits, k=6))


def fits(role_kind: str, col_kind: str | None) -> bool:
    if not col_kind:
        return False
    if role_kind == "any":
        return True
    if role_kind == "numdate":
        return col_kind in ("num", "date")
    return role_kind == col_kind


def _overlap(a: dict, b: dict) -> bool:
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def settle(widgets: list[dict], fixed_id: str | None = None) -> None:
    """Gravity layout, as in the UI: `fixed` keeps its place (floating up as far as the tiles
    above allow), the others are pushed down out of its way, then everything floats up."""
    fixed = next((w for w in widgets if w["id"] == fixed_id), None)
    others = sorted((w for w in widgets if w is not fixed), key=lambda w: (w["y"], w["x"]))
    placed: list[dict] = []
    if fixed is not None:
        above = [o for o in others if o["y"] + o["h"] <= fixed["y"]]
        while fixed["y"] > 0 and not any(_overlap({**fixed, "y": fixed["y"] - 1}, p) for p in above):
            fixed["y"] -= 1
        placed.append(fixed)
    for w in others:
        w["y"] = 0
        while any(_overlap(w, p) for p in placed):
            w["y"] += 1
        placed.append(w)


def free_spot(widgets: list[dict], w: int, h: int) -> tuple[int, int]:
    for y in range(400):
        for x in range(COLS - w + 1):
            if not any(_overlap({"x": x, "y": y, "w": w, "h": h}, o) for o in widgets):
                return x, y
    return 0, max((o["y"] + o["h"] for o in widgets), default=0)


class Canvas:
    def __init__(self, doc: dict | None, *, catalog: dict, datasets: list[dict], apps: list[dict] | None = None, page: int = 0):
        d = copy.deepcopy(doc) if doc else {}
        d.setdefault("format", "dashatlas/1")
        d.setdefault("name", "Untitled dashboard")
        if not d.get("pages"):
            d["pages"] = [{"id": _uid("p"), "name": "Page 1", "widgets": []}]
        d.setdefault("calc", [])
        d.setdefault("filters", [])
        self.doc = d
        self.catalog = catalog
        self.plots = {p["id"]: p for p in catalog.get("plots", [])}
        self.datasets = {m["id"]: m for m in datasets}
        self.apps = {a["id"]: a for a in (apps or [])}
        self.page = max(0, min(int(page or 0), len(d["pages"]) - 1))
        self.log: list[dict] = []

    # ================================================================ helpers
    def _note(self, op: str, args: dict, summary: str) -> None:
        self.log.append({"op": op, "args": {k: v for k, v in args.items() if v is not None}, "summary": summary})

    def _page(self, page: int | str | None = None) -> dict:
        pages = self.doc["pages"]
        if page is None:
            return pages[self.page]
        if isinstance(page, str) and not page.lstrip("-").isdigit():
            for p in pages:
                if p["name"].lower() == page.lower() or p["id"] == page:
                    return p
            raise OpError(f"no page {page!r}; pages: {[p['name'] for p in pages]}")
        i = int(page)
        if not 0 <= i < len(pages):
            raise OpError(f"page index {i} out of range 0..{len(pages) - 1}")
        return pages[i]

    def _find(self, wid: str) -> tuple[dict, dict]:
        for p in self.doc["pages"]:
            for w in p["widgets"]:
                if w["id"] == wid:
                    return p, w
        ids = [f"{w['id']} ({w.get('title') or w.get('plot') or w['kind']})" for w in self._page()["widgets"]]
        raise OpError(f"no widget {wid!r}; on this page: {ids}")

    def _dataset(self, ds: str) -> dict:
        if ds not in self.datasets:
            raise OpError(f"no dataset {ds!r}; datasets: {sorted(self.datasets)}")
        return self.datasets[ds]

    def columns(self, ds: str) -> dict[str, dict]:
        """name -> column meta of a dataset, calculated columns included"""
        cols = {c["name"]: c for c in self._dataset(ds)["columns"]}
        for c in self.doc.get("calc", []):
            if c["dataset"] == ds and c["name"] not in cols:
                kind = "cat" if re.search(r"\bif\s*\(", c["expr"]) and re.search(r"['\"]", c["expr"]) else "num"
                cols[c["name"]] = {"name": c["name"], "kind": kind, "expr": c["expr"]}
        return cols

    def _candidates(self, ds: str, kind: str, limit: int = 30) -> list[str]:
        return [n for n, c in self.columns(ds).items() if fits(kind, c.get("kind"))][:limit]

    def _roles(self, kind: str, plot: dict | None, second: bool = False) -> list[dict]:
        if kind == "plot":
            if second:
                return (plot.get("second") or {}).get("roles", []) if plot else []
            return plot["roles"] if plot else []
        return WIDGET_ROLES.get(kind, [])

    def _check_bind(self, kind: str, plot: dict | None, ds: str, bind: dict | None, *, second: bool = False, partial: bool = False) -> dict:
        roles = {r["key"]: r for r in self._roles(kind, plot, second)}
        cols = self.columns(ds)
        out: dict[str, Any] = {}
        for key, val in (bind or {}).items():
            if key not in roles:
                raise OpError(f"{'second dataset ' if second else ''}role {key!r} is not one of {list(roles)}")
            r = roles[key]
            if val is None or val == "" or val == []:
                out[key] = None  # remove (update)
                continue
            names = val if isinstance(val, list) else [val]
            for n in names:
                if not isinstance(n, str) or n not in cols:
                    raise OpError(f"dataset {ds!r} has no column {n!r} for role {key!r}; {r['kind']} columns: {self._candidates(ds, r['kind'])}")
                if not fits(r["kind"], cols[n].get("kind")):
                    raise OpError(f"column {n!r} is {cols[n].get('kind')}, role {key!r} needs {r['kind']}; candidates: {self._candidates(ds, r['kind'])}")
            if r.get("multi"):
                out[key] = names
            else:
                if len(names) > 1:
                    raise OpError(f"role {key!r} takes one column, got {names}")
                out[key] = names[0]
        if not partial:
            missing = [k for k, r in roles.items() if r.get("required") and not out.get(k)]
            if missing:
                hints = {k: self._candidates(ds, roles[k]["kind"], 12) for k in missing}
                raise OpError(f"missing required role(s) {missing}; candidates: {hints}")
        return out

    def _check_opts(self, kind: str, plot: dict | None, opts: dict | None) -> dict:
        defs = {o["key"]: o for o in ((plot or {}).get("options", []) if kind == "plot" else WIDGET_OPTIONS.get(kind, []))}
        out: dict[str, Any] = {}
        for k, v in (opts or {}).items():
            if k not in defs:
                raise OpError(f"option {k!r} is not one of {list(defs) or 'none'}")
            o = defs[k]
            t = o.get("type", "select")
            if t == "bool":
                v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
            elif t == "number":
                try:
                    v = float(v)
                except (TypeError, ValueError) as exc:
                    raise OpError(f"option {k!r} takes a number") from exc
                if "min" in o and v < o["min"] or "max" in o and v > o["max"]:
                    raise OpError(f"option {k!r} must be in {o.get('min')}..{o.get('max')}")
                v = int(v) if v.is_integer() else v
            elif t == "select":
                if o.get("choices") and str(v) not in o["choices"]:
                    raise OpError(f"option {k!r} must be one of {o['choices']}")
                v = str(v)
            else:
                v = "" if v is None else str(v)
            out[k] = v
        return out

    def _check_app(self, app: dict | None) -> dict:
        app = dict(app or {})
        aid = app.get("id", "simatlas")
        if self.apps and aid not in self.apps:
            raise OpError(f"app must be one of {list(self.apps)}")
        if aid not in APP_VIEWS:
            raise OpError(f"app must be one of {list(APP_VIEWS)}")
        info = self.apps.get(aid)
        if info is not None and not info.get("available", True):
            raise OpError(f"{aid} is not installed next to this host")
        samples = [s["id"] for s in (info or {}).get("samples", [])]
        if app.get("sample") and samples and app["sample"] not in samples:
            raise OpError(f"{aid} sample must be one of {samples}")
        if app.get("view") and app["view"] not in APP_VIEWS[aid]:
            raise OpError(f"{aid} view must be one of {list(APP_VIEWS[aid])}")
        out = {"id": aid, "view": app.get("view") or "map"}
        if app.get("sample") or samples:
            out["sample"] = app.get("sample") or samples[0]
        if app.get("path"):
            out["path"] = str(app["path"])
        return out

    def _place(self, page: dict, w: dict, x: int | None, y: int | None) -> None:
        ws = [o for o in page["widgets"] if o is not w]
        if x is None and y is None:
            w["x"], w["y"] = free_spot(ws, w["w"], w["h"])
        else:
            w["x"] = max(0, min(COLS - w["w"], int(x if x is not None else 0)))
            w["y"] = max(0, int(y if y is not None else 0))
        if w not in page["widgets"]:
            page["widgets"].append(w)
        settle(page["widgets"], w["id"])

    @staticmethod
    def _brief(w: dict) -> dict:
        keys = ("id", "kind", "title", "plot", "dataset", "bind", "dataset2", "bind2", "opts", "limit", "app", "x", "y", "w", "h")
        out = {k: w[k] for k in keys if w.get(k) not in (None, {}, "", False)}
        if w.get("kind") == "text":
            out["text"] = (w.get("text") or "")[:120]
        return out

    # ================================================================ reading
    def list_datasets(self) -> list[dict]:
        out = []
        for m in self.datasets.values():
            cols = []
            for n, c in self.columns(m["id"]).items():
                u = f", {c['unit']}" if c.get("unit") else ""
                cols.append(f"{n} ({c.get('kind')}{u})")
            out.append({"id": m["id"], "name": m.get("name"), "rows": m.get("rows"), "kind": m.get("kind"), "description": m.get("description", "")[:160], "columns": cols})
        return out

    def describe_dataset(self, dataset: str) -> dict:
        m = self._dataset(dataset)
        cols = []
        for n, c in self.columns(dataset).items():
            e = {"name": n, "kind": c.get("kind")}
            for k in ("unit", "min", "max", "expr"):
                if c.get(k) is not None:
                    e[k] = c[k]
            if c.get("labels"):
                e["labels"] = c["labels"][:30] + (["…"] if len(c["labels"]) > 30 else [])
            cols.append(e)
        return {"id": m["id"], "name": m.get("name"), "rows": m.get("rows"), "kind": m.get("kind"), "grid": m.get("grid"), "description": m.get("description"), "columns": cols}

    def list_plots(self, group: str | None = None) -> list[dict]:
        def roles(rs):
            return ", ".join(f"{r['key']}:{r['kind']}{'*' if r.get('required') else ''}{'[]' if r.get('multi') else ''}" for r in rs)
        out = []
        for p in self.plots.values():
            if group and p["group"] != group:
                continue
            e = {"id": p["id"], "name": p["name"], "group": p["group"], "blurb": p["blurb"], "roles": roles(p["roles"])}
            if p.get("second"):
                e["second"] = f"{p['second']['label']}: {roles(p['second']['roles'])}"
            out.append(e)
        return out

    def describe_plot(self, plot: str) -> dict:
        if plot not in self.plots:
            raise OpError(f"no plot {plot!r}; plots: {sorted(self.plots)}")
        return self.plots[plot]

    def get_dashboard(self) -> dict:
        d = self.doc
        return {
            "name": d["name"], "description": d.get("description", ""), "palette": d.get("palette", "atlas"), "colors": d.get("colors", {}),
            "current_page": self.page,
            "pages": [{"index": i, "name": p["name"], "widgets": [self._brief(w) for w in p["widgets"]]} for i, p in enumerate(d["pages"])],
            "calc": d.get("calc", []), "filters": d.get("filters", []),
        }

    def summary(self) -> str:
        """compact text of the current state (prepended to each assistant turn)"""
        d = self.doc
        lines = [f"Dashboard {d['name']!r}, theme {d.get('palette', 'atlas')}, page {self.page} of {len(d['pages'])}: "
                 + ", ".join(f"[{i}] {p['name']}" for i, p in enumerate(d["pages"]))]
        for w in self._page()["widgets"]:
            what = w.get("plot") or w["kind"]
            lines.append(f"- {w['id']} {what} {w.get('title') or ''!r} on {w.get('dataset') or '-'} at x{w['x']} y{w['y']} {w['w']}x{w['h']}")
        if d.get("filters"):
            lines.append("filters: " + json.dumps(d["filters"]))
        return "\n".join(lines)

    # ================================================================ widgets
    def add_widget(self, kind: str, plot: str | None = None, dataset: str | None = None, bind: dict | None = None,
                   options: dict | None = None, title: str | None = None, text: str | None = None,
                   x: int | None = None, y: int | None = None, w: int | None = None, h: int | None = None,
                   page: int | str | None = None, dataset2: str | None = None, bind2: dict | None = None,
                   app: dict | None = None, limit: bool | None = None) -> dict:
        args = dict(kind=kind, plot=plot, dataset=dataset, bind=bind, options=options, title=title, x=x, y=y, w=w, h=h, page=page)
        if kind not in KINDS:
            raise OpError(f"kind must be one of {list(KINDS)}")
        pg = self._page(page)
        dw, dh = SIZE[kind]
        wd: dict[str, Any] = {"id": _uid(), "kind": kind, "x": 0, "y": 0,
                              "w": max(2, min(COLS, int(w or dw))), "h": max(2, min(MAX_H, int(h or dh)))}
        p = None
        if kind == "plot":
            if not plot:
                raise OpError("a plot widget needs `plot` (see list_plots)")
            p = self.describe_plot(plot)
            wd["plot"] = plot
            ds = dataset or p["sample"]["dataset"]
            self._dataset(ds)
            b = bind
            if not b and ds == p["sample"]["dataset"]:
                b = p["sample"]["bind"]
            elif b and ds == p["sample"]["dataset"]:
                b = {**{k: v for k, v in p["sample"]["bind"].items() if k not in b}, **b}
            wd["dataset"] = ds
            wd["bind"] = {k: v for k, v in self._check_bind(kind, p, ds, b).items() if v}
            o = options if options is not None else (p["sample"].get("opts", {}) if ds == p["sample"]["dataset"] else {})
            wd["opts"] = self._check_opts(kind, p, o)
            if p.get("second"):
                ds2 = dataset2 if dataset2 is not None else (p["sample"].get("dataset2") if ds == p["sample"]["dataset"] else None)
                if ds2:
                    self._dataset(ds2)
                    b2 = bind2 if bind2 else (p["sample"].get("bind2", {}) if ds2 == p["sample"].get("dataset2") else {})
                    wd["dataset2"] = ds2
                    wd["bind2"] = {k: v for k, v in self._check_bind(kind, p, ds2, b2, second=True, partial=True).items() if v}
            elif dataset2:
                raise OpError(f"plot {plot!r} takes no second dataset")
            wd["title"] = title or p["name"]
        elif kind == "text":
            wd["text"] = text or (f"## {title}" if title else "## Notes")
            if title and text:
                wd["title"] = title
        elif kind == "app":
            wd["app"] = self._check_app(app)
            wd["title"] = title or {"simatlas": "SimAtlas", "logatlas": "LogAtlas"}[wd["app"]["id"]]
        else:
            if not dataset:
                raise OpError(f"a {kind} widget needs `dataset` (see list_datasets)")
            self._dataset(dataset)
            wd["dataset"] = dataset
            wd["bind"] = {k: v for k, v in self._check_bind(kind, None, dataset, bind).items() if v}
            wd["opts"] = self._check_opts(kind, None, options)
            wd["title"] = title or {"kpi": "KPI", "table": "Table", "crosstab": "Cross table", "filter": "Filters"}[kind]
        if limit:
            wd["limit"] = True
        self._place(pg, wd, x, y)
        self._note("add_widget", args, f"added {wd.get('plot') or kind} {wd['id']}")
        return self._brief(wd)

    def update_widget(self, id: str, title: str | None = None, plot: str | None = None, dataset: str | None = None,
                      bind: dict | None = None, options: dict | None = None, text: str | None = None, limit: bool | None = None,
                      dataset2: str | None = None, bind2: dict | None = None, app: dict | None = None) -> dict:
        args = dict(id=id, title=title, plot=plot, dataset=dataset, bind=bind, options=options, limit=limit)
        _, w = self._find(id)
        kind = w["kind"]
        if plot is not None:
            if kind != "plot":
                raise OpError("only plot widgets have a plot type")
            p = self.describe_plot(plot)
            old = self.plots.get(w.get("plot") or "")
            if not w.get("title") or (old and w.get("title") == old["name"]):
                w["title"] = p["name"]
            w["plot"] = plot
            ds = dataset or w.get("dataset")
            if ds == p["sample"]["dataset"] and bind is None:
                w["bind"], w["opts"] = copy.deepcopy(p["sample"]["bind"]), copy.deepcopy(p["sample"].get("opts", {}))
                if p.get("second") and p["sample"].get("dataset2"):
                    w["dataset2"], w["bind2"] = p["sample"]["dataset2"], copy.deepcopy(p["sample"].get("bind2", {}))
            else:
                # keep what still fits the new roles
                roles = {r["key"]: r for r in p["roles"]}
                cols = self.columns(ds) if ds else {}
                keep = {}
                for k, v in (w.get("bind") or {}).items():
                    if k in roles and all(fits(roles[k]["kind"], cols.get(n, {}).get("kind")) for n in (v if isinstance(v, list) else [v])):
                        keep[k] = v if roles[k].get("multi") or not isinstance(v, list) else v[0]
                w["bind"] = keep
                w["opts"] = {}
                if not p.get("second"):
                    w.pop("dataset2", None)
                    w.pop("bind2", None)
        p = self.plots.get(w.get("plot") or "") if kind == "plot" else None
        if dataset is not None:
            self._dataset(dataset)
            if dataset != w.get("dataset"):
                cols = self.columns(dataset)
                w["bind"] = {k: v for k, v in (w.get("bind") or {}).items() if all(n in cols for n in (v if isinstance(v, list) else [v]))}
                if p and dataset == p["sample"]["dataset"] and bind is None:
                    w["bind"] = copy.deepcopy(p["sample"]["bind"])
            w["dataset"] = dataset
        if bind is not None:
            if not w.get("dataset"):
                raise OpError("set a dataset first")
            merged = {**(w.get("bind") or {}), **self._check_bind(kind, p, w["dataset"], bind, partial=True)}
            w["bind"] = {k: v for k, v in merged.items() if v}
        if kind in ("plot", "crosstab") or kind in WIDGET_ROLES:
            if w.get("dataset"):
                self._check_bind(kind, p, w["dataset"], w.get("bind"), partial=kind in ("kpi", "table", "filter"))
        if dataset2 is not None:
            if not p or not p.get("second"):
                raise OpError("this widget takes no second dataset")
            if dataset2:
                self._dataset(dataset2)
                w["dataset2"] = dataset2
                if dataset2 == p["sample"].get("dataset2") and bind2 is None:
                    w["bind2"] = copy.deepcopy(p["sample"].get("bind2", {}))
            else:
                w.pop("dataset2", None)
                w.pop("bind2", None)
        if bind2 is not None:
            if not w.get("dataset2"):
                raise OpError("set dataset2 first")
            merged = {**(w.get("bind2") or {}), **self._check_bind(kind, p, w["dataset2"], bind2, second=True, partial=True)}
            w["bind2"] = {k: v for k, v in merged.items() if v}
        if options is not None:
            w["opts"] = {**(w.get("opts") or {}), **self._check_opts(kind, p, options)}
        if title is not None:
            w["title"] = title or None
            if not w["title"]:
                w.pop("title")
        if text is not None:
            if kind != "text":
                raise OpError("only text widgets have text")
            w["text"] = text
        if app is not None:
            if kind != "app":
                raise OpError("only app widgets have an app")
            w["app"] = self._check_app({**(w.get("app") or {}), **app})
        if limit is not None:
            if limit:
                w["limit"] = True
            else:
                w.pop("limit", None)
        self._note("update_widget", args, f"updated {id}")
        return self._brief(w)

    def move_widget(self, id: str, x: int, y: int, page: int | str | None = None) -> dict:
        pg, w = self._find(id)
        if page is not None:
            target = self._page(page)
            if target is not pg:
                pg["widgets"].remove(w)
                settle(pg["widgets"])
                pg = target
        self._place(pg, w, x, y)
        self._note("move_widget", dict(id=id, x=x, y=y, page=page), f"moved {id} to x{w['x']} y{w['y']}")
        return self._brief(w)

    def resize_widget(self, id: str, w: int, h: int) -> dict:
        pg, wd = self._find(id)
        wd["w"] = max(2, min(COLS, int(w)))
        wd["h"] = max(2, min(MAX_H, int(h)))
        wd["x"] = min(wd["x"], COLS - wd["w"])
        settle(pg["widgets"], id)
        self._note("resize_widget", dict(id=id, w=w, h=h), f"resized {id} to {wd['w']}x{wd['h']}")
        return self._brief(wd)

    def remove_widget(self, id: str) -> dict:
        pg, w = self._find(id)
        pg["widgets"].remove(w)
        settle(pg["widgets"])
        self._note("remove_widget", dict(id=id), f"removed {id}")
        return {"removed": id}

    def arrange(self, columns: int = 2, order: list[str] | None = None, page: int | str | None = None) -> dict:
        """Tidy a page: KPIs in a band on top, then the other tiles in rows of `columns` equal widths."""
        pg = self._page(page)
        ws = pg["widgets"]
        if order:
            rank = {wid: i for i, wid in enumerate(order)}
            ws.sort(key=lambda w: (rank.get(w["id"], len(rank)), w["y"], w["x"]))
        else:
            ws.sort(key=lambda w: (w["y"], w["x"]))
        cols = max(1, min(4, int(columns)))
        kpis = [w for w in ws if w["kind"] == "kpi"]
        rest = [w for w in ws if w["kind"] != "kpi"]
        y = 0
        if kpis:
            kw = max(3, COLS // len(kpis)) if len(kpis) <= 6 else 4
            for i, w in enumerate(kpis):
                w.update(x=(i * kw) % COLS, y=((i * kw) // COLS) * 4, w=kw, h=4)
            y = max(w["y"] + w["h"] for w in kpis)
        width = COLS // cols
        for i, w in enumerate(rest):
            w.update(x=(i % cols) * width, y=y + (i // cols) * 100, w=width if (i % cols) < cols - 1 else COLS - (cols - 1) * width)
        settle(ws)
        self._note("arrange", dict(columns=columns, page=page), f"arranged {len(ws)} tiles in {cols} columns")
        return {"widgets": [self._brief(w) for w in ws]}

    # ================================================================ pages
    def add_page(self, name: str) -> dict:
        self.doc["pages"].append({"id": _uid("p"), "name": name or f"Page {len(self.doc['pages']) + 1}", "widgets": []})
        self.page = len(self.doc["pages"]) - 1
        self._note("add_page", dict(name=name), f"added page {name!r}")
        return {"index": self.page, "name": self.doc["pages"][-1]["name"]}

    def rename_page(self, page: int | str, name: str) -> dict:
        p = self._page(page)
        p["name"] = name
        self._note("rename_page", dict(page=page, name=name), f"renamed page to {name!r}")
        return {"name": name}

    def remove_page(self, page: int | str) -> dict:
        if len(self.doc["pages"]) < 2:
            raise OpError("a dashboard keeps at least one page")
        p = self._page(page)
        self.doc["pages"].remove(p)
        self.page = min(self.page, len(self.doc["pages"]) - 1)
        self._note("remove_page", dict(page=page), f"removed page {p['name']!r}")
        return {"removed": p["name"]}

    def show_page(self, page: int | str) -> dict:
        p = self._page(page)
        self.page = self.doc["pages"].index(p)
        self._note("show_page", dict(page=page), f"showing {p['name']!r}")
        return {"index": self.page, "name": p["name"]}

    # ================================================================ data
    def _any_column(self, column: str) -> dict:
        for ds in self.datasets:
            c = self.columns(ds).get(column)
            if c:
                return c
        raise OpError(f"no dataset has a column {column!r}")

    def set_filter(self, column: str, values: list[str] | None = None, min: float | None = None, max: float | None = None) -> dict:
        """Filters are shared by column name across every dataset that has the column."""
        c = self._any_column(column)
        fs = [f for f in self.doc["filters"] if f["col"] != column]
        if c.get("kind") == "cat":
            if not values:
                raise OpError(f"{column!r} is a category: give `values` from {c.get('labels', [])[:30]}")
            labels = set()
            for ds in self.datasets:
                labels.update(self.columns(ds).get(column, {}).get("labels") or [])
            bad = [v for v in values if labels and v not in labels]
            if bad:
                raise OpError(f"{column!r} has no label(s) {bad}; labels: {sorted(labels)[:40]}")
            f = {"col": column, "kind": "set", "values": list(values)}
        else:
            if min is None and max is None:
                raise OpError(f"{column!r} is {c.get('kind')}: give `min` and / or `max`")
            lo = float(min) if min is not None else float(c.get("min") if c.get("min") is not None else -1e300)
            hi = float(max) if max is not None else float(c.get("max") if c.get("max") is not None else 1e300)
            f = {"col": column, "kind": "range", "min": lo, "max": hi}
        self.doc["filters"] = fs + [f]
        self._note("set_filter", dict(column=column, values=values, min=min, max=max), f"filter on {column}")
        return f

    def clear_filters(self, column: str | None = None) -> dict:
        before = len(self.doc["filters"])
        self.doc["filters"] = [f for f in self.doc["filters"] if column and f["col"] != column]
        self._note("clear_filters", dict(column=column), f"cleared {before - len(self.doc['filters'])} filter(s)")
        return {"filters": self.doc["filters"]}

    def add_calculated_column(self, dataset: str, name: str, expression: str) -> dict:
        cols = self.columns(dataset)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""):
            raise OpError("name must be an identifier (letters, digits, underscore)")
        stripped = re.sub(r"'[^']*'|\"[^\"]*\"", "", expression)
        refs = set(re.findall(r"\[([^\]]+)\]", stripped)) | {t for t in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", re.sub(r"\[[^\]]+\]", "", stripped)) if t.lower() not in EXPR_WORDS}
        missing = sorted(r for r in refs if r not in cols or r == name)
        if missing:
            raise OpError(f"unknown column(s) {missing} in {dataset!r}; columns: {list(cols)[:40]}")
        calc = [c for c in self.doc["calc"] if not (c["dataset"] == dataset and c["name"] == name)]
        calc.append({"dataset": dataset, "name": name, "expr": expression})
        self.doc["calc"] = calc
        self._note("add_calculated_column", dict(dataset=dataset, name=name, expression=expression), f"calculated {dataset}.{name}")
        return {"dataset": dataset, "name": name, "expr": expression}

    def remove_calculated_column(self, dataset: str, name: str) -> dict:
        before = len(self.doc["calc"])
        self.doc["calc"] = [c for c in self.doc["calc"] if not (c["dataset"] == dataset and c["name"] == name)]
        if len(self.doc["calc"]) == before:
            raise OpError(f"no calculated column {dataset}.{name}")
        self._note("remove_calculated_column", dict(dataset=dataset, name=name), f"removed {dataset}.{name}")
        return {"removed": f"{dataset}.{name}"}

    # ================================================================ looks
    def set_theme(self, palette: str) -> dict:
        if palette not in PALETTES:
            raise OpError(f"palette must be one of {list(PALETTES)}")
        if palette == "atlas":
            self.doc.pop("palette", None)
        else:
            self.doc["palette"] = palette
        self._note("set_theme", dict(palette=palette), f"theme {palette}")
        return {"palette": palette}

    def set_category_color(self, column: str, label: str, color: str | None) -> dict:
        c = self._any_column(column)
        if c.get("kind") != "cat":
            raise OpError(f"{column!r} is not a category column")
        if color is not None and color not in HUES and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise OpError(f"color must be one of {list(HUES)}, a #rrggbb hex, or null for automatic")
        allc = self.doc.setdefault("colors", {})
        m = allc.setdefault(column, {})
        if color:
            m[label] = color
        else:
            m.pop(label, None)
        if not m:
            allc.pop(column, None)
        if not allc:
            self.doc.pop("colors", None)
        self._note("set_category_color", dict(column=column, label=label, color=color), f"{column}={label} -> {color or 'auto'}")
        return {"column": column, "label": label, "color": color}

    def set_dashboard_info(self, name: str | None = None, description: str | None = None) -> dict:
        if name:
            self.doc["name"] = name
        if description is not None:
            self.doc["description"] = description
        self._note("set_dashboard_info", dict(name=name, description=description), "renamed" if name else "described")
        return {"name": self.doc["name"], "description": self.doc.get("description", "")}
