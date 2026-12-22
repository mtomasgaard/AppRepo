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

Visuals of LogAtlas / SimAtlas are plot widgets on their datasets (``source_visuals``); the
service adds them through ``add_widget`` and records the source in ``doc["sources"]``.

The layout rules are the UI's (``model.svelte.ts``): a 24-column grid, rows of 30 px, and a
layout mode per page: free (tiles stay where they are put, gaps kept; tiles in the way move
down), packed (tiles float up) or layered (tiles may overlap, front-to-back order by ``z``).
Sections are background panels: they never push or get pushed.

Agents work in this order (see ``find``): reuse a visual of an app (``list_app_visuals``,
``add_app_visual``), else use a library plot as a template (``list_plots``, ``add_widget``),
else draw a new plot from a spec (``add_custom_plot``).
"""

from __future__ import annotations

import copy
import json
import random
import re
import string
from datetime import date as _date
from pathlib import Path
from typing import Any

COLS = 24
MAX_H = 80
FIND_SAMPLES = 8  # projects per app that `find` opens when none is named
KINDS = ("plot", "text", "kpi", "table", "crosstab", "filter", "image", "section")
SIZE = {"plot": (8, 10), "text": (8, 3), "kpi": (4, 4), "table": (12, 9), "crosstab": (8, 8), "filter": (5, 10), "image": (6, 6), "section": (12, 12)}
LAYOUTS = ("free", "packed", "layered")
FRAMES = ("card", "flat", "none")
ALIGNS = ("left", "right", "top", "bottom", "width", "height", "size", "hspread")
LIVE_FUNCS = ("sum", "mean", "median", "min", "max", "last", "count", "distinct", "all", "marked")
LIVE_RE = re.compile(r"\{\{\s*([a-zA-Z]+)\s*\(\s*([^)]*?)\s*\)\s*(?:\|\s*([a-zA-Z0-9]+)\s*)?\}\}")
NUM_FORMATS = ("auto", "int", "dec1", "dec2", "pct", "compact")
PALETTES = ("basin", "jewel", "atlas", "ember", "forest", "lagoon", "dusk", "bloom")  # basin: the default (colors.ts PALETTES)
HUES = ("blue", "orange", "aqua", "yellow", "magenta", "green", "violet", "red")
AGGS = ("sum", "mean", "max", "min", "count", "distinct", "median", "last")
# roles of the non-plot widgets (same shape as a plot's roles)
WIDGET_ROLES = {
    "kpi": [{"key": "value", "kind": "any", "required": False, "multi": False}, {"key": "x", "kind": "numdate", "required": False, "multi": False}],
    "table": [{"key": "columns", "kind": "any", "required": False, "multi": True}],
    "filter": [{"key": "columns", "kind": "any", "required": False, "multi": True}],
    "crosstab": [{"key": "rows", "kind": "cat", "required": True, "multi": False}, {"key": "cols", "kind": "cat", "required": False, "multi": False},
                 {"key": "value", "kind": "num", "required": False, "multi": False}],
}
WIDGET_OPTIONS = {
    "kpi": [{"key": "agg", "type": "select", "choices": list(AGGS), "default": "sum"}, {"key": "at", "type": "select", "choices": ["last", "all"], "default": "last"},
            {"key": "format", "type": "select", "choices": ["auto", "int", "dec1", "dec2", "pct", "compact"], "default": "auto"},
            {"key": "unit", "type": "text", "default": ""}, {"key": "caption", "type": "text", "default": ""},
            {"key": "delta", "type": "select", "choices": ["auto", "off"], "default": "auto"}],
    "crosstab": [{"key": "agg", "type": "select", "choices": list(AGGS), "default": "sum"}],
    "text": [{"key": "size", "type": "select", "choices": ["s", "m", "l", "xl"], "default": "m"},
             {"key": "align", "type": "select", "choices": ["left", "center", "right"], "default": "left"},
             {"key": "valign", "type": "select", "choices": ["top", "middle", "bottom"], "default": "top"}],
    "image": [{"key": "fit", "type": "select", "choices": ["contain", "cover"], "default": "contain"}],
    "table": [{"key": "bars", "type": "json", "default": []}, {"key": "spark", "type": "json", "default": None}],
}
TABLE_HELP = ("bars: numeric columns of the table drawn as in-cell bars (scaled to the largest value in view), e.g. [\"cum_oil\"]; "
              "spark: a trend column per row from another dataset joined on a category column both have, "
              "{\"dataset\": \"production\", \"key\": \"well\", \"x\": \"date\", \"y\": \"oil_rate\"}.")
LOOK_HELP = ("highlight: categories to bring forward, comma separated (wells, platforms: labels of a category column the tile binds, "
             "or y column names on a line chart); the rest goes grey and the highlighted ones are named. "
             "refs: reference lines and bands on the axes, a list of {\"y\" or \"x\": value, label?, color?}; the value is a number, "
             "a date on a time axis (\"2030-01-01\"), a statistic of what the axis shows (mean, median, p10, p50, p90, min, max; "
             "P10 is the high case, as on S-curves) or a [from, to] band of those, e.g. "
             "[{\"y\": 0.15, \"label\": \"Cut-off\"}, {\"y\": \"mean\"}, {\"x\": [\"2030-01-01\", \"2032-01-01\"], \"label\": \"Plateau\"}]. "
             "A value outside the data widens the axis to show it.")
REF_STATS = {"mean", "avg", "average", "median", "p50", "p10", "p90", "min", "max"}
KPI_HELP = ("value: a number column (sum / mean / ...) or a category column (agg count or distinct: how many wells ...); "
            "x: a date or number column gives a sparkline and, with at last, the latest step; format auto / int / dec1 / dec2 / pct (a fraction "
            "shown as %) / compact; unit and caption replace the column's unit and the 'sum of column' line. With x and at last, a chip shows "
            "the change from the previous step (a percentage; for count / distinct the difference); delta off hides it. peek computes the same number.")
TEXT_HELP = (f"markdown (# heading, **bold**, - lists); live values {{{{fn(column)}}}} with fn in {list(LIVE_FUNCS)} on the "
             f"text's dataset follow the filters (and the tile's `where`); a format after a bar, {{{{mean(PHIE) | pct}}}}, "
             f"one of {list(NUM_FORMATS)}; add_heading makes a title tile")
EXPR_WORDS = {"abs", "sqrt", "exp", "ln", "log10", "log", "pow", "min", "max", "clamp", "round", "floor", "ceil", "if", "isnan",
              "coalesce", "year", "month", "day", "and", "or", "not", "nan", "pi", "e", "true", "false"}


# ------------------------------------------------------------------ custom plot spec (lib/plots/custom.ts)
MARKS = ("point", "line", "area", "bar", "rect", "text", "rule")
CHANNELS = ("x", "y", "color", "size", "text", "series")
SPEC_AGGS = ("sum", "mean", "count", "min", "max", "median", "p10", "p90", "first", "last")
ENC_KEYS = {"field", "value", "agg", "bin", "scale", "title", "sort", "zero"}
LAYER_KEYS = {"mark", "opacity", "stack", *CHANNELS}
SPEC_KEYS = {"layers", "rules", "legend", *LAYER_KEYS}
SPEC_HELP = {
    "what": "A custom plot draws layers of marks from one dataset. Use it only when no app visual and no library plot shows what is needed.",
    "marks": {
        "point": "one dot per row (or per group): x, y, optional color, size",
        "line": "lines along x, one per series (series field, or a category color); sorted by x",
        "area": "a line filled down to zero",
        "bar": "bars on a category or binned axis; the other axis aggregates (agg). Vertical when x is the category, horizontal when y is. color splits bars side by side; stack: true stacks them",
        "rect": "heat map cells: x and y categories or binned, color aggregates (agg mean / count ...)",
        "text": "labels at x, y from the text field",
        "rule": "a line across the plot at each row's x (x only) or y (y only)",
    },
    "encoding": {
        "field": "column name",
        "agg": list(SPEC_AGGS),
        "bin": "x / y, numeric: true (20 bins), a bin count (12), or {\"step\": 15} for bins of that width with edges on its multiples (the last bin includes its upper edge; the axis ticks sit on the edges); {\"step\": 15, \"anchor\": 1} puts the edges at 1, 16, 31 ... (blocks of 15 cells of a 1-based index: 1-15, 16-30 ...). Groups rows into bins (histograms, binned medians, heat-map blocks)",
        "scale": "linear | log (x / y)",
        "sort": "asc | desc: order a category axis by the other axis's value",
        "zero": "include zero in the axis (default for bars and areas)",
        "title": "axis or legend title",
        "value": "a constant: color hue name (blue, orange, aqua, yellow, magenta, green, violet, red) or #hex; size in px",
    },
    "grouping": "When any encoding has agg or bin, rows group by the plain fields (category x, color category, series ...) and each group is one mark.",
    "top_level": {"layers": "list of layers; each inherits the top-level encodings", "rules": "[{x: 0.1, label: 'Cut-off'}, {y: 50}] dashed reference lines", "legend": "false hides it"},
    "examples": [
        {"mark": "bar", "x": {"field": "zone"}, "y": {"field": "PHIE", "agg": "mean"}},
        {"mark": "bar", "x": {"field": "zone", "sort": "desc"}, "y": {"agg": "count"}, "color": {"field": "facies"}, "stack": True},
        {"mark": "bar", "x": {"field": "PHIE", "bin": 25}, "color": {"field": "facies"}, "stack": True},
        {"layers": [{"mark": "point", "x": {"field": "PHIE"}, "y": {"field": "PERM", "scale": "log"}, "color": {"field": "facies"}, "opacity": 0.6},
                    {"mark": "line", "x": {"field": "PHIE", "bin": 12}, "y": {"field": "PERM", "agg": "median"}, "color": {"value": "red"}}],
         "rules": [{"x": 0.08, "label": "Cut-off"}]},
        {"mark": "rect", "x": {"field": "zone"}, "y": {"field": "well"}, "color": {"field": "PHIE", "agg": "mean"}},
        {"mark": "line", "x": {"field": "date"}, "y": {"field": "oil_rate", "agg": "sum"}, "color": {"field": "well"}},
    ],
}

# ------------------------------------------------------------------ need matching (find)
_STOP = {"a", "an", "the", "of", "for", "per", "by", "and", "or", "to", "in", "on", "with", "vs", "versus", "over", "show", "plot", "chart",
         "graph", "see", "how", "what", "each", "all", "is", "are", "as", "at", "from", "i", "want", "need", "me", "my", "our", "it",
         "its", "this", "that", "view", "display", "visual", "visualization", "panel", "tile", "data", "value", "values"}
_SYN = {
    "rate": ["rate", "wopr", "fopr", "opr", "oil_rate", "qo"], "average": ["mean", "bar", "aggregate"], "mean": ["average", "bar"],
    "total": ["sum", "bar", "aggregate"], "sum": ["total", "bar"], "count": ["bar", "histogram"], "share": ["pie", "treemap", "bar"], "production": ["rate", "wopr", "fopr", "wopt", "fopt", "cum", "decline"],
    "oil": ["oil", "soil", "wopr", "fopr", "fopt", "wopt", "cum_oil", "stoiip"], "water": ["water", "wct", "wwct", "fwct", "swat", "sw", "wwpr", "wor"],
    "watercut": ["wct", "wwct", "fwct", "wctcum"], "cut": ["wct", "wwct", "fwct"], "pressure": ["pressure", "bhp", "wbhp", "fpr"],
    "cumulative": ["cum", "fopt", "wopt", "cum_oil", "ratecum"], "cum": ["cumulative", "fopt", "wopt"],
    "porosity": ["poro", "phi", "phie", "phit"], "permeability": ["perm", "permx", "poroperm"], "perm": ["permeability", "permx"],
    "poro": ["porosity", "phie", "phi"], "saturation": ["soil", "swat", "sw", "saturation"], "map": ["map", "spatial", "x", "y"],
    "spatial": ["map"], "time": ["date", "time", "line"], "trend": ["line", "date"], "history": ["date", "line"],
    "decline": ["decline", "arps"], "forecast": ["decline", "fan"], "uncertainty": ["fan", "realization", "p10", "p90", "cdf", "tornado", "run", "range", "spread"],
    "range": ["fan", "spread", "p10", "p90"], "spread": ["fan", "range"], "run": ["run", "realization", "ensemble"], "ensemble": ["run", "realization", "fan"],
    "scenario": ["run", "realization"], "log": ["logtrack", "gr", "rhob", "nphi", "track"], "track": ["logtrack", "log"],
    "distribution": ["histogram", "box", "violin", "cdf", "ridgeline"], "histogram": ["distribution"], "compare": ["bar", "box"],
    "crossplot": ["scatter", "crossplot"], "scatter": ["crossplot"], "correlation": ["correlation", "corrmatrix", "scatter"],
    "depth": ["depth", "md", "tvdss"], "3d": ["scatter3d"], "gas": ["gas", "fgor", "gor"], "gor": ["fgor", "gas"],
    "kpi": ["kpi"], "zone": ["zone", "zones"], "facies": ["facies"], "net": ["ntg"], "volume": ["stoiip", "grv", "volumetrics"],
    "volumetric": ["stoiip", "grv"], "economics": ["npv", "waterfall", "cashflow"], "npv": ["waterfall", "economics", "cashflow"], "top": ["tops", "surface", "bar"],
    "well": ["well", "wells"], "field": ["field"], "neutron": ["nphi", "ndx"], "density": ["rhob", "ndx"], "gamma": ["gr"],
    "resistivity": ["rt", "pickett"], "shale": ["vsh", "gr"],
    "rank": ["bar"], "ranked": ["bar"], "ranking": ["bar"], "largest": ["bar"], "biggest": ["bar"], "highest": ["bar"], "best": ["bar"],
    "lowest": ["bar"], "worst": ["bar"], "contributor": ["bar", "pareto"], "share": ["bar", "treemap", "pareto"],
    # plot round 2
    "pareto": ["pareto"], "80": ["pareto"], "most": ["pareto"], "contribution": ["pareto", "bar"], "cause": ["pareto"], "npt": ["pareto"], "downtime": ["pareto"],
    "target": ["bullet", "plan"], "plan": ["bullet", "dumbbell", "plan"], "actual": ["bullet", "dumbbell", "actual"],
    "goal": ["bullet"], "gauge": ["bullet"], "budget": ["bullet"], "before": ["dumbbell"], "after": ["dumbbell"],
    "change": ["dumbbell", "waterfall"], "delta": ["dumbbell"], "slope": ["dumbbell"], "eur": ["dumbbell", "eur", "decline"],
    "ridgeline": ["ridgeline"], "joyplot": ["ridgeline"], "shift": ["ridgeline"],
    "cash": ["cashflow"], "cashflow": ["cashflow"], "payback": ["cashflow"], "breakeven": ["cashflow"], "exposure": ["cashflow"],
    "typewell": ["typewell"], "typical": ["typewell"], "percentile": ["typewell", "fan"], "p50": ["typewell", "fan"],
    "drilling": ["daysdepth", "drilling"], "days": ["daysdepth", "day"], "rop": ["daysdepth"], "offset": ["daysdepth"],
    "benchmark": ["daysdepth", "bullet"], "proportion": ["vpc", "facies"], "vertical": ["vpc"], "vpc": ["vpc"],
    "capillary": ["shf", "pc"], "height": ["shf"], "fwl": ["shf"], "scal": ["shf", "relperm"], "section": ["section"],
    "barrel": ["section"], "gun": ["section"], "spacing": ["section"], "profile": ["section", "depthprofile"],
    # domain words (blind test 3)
    "injector": ["hall", "inj"], "injectivity": ["hall"], "injection": ["hall", "inj"], "inj": ["hall"],
    "coning": ["chan", "wor"], "channelling": ["chan", "wor"], "channeling": ["chan", "wor"], "breakthrough": ["chan", "wor", "wctcum"],
    "fracture": ["rose", "stereonet"], "orientation": ["rose", "stereonet"], "strike": ["rose", "stereonet"], "azimuth": ["rose"],
    "dip": ["stereonet"], "pole": ["stereonet"], "lithology": ["ndx", "mn"], "mineral": ["mn"], "mineralogy": ["mn", "ternary"],
    "composition": ["ternary"], "thin": ["ternary"], "qfl": ["ternary"], "petrography": ["ternary"],
    "relative": ["relperm"], "kr": ["relperm"], "krw": ["relperm"], "kro": ["relperm"],
    "contact": ["pressuredepth"], "rft": ["pressuredepth"], "mdt": ["pressuredepth"], "gradient": ["pressuredepth"], "owc": ["pressuredepth"],
    "gwc": ["pressuredepth"], "giip": ["pz"], "material": ["pz"], "schedule": ["timeline"], "rig": ["timeline"], "gantt": ["timeline"],
    "window": ["depthprofile"], "mud": ["depthprofile"], "sensitivity": ["tornado", "spider"], "bridge": ["waterfall"],
    "archie": ["pickett"], "heterogeneity": ["lorenz"], "lorenz": ["lorenz"], "capacity": ["lorenz"],
}
# words that ask for a sorted ranking (bars sorted high to low), and for a headline number
_RANK = {"rank", "ranked", "ranking", "largest", "biggest", "highest", "best", "top", "lowest", "worst", "contributor", "leader", "leading"}
_HEADLINE = {"kpi", "headline", "total", "number", "count", "many", "current", "latest", "today", "overall", "figure", "big"}


# what a role's column is usually called (beyond its key and label)
_ROLE_SYN = {"depth": ["md", "tvdss", "tvd", "depth"], "time": ["date", "time"], "start": ["start", "date"], "end": ["end", "date"],
             "well": ["well"], "realization": ["run", "realization", "real"], "cum": ["cum", "cumulative", "wopt", "fopt"],
             "rate": ["rate", "wopr", "fopr"], "pressure": ["pressure", "bhp", "fpr", "wbhp"], "phi": ["phie", "phit", "poro", "phi"],
             "perm": ["perm", "permx", "klogh"], "sw": ["sw", "swat", "swe"], "nphi": ["nphi", "tnph"], "rhob": ["rhob", "rhoz"],
             "rt": ["rt", "rdep", "ild"], "dt": ["dt", "dtc"], "facies": ["facies"], "lane": ["lane", "rig", "well"],
             "parameter": ["parameter", "param"], "low": ["low"], "high": ["high"], "base": ["base"], "step": ["step"],
             "azimuth": ["azimuth", "azi", "strike"], "dip": ["dip"], "gp": ["gp", "cum_gas", "fgpt"], "pz": ["pz", "p_z"]}
_GENERIC = {"x", "y", "z", "value", "color", "size", "label", "category", "series", "group", "subgroup", "columns", "axes", "fields",
            "curve", "curves", "tracks", "inputs", "output", "path", "fitby"}


AXIS_TERMS = {"x": ["easting"], "y": ["northing"], "z": ["depth", "tvdss"]}  # of a spatial plot
LABEL_STOP = {"x", "y", "z", "value", "colour", "size", "label", "category", "series", "group", "column", "axe", "curve", "by", "per", "split", "stack", "mean"}


def _role_terms(r: dict, p: dict) -> set[str]:
    """terms a column for role r of plot p is likely named by (empty: any column of the kind will do)"""
    key = r["key"]
    if key in _GENERIC:
        if key in ("x", "y", "z") and p.get("group") == "spatial":
            return {key, *AXIS_TERMS[key]}
        return _toks(r.get("label") or "") - LABEL_STOP
    return _toks(key + " " + (r.get("label") or "")) | set(_ROLE_SYN.get(key, []))


def _stem(t: str) -> str:
    if len(t) > 4 and t.endswith("ies"):
        return t[:-3] + "y"
    if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        return t[:-1]
    return t


def _toks(text: str) -> set[str]:
    out = set()
    for raw in re.findall(r"[a-z0-9]+(?:_[a-z0-9]+)*", (text or "").lower()):
        out.add(_stem(raw))
        for part in raw.split("_"):
            out.add(_stem(part))
    return {t for t in out if t and t not in _STOP}


def _terms(need: str) -> set[str]:
    return _toks(need)


def _score(want: set[str], name: str, rest: str) -> float:
    """how well a candidate (its name, then everything else about it) covers the need's terms"""
    nt, rt = _toks(name), _toks(rest)
    sc = 0.0
    for t in want:
        if t in nt:
            sc += 2
        elif t in rt:
            sc += 1.2
        else:
            syn = {_stem(s) for s in _SYN.get(t, [])}
            if syn & nt:
                sc += 1.2
            elif syn & rt:
                sc += 0.7
    return sc


def _natural(t: str) -> list:
    """natural sort key: P2 before P10 (the app's label order for calculated categories)"""
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", t)]


def _args_of(s: str) -> list[str]:
    """top-level comma-separated arguments of the text inside a call's parentheses"""
    out, depth, cur, q = [], 0, "", None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
            continue
        if ch in "'\"":
            q = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
            continue
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def calc_kind(expr: str, cols: dict[str, dict]) -> tuple[str, list[str]]:
    """What a calculated column's expression yields, as the app's evaluator decides it: a category
    ('cat', with the labels it can take, when they are literals) when a result can be text (a string
    literal, a category column, an if() / coalesce() branch that is one); else a number ('num')."""
    e = expr.strip()
    while e.startswith("(") and e.endswith(")") and len(_args_of(e[1:-1])) == 1 and _balanced(e[1:-1]):
        e = e[1:-1].strip()
    m = re.fullmatch(r"(['\"])(.*)\1", e, re.S)
    if m and m.group(1) not in m.group(2):
        return "cat", [m.group(2)] if m.group(2) else []
    m = re.fullmatch(r"\[([^\]]+)\]|([A-Za-z_][A-Za-z0-9_]*)", e)
    if m:
        c = cols.get(m.group(1) or m.group(2))
        if c and c.get("kind") == "cat":
            return "cat", list(c.get("labels") or [])
        return "num", []
    m = re.fullmatch(r"(if|coalesce)\s*\((.*)\)", e, re.S | re.I)
    if m and _balanced(m.group(2)):
        parts = _args_of(m.group(2))
        branches = parts[1:3] if m.group(1).lower() == "if" else parts
        kinds = [calc_kind(b, cols) for b in branches]
        if any(k == "cat" for k, _ in kinds):
            labels: list[str] = []
            for _, ls in kinds:
                labels += [x for x in ls if x not in labels]
            return "cat", sorted(labels, key=_natural)
    return "num", []


def _balanced(s: str) -> bool:
    depth, q = 0, None
    for ch in s:
        if q:
            q = None if ch == q else q
        elif ch in "'\"":
            q = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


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


def _yx(w: dict) -> tuple:
    return (w["y"], w["x"])


def arrange_list(widgets: list[dict], mode: str = "free", moved: tuple | list = ()) -> None:
    """Resolve overlaps after the `moved` tiles were put where wanted, as the UI does.

    free: moved and locked tiles stay; a tile in their way moves just below, and so on down the
    page; nothing floats up. packed: as free, then every tile floats up. layered: overlaps are
    allowed. Sections never push or get pushed."""
    for b in widgets:
        b["x"] = max(0, min(COLS - b["w"], b["x"]))
    if mode == "layered":
        return
    solid = [b for b in widgets if b.get("kind") != "section"]
    pins = [b for b in solid if b.get("locked")]
    lead = sorted((b for b in solid if not b.get("locked") and b["id"] in moved), key=_yx)
    others = sorted((b for b in solid if not b.get("locked") and b["id"] not in moved), key=_yx)
    placed = list(pins)

    def below(w: dict) -> None:
        while True:
            hit = next((p for p in placed if _overlap(w, p)), None)
            if hit is None:
                return
            w["y"] = hit["y"] + hit["h"]

    for f in lead:
        if mode == "packed":
            above = [o for o in others if o["y"] + o["h"] <= f["y"]] + placed
            while f["y"] > 0 and not any(_overlap({**f, "y": f["y"] - 1}, p) for p in above):
                f["y"] -= 1
        below(f)
        placed.append(f)
    for w in others:
        if mode == "packed":
            w["y"] = 0
        below(w)
        placed.append(w)


def settle(widgets: list[dict], fixed_id: str | None = None) -> None:
    """Gravity (packed) layout: `fixed` keeps its place, the others float up around it."""
    arrange_list(widgets, "packed", [fixed_id] if fixed_id else [])


def free_spot(widgets: list[dict], w: int, h: int, *, layered: bool = False, section: bool = False) -> tuple[int, int]:
    ws = [o for o in widgets if section or o.get("kind") != "section"]
    if layered and not section:
        return 0, max((o["y"] + o["h"] for o in ws), default=0)
    for y in range(400):
        for x in range(COLS - w + 1):
            if not any(_overlap({"x": x, "y": y, "w": w, "h": h}, o) for o in ws):
                return x, y
    return 0, max((o["y"] + o["h"] for o in ws), default=0)


class Canvas:
    def __init__(self, doc: dict | None, *, catalog: dict, datasets: list[dict], page: int = 0, sources: Any = None,
                 data: Any = None):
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
        self.page = max(0, min(int(page or 0), len(d["pages"]) - 1))
        self.log: list[dict] = []
        # app sources (LogAtlas / SimAtlas projects): an object with apps() and visuals(app, sample)
        self.sources = sources
        # dataset id -> the source it comes from (opened in this or an earlier call): a tile on it records the source
        self.ds_source: dict[str, dict] = {}
        # data(dataset_id) -> the dataset with its values (store.Dataset), for peek; None: values not reachable
        self.data = data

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
                kind, labels = calc_kind(c["expr"], cols)
                cols[c["name"]] = {"name": c["name"], "kind": kind, "expr": c["expr"], **({"labels": labels} if labels else {}),
                                   "calculated": True}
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
            if v is None:
                out[k] = None  # back to the default (update_widget drops it)
                continue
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
            elif t == "json":
                if isinstance(v, str):
                    try:
                        v = json.loads(v)
                    except ValueError as exc:
                        raise OpError(f"option {k!r} takes JSON: {exc}") from exc
            elif t == "select":
                if o.get("choices") and str(v) not in o["choices"]:
                    raise OpError(f"option {k!r} must be one of {o['choices']}")
                v = str(v)
            else:
                v = ", ".join(map(str, v)) if isinstance(v, list) else str(v)  # highlight may come as a list
            out[k] = v
        return out

    def _place(self, page: dict, w: dict, x: int | None, y: int | None) -> None:
        ws = [o for o in page["widgets"] if o is not w]
        layered = page.get("layout") == "layered"
        if x is None and y is None:
            w["x"], w["y"] = free_spot(ws, w["w"], w["h"], layered=layered, section=w["kind"] == "section")
        else:
            w["x"] = max(0, min(COLS - w["w"], int(x if x is not None else 0)))
            w["y"] = max(0, int(y if y is not None else 0))
        if w not in page["widgets"]:
            if layered and w["kind"] != "section" and "z" not in w:
                w["z"] = max((o.get("z", 0) for o in ws), default=0) + 1
            page["widgets"].append(w)
        self._settle(page, w["id"])

    def _settle(self, page: dict, *moved: str) -> None:
        arrange_list(page["widgets"], page.get("layout", "free"), moved)

    @staticmethod
    def _brief(w: dict) -> dict:
        keys = ("id", "kind", "title", "subtitle", "plot", "dataset", "bind", "dataset2", "bind2", "opts", "where", "limit", "x", "y", "w", "h",
                "frame", "hideTitle", "locked", "z", "origin")
        out = {k: w[k] for k in keys if k in ("x", "y", "w", "h") or w.get(k) not in (None, {}, [], "", False)}
        if w.get("kind") in ("text", "section") and w.get("text"):
            out["text"] = (w.get("text") or "")[:160]
        if w.get("image"):
            out["image"] = w["image"][:40] + ("…" if len(w["image"]) > 40 else "")
        if out.get("opts", {}).get("spec"):
            out["opts"] = {**out["opts"], "spec": "(custom spec; describe_widget shows it)"}
        return out

    # ================================================================ reading
    def list_datasets(self) -> list[dict]:
        """Every dataset with its columns (name, kind, unit). App sources add theirs once opened."""
        out = []
        for m in self.datasets.values():
            cols = []
            for n, c in self.columns(m["id"]).items():
                u = f", {c['unit']}" if c.get("unit") else ""
                cols.append(f"{n} ({c.get('kind')}{u})")
            out.append({"id": m["id"], "name": m.get("name"), "rows": m.get("rows"), "kind": m.get("kind"), "description": m.get("description", "")[:160], "columns": cols})
        return out

    def describe_dataset(self, dataset: str) -> dict:
        """A dataset's columns: kind (num / cat / date), unit, range, category labels."""
        m = self._dataset(dataset)
        cols = []
        for n, c in self.columns(dataset).items():
            e = {"name": n, "kind": c.get("kind")}
            for k in ("title", "unit", "min", "max", "expr"):
                if c.get(k) is not None:
                    e[k] = c[k]
            if c.get("labels"):
                e["labels"] = c["labels"][:30] + (["…"] if len(c["labels"]) > 30 else [])
            cols.append(e)
        return {"id": m["id"], "name": m.get("name"), "rows": m.get("rows"), "kind": m.get("kind"), "grid": m.get("grid"), "description": m.get("description"),
                **({"case": f"every label of {m['case']!r} holds a full set of rows: a tile that does not use it shows {self._labels(dataset, m['case'])[0]!r} only"}
                   if m.get("case") and len(self._labels(dataset, m["case"])) > 1 else {}), "columns": cols}

    def _labels(self, dataset: str, column: str) -> list[str]:
        return self.columns(dataset).get(column, {}).get("labels") or []

    def list_plots(self, group: str | None = None) -> list[dict]:
        """The library's plot types with their roles (key:kind, * required, [] several columns)."""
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
        """A library plot (its roles, options and sample binding), or a tile kind (kpi, table, crosstab, filter, text, image, section: its roles and options)."""
        if plot in self.plots:
            p = self.plots[plot]
            keys = {o["key"] for o in p.get("options", [])}
            return {**p, "help": LOOK_HELP} if keys & {"highlight", "refs"} else p
        if plot in KINDS and plot != "plot":
            out = {"kind": plot, "roles": WIDGET_ROLES.get(plot, []), "options": WIDGET_OPTIONS.get(plot, []), "size": list(SIZE[plot])}
            if plot == "kpi":
                out["help"] = KPI_HELP
            if plot == "table":
                out["help"] = TABLE_HELP
            if plot == "text":
                out["help"] = TEXT_HELP
            return out
        raise OpError(f"no plot {plot!r}; plots: {sorted(self.plots)}; tile kinds: {[k for k in KINDS if k != 'plot']}")

    def _plot(self, plot: str) -> dict:
        if plot not in self.plots:
            raise OpError(f"no plot {plot!r}; plots: {sorted(self.plots)}")
        return self.plots[plot]

    def describe_widget(self, id: str) -> dict:
        """One tile in full (a custom plot's spec included), with what its kind or plot can bind and set."""
        pg, w = self._find(id)
        out = {"page": self.doc["pages"].index(pg), **copy.deepcopy(w)}
        if w.get("image", "").startswith("data:"):
            out["image"] = w["image"][:40] + "…"
        if w["kind"] == "plot":
            p = self.plots.get(w.get("plot") or "")
            if p:
                out["plot_roles"] = p["roles"]
                out["plot_options"] = p.get("options", [])
        else:
            k = self.describe_plot(w["kind"])
            out["kind_roles"], out["kind_options"] = k["roles"], k["options"]
        return out

    def get_dashboard(self) -> dict:
        """The whole dashboard: pages and their tiles (positions, bindings), filters, calculated columns, theme."""
        d = self.doc
        return {
            "name": d["name"], "description": d.get("description", ""), "palette": d.get("palette", "basin"), "domain_colors": d.get("semantic", True) is not False, "colors": d.get("colors", {}),
            "current_page": self.page,
            "pages": [{"index": i, "name": p["name"], "layout": p.get("layout", "free"), "fit": bool(p.get("fit")),
                       "rows": max([w["y"] + w["h"] for w in p["widgets"]] or [0]), "widgets": [self._brief(w) for w in p["widgets"]]}
                      for i, p in enumerate(d["pages"])],
            "sources": d.get("sources", []),
            "calc": d.get("calc", []), "filters": d.get("filters", []),
        }

    def summary(self) -> str:
        """compact text of the current state (prepended to each assistant turn)"""
        d = self.doc
        lines = [f"Dashboard {d['name']!r}, theme {d.get('palette', 'basin')}, page {self.page} of {len(d['pages'])}: "
                 + ", ".join(f"[{i}] {p['name']}" for i, p in enumerate(d["pages"]))]
        for w in self._page()["widgets"]:
            what = w.get("plot") or w["kind"]
            lines.append(f"- {w['id']} {what} {w.get('title') or ''!r} on {w.get('dataset') or '-'} at x{w['x']} y{w['y']} {w['w']}x{w['h']}")
        if d.get("filters"):
            lines.append("filters: " + json.dumps(d["filters"], ensure_ascii=False, separators=(",", ":")))
        return "\n".join(lines)

    # ================================================================ widgets
    def add_widget(self, kind: str, plot: str | None = None, dataset: str | None = None, bind: dict | None = None,
                   options: dict | None = None, title: str | None = None, text: str | None = None,
                   x: int | None = None, y: int | None = None, w: int | None = None, h: int | None = None,
                   page: int | str | None = None, dataset2: str | None = None, bind2: dict | None = None,
                   limit: bool | None = None, frame: str | None = None, hide_title: bool | None = None, locked: bool | None = None,
                   image: str | None = None, origin: str | None = None, where: Any = None, subtitle: str | None = None) -> dict:
        """Add a tile. kind plot (a library plot: plot, dataset, bind role -> column(s), options), text (markdown; live values {{sum(col)}} with dataset), kpi, table, crosstab, filter (dataset, bind), image (image: data URI, URL or file path) or section. Placed at x, y (grid cells, 24 columns) or in the first free spot; w, h in cells. frame card / flat / none, hide_title, locked. subtitle: a short line after the title in lighter ink (measure · unit · filter, e.g. "Sm3/d · producers"). where: the tile's own filters, e.g. {"run": "base"} (on top of the shared filters)."""
        args = dict(kind=kind, plot=plot, dataset=dataset, bind=bind, options=options, title=title, x=x, y=y, w=w, h=h, page=page)
        if kind not in KINDS:
            raise OpError(f"kind must be one of {list(KINDS)}")
        if kind == "plot" and plot == "custom":
            spec = (options or {}).get("spec")
            if spec is None:
                raise OpError("a custom plot needs options.spec (or use add_custom_plot)")
            return self.add_custom_plot(dataset=dataset or "", spec=spec, title=title, x=x, y=y, w=w, h=h, page=page,
                                        frame=frame, hide_title=hide_title, limit=limit, where=where, subtitle=subtitle)
        pg = self._page(page)
        dw, dh = SIZE[kind]
        wd: dict[str, Any] = {"id": _uid(), "kind": kind, "x": 0, "y": 0,
                              "w": max(2, min(COLS, int(w or dw))), "h": max(2, min(MAX_H, int(h or dh)))}
        p = None
        if kind == "plot":
            if not plot:
                raise OpError("a plot widget needs `plot` (see list_plots)")
            p = self._plot(plot)
            wd["plot"] = plot
            ds = dataset or p["sample"]["dataset"]
            self._dataset(ds)
            b = bind
            if not b and ds == p["sample"]["dataset"]:
                b = p["sample"]["bind"]
            elif b and ds == p["sample"]["dataset"]:
                # a partial binding on the sample dataset takes the sample's *required* roles it lacks, never its
                # optional ones (a colour, series or size nobody asked for)
                req = {r["key"] for r in p["roles"] if r.get("required")}
                b = {**{k: v for k, v in p["sample"]["bind"].items() if k not in b and k in req}, **b}
            wd["dataset"] = ds
            wd["bind"] = {k: v for k, v in self._check_bind(kind, p, ds, b).items() if v}
            o = options if options is not None else (p["sample"].get("opts", {}) if ds == p["sample"]["dataset"] else {})
            wd["opts"] = {k: v for k, v in self._check_opts(kind, p, o).items() if v is not None}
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
            if dataset:
                self._dataset(dataset)
                wd["dataset"] = dataset
            self._check_live(wd)
            o = self._check_opts(kind, None, options)
            if o:
                wd["opts"] = o
        elif kind == "image":
            wd["image"] = self._image(image) if image else None
            if not wd["image"]:
                wd.pop("image")
            if title:
                wd["title"] = title
            o = self._check_opts(kind, None, options)
            if o:
                wd["opts"] = o
            wd.setdefault("hideTitle", True)
            wd.setdefault("frame", "none")
        elif kind == "section":
            wd["title"] = title or "Section"
            if text:
                wd["text"] = text
            wd.setdefault("frame", "flat")
        else:
            if not dataset:
                raise OpError(f"a {kind} widget needs `dataset` (see list_datasets)")
            self._dataset(dataset)
            wd["dataset"] = dataset
            wd["bind"] = {k: v for k, v in self._check_bind(kind, None, dataset, bind).items() if v}
            wd["opts"] = {k: v for k, v in self._check_opts(kind, None, options).items() if v is not None}
            wd["title"] = title or {"kpi": "KPI", "table": "Table", "crosstab": "Cross table", "filter": "Filters"}[kind]
            if kind == "kpi":
                self._check_kpi(wd)
            if kind == "table":
                self._check_table(wd)
        if where:
            if kind in ("image", "section", "filter"):
                raise OpError(f"a {kind} tile takes no where")
            wd["where"] = self._check_where(wd, where)
        if limit:
            wd["limit"] = True
        self._looks(wd, frame, hide_title, locked, subtitle)
        if kind == "plot":
            self._check_column_opts(wd)
            wd["origin"] = origin or "library"
        for d in (wd.get("dataset"), wd.get("dataset2")):
            self._use_source(d)
        self._place(pg, wd, x, y)
        self._note("add_widget", args, f"added {wd.get('plot') or kind} {wd['id']}")
        out = self._brief(wd)
        note = self._scope_note(wd)
        return {**out, "note": note} if note else out

    def _check_where(self, wd: dict, where: Any) -> list[dict]:
        """A tile's own filters, canonical: [{col, kind set, values} | {col, kind range, min, max}]. Takes that list,
        or the short form {"run": "base", "zone": ["A", "B"], "PHIE": {"min": 0.1}} (a [lo, hi] pair on a number column)."""
        if isinstance(where, str):
            try:
                where = json.loads(where)
            except ValueError as exc:
                raise OpError(f"where takes JSON: {exc}") from exc
        if isinstance(where, dict):
            items = []
            for col, v in where.items():
                if isinstance(v, dict):
                    items.append({"col": col, **v})
                else:
                    items.append({"col": col, "values": v})
        elif isinstance(where, list):
            items = [dict(f) for f in where if isinstance(f, dict)]
            if len(items) != len(where):
                raise OpError("where is a list of {col, values} / {col, min, max} or a dict column -> value(s)")
        else:
            raise OpError('where is a dict like {"run": "base"} or {"PHIE": {"min": 0.1, "max": 0.3}}, or a list of filters')
        dss = [d for d in (wd.get("dataset"), wd.get("dataset2")) if d]
        if not dss:
            raise OpError("where needs the tile's dataset")
        out = []
        for f in items:
            col = f.get("col") or f.get("column")
            cs = [self.columns(d)[col] for d in dss if col in self.columns(d)]
            if not cs:
                raise OpError(f"where: no column {col!r} in {dss}; columns: {list(self.columns(dss[0]))[:40]}")
            c = cs[0]
            # the names agents reach for: values, in, value, eq, labels
            vals = next((f[k] for k in ("values", "in", "value", "eq", "labels") if f.get(k) not in (None, "", [])), None)
            unknown = sorted(set(f) - {"col", "column", "kind", "values", "in", "value", "eq", "labels", "min", "max"})
            if unknown:
                raise OpError(f"where: unknown key(s) {unknown} in the filter on {col!r}; use values (labels to keep) or min / max")
            if c.get("kind") == "cat":
                vals = vals if isinstance(vals, list) else [vals] if vals not in (None, "") else []
                if not vals:
                    raise OpError(f"where: {col!r} is a category: give the label(s) to keep from {(c.get('labels') or [])[:30]}")
                labels = set()
                for x in cs:
                    labels.update(x.get("labels") or [])
                bad = [v for v in vals if labels and str(v) not in labels]
                if bad:
                    raise OpError(f"where: {col!r} has no label(s) {bad}; labels: {sorted(labels, key=_natural)[:40]}")
                out.append({"col": col, "kind": "set", "values": [str(v) for v in vals]})
            else:
                lo, hi = f.get("min"), f.get("max")
                if isinstance(vals, list) and len(vals) == 2 and lo is None and hi is None:
                    lo, hi = vals
                if lo is None and hi is None:
                    raise OpError(f"where: {col!r} is {c.get('kind')}: give min and / or max")
                try:  # an end left out stays open
                    lo = float(lo) if lo is not None else -1e300
                    hi = float(hi) if hi is not None else 1e300
                except (TypeError, ValueError) as exc:
                    raise OpError(f"where: min / max of {col!r} must be numbers") from exc
                out.append({"col": col, "kind": "range", "min": lo, "max": hi})
        return out

    def _check_table(self, wd: dict) -> None:
        o = wd.get("opts") or {}
        cols = self.columns(wd["dataset"])
        shown = (wd.get("bind") or {}).get("columns") or []
        shown = shown if isinstance(shown, list) else [shown]
        bars = o.get("bars")
        if bars:
            if not isinstance(bars, list) or not all(isinstance(b, str) for b in bars):
                raise OpError("bars takes a list of column names, e.g. [\"cum_oil\"]")
            nums = [n for n, c in cols.items() if c.get("kind") == "num"]
            bad = [b for b in bars if b not in nums]
            if bad:
                raise OpError(f"bars takes numeric columns of {wd['dataset']}: {bad} are not; numeric: {nums}")
            hidden = [b for b in bars if shown and b not in shown]
            if hidden:
                raise OpError(f"bars {hidden} are not among the table's columns {shown}: add them to bind.columns")
        sp = o.get("spark")
        if sp:
            if not isinstance(sp, dict) or not all(sp.get(k) for k in ("dataset", "key", "x", "y")):
                raise OpError("spark takes {dataset, key, x, y}: " + TABLE_HELP)
            other = self.columns(sp["dataset"]) if sp["dataset"] in self.datasets else None
            if other is None:
                raise OpError(f"spark: no dataset {sp['dataset']!r}; datasets: {sorted(self.datasets)}")
            keys = [n for n, c in other.items() if c.get("kind") == "cat" and cols.get(n, {}).get("kind") == "cat"]
            if sp["key"] not in keys:
                raise OpError(f"spark key must be a category column of both {wd['dataset']} and {sp['dataset']}: {keys or 'none in common'}")
            if other.get(sp["x"], {}).get("kind") not in ("num", "date"):
                raise OpError(f"spark x must be a date or number column of {sp['dataset']}")
            if other.get(sp["y"], {}).get("kind") != "num":
                raise OpError(f"spark y must be a numeric column of {sp['dataset']}")
            self._use_source(sp["dataset"])

    def _check_kpi(self, wd: dict) -> None:
        v = (wd.get("bind") or {}).get("value")
        agg = (wd.get("opts") or {}).get("agg", "sum")
        if v and self.columns(wd["dataset"]).get(v, {}).get("kind") == "cat" and agg not in ("count", "distinct"):
            raise OpError(f"{v!r} is a category column: a KPI on it counts (options.agg count or distinct), not {agg!r}")
        if agg == "distinct" and not v:
            raise OpError("agg distinct counts the different values of a column: bind value")

    def _scope_note(self, wd: dict) -> str | None:
        """a one-well plot (decline: scope well) titled as the field or a total: say so (the agent meant the sum)"""
        p = self.plots.get(wd.get("plot") or "")
        if not p or not any(o["key"] == "scope" for o in p.get("options", [])):
            return None
        o = wd.get("opts") or {}
        if o.get("scope", "well") == "all":
            return None
        if _toks(f"{wd.get('title', '')} {wd.get('subtitle', '')}") & {"field", "total", "all", "overall", "sum"}:
            return (f"this {wd['plot']} shows one well ({o.get('well') or 'the marked or first'}): "
                    "options {\"scope\": \"all\"} sums every well into the field")
        return None

    def _check_column_opts(self, wd: dict) -> None:
        """options that name columns or values: trellis (a category column), highlight (its labels), refs (values on the axes)"""
        o = wd.get("opts") or {}
        cols = self.columns(wd.get("dataset") or "")
        t = o.get("trellis")
        if t:
            cats = [n for n, c in cols.items() if c.get("kind") == "cat"]
            if t not in cats:
                raise OpError(f"trellis takes a category column of {wd.get('dataset')}: {cats}")
        hl = o.get("highlight")
        if hl:
            want = [x.strip() for x in str(hl).split(",") if x.strip()]
            bound = [n for v in (wd.get("bind") or {}).values() for n in (v if isinstance(v, list) else [v]) if n]
            names: list[str] = []
            for n in bound:
                c = cols.get(n) or {}
                if c.get("kind") == "cat":
                    names += c.get("labels") or []
            y = (wd.get("bind") or {}).get("y")
            if wd.get("plot") == "line" and y:
                names += y if isinstance(y, list) else [y]
            low = {n.lower() for n in names if n}
            bad = [x for x in want if x.lower() not in low]
            if bad:
                cat_cols = [n for n in bound if (cols.get(n) or {}).get("kind") == "cat"]
                hint = f"labels of {cat_cols}: {sorted(set(names), key=_natural)[:30]}" if cat_cols else "bind a category column (colour, series, label) to highlight its labels"
                raise OpError(f"highlight: {bad} not found; it takes {hint}")
            o["highlight"] = ", ".join(want)
        refs = o.get("refs")
        if refs not in (None, "", []):
            if isinstance(refs, dict):
                refs = o["refs"] = [refs]
            if not isinstance(refs, list) or len(refs) > 12:
                raise OpError("refs takes a list of up to 12 references: " + LOOK_HELP)
            for r in refs:
                if not isinstance(r, dict) or sum(k in r for k in ("x", "y")) != 1:
                    raise OpError(f"each ref has one of x or y: {r!r}; " + LOOK_HELP)
                extra = set(r) - {"x", "y", "label", "color"}
                if extra:
                    raise OpError(f"a ref takes x or y, label, color: not {sorted(extra)}")
                v = r.get("x", r.get("y"))
                if isinstance(v, list) and len(v) != 2:
                    raise OpError(f"a band takes [from, to]: {v!r}")
                for x in v if isinstance(v, list) else [v]:
                    if isinstance(x, bool) or not isinstance(x, (int, float, str)):
                        raise OpError(f"a ref value is a number, a date, or one of {sorted(REF_STATS)}: {x!r}")
                    if isinstance(x, str) and x.strip().lower() not in REF_STATS:
                        try:
                            float(x)
                        except ValueError:
                            try:
                                _date.fromisoformat(x.strip()[:10])
                            except ValueError as exc:
                                raise OpError(f"a ref value is a number, a date (2030-01-01), or one of {sorted(REF_STATS)}: {x!r}") from exc
                if "label" in r and (not isinstance(r["label"], str) or len(r["label"]) > 60):
                    raise OpError("a ref label is text of up to 60 characters")
                if "color" in r and not isinstance(r["color"], str):
                    raise OpError("a ref color is a CSS colour, e.g. \"#c0392b\"")

    def _looks(self, wd: dict, frame: str | None, hide_title: bool | None, locked: bool | None, subtitle: str | None = None) -> None:
        if subtitle is not None:
            if wd.get("kind") in ("image",) and subtitle:
                raise OpError("an image tile has no subtitle")
            if subtitle:
                wd["subtitle"] = str(subtitle)[:120]
            else:
                wd.pop("subtitle", None)
        if frame is not None:
            if frame not in FRAMES:
                raise OpError(f"frame must be one of {list(FRAMES)}")
            wd["frame"] = frame
        if hide_title is not None:
            if hide_title:
                wd["hideTitle"] = True
            else:
                wd.pop("hideTitle", None)
        if locked is not None:
            if locked:
                wd["locked"] = True
            else:
                wd.pop("locked", None)

    def _check_live(self, wd: dict) -> None:
        """live values in text: {{fn(column)}} on the text's dataset"""
        toks = LIVE_RE.findall(wd.get("text") or "")
        if not toks:
            return
        ds = wd.get("dataset")
        if not ds:
            raise OpError(f"live values {['{{%s(%s)}}' % t[:2] for t in toks][:3]} need the text's `dataset`")
        cols = self.columns(ds)
        for fn, col, form in toks:
            if form and form.lower() not in NUM_FORMATS:
                raise OpError(f"live value format {form!r} is not one of {list(NUM_FORMATS)} (as the KPI format), e.g. {{{{mean(PHIE) | pct}}}}")
            if fn.lower() not in LIVE_FUNCS:
                raise OpError(f"live value function {fn!r} is not one of {list(LIVE_FUNCS)}")
            if col and col not in cols:
                raise OpError(f"live value column {col!r} is not in {ds!r}; columns: {list(cols)[:40]}")
            if not col and fn.lower() != "count":
                raise OpError(f"{{{{{fn}()}}}} needs a column, e.g. {{{{{fn}({next(iter(cols))})}}}}")

    @staticmethod
    def _image(src: str) -> str:
        """a data URI or http(s) URL as given; a local file path becomes a data URI"""
        if src.startswith(("data:image/", "http://", "https://")):
            return src
        p = Path(src).expanduser()
        if not p.is_file():
            raise OpError("image must be a data:image/... URI, an http(s) URL or a path to an image file")
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".svg": "image/svg+xml", ".webp": "image/webp"}.get(p.suffix.lower())
        if not mime:
            raise OpError("image files: png, jpg, gif, svg or webp")
        data = p.read_bytes()
        if len(data) > 4 * 1024 * 1024:
            raise OpError("image is over 4 MB")
        import base64

        return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")

    def update_widget(self, id: str, title: str | None = None, plot: str | None = None, dataset: str | None = None,
                      bind: dict | None = None, options: dict | None = None, text: str | None = None, limit: bool | None = None,
                      dataset2: str | None = None, bind2: dict | None = None, frame: str | None = None, hide_title: bool | None = None,
                      locked: bool | None = None, image: str | None = None, where: Any = None, subtitle: str | None = None) -> dict:
        """Change a tile: title, subtitle ("" removes it), plot type, dataset, bind (merged; a role set to null is removed), options (merged; an option set to null goes back to its default), text, limit to marked rows, frame, hide_title, locked, image, where (the tile's own filters; replaces them, {} removes them)."""
        _, w = self._find(id)
        before, logged = copy.deepcopy(w), len(self.log)
        try:
            return self._update_all(w, id, title, plot, dataset, bind, options, text, limit, dataset2, bind2, frame, hide_title, locked, image, where, subtitle)
        except OpError:  # a refused change leaves the tile as it was
            w.clear()
            w.update(before)
            del self.log[logged:]
            raise

    def _update_all(self, w: dict, id: str, title, plot, dataset, bind, options, text, limit, dataset2, bind2, frame, hide_title, locked, image,
                    where, subtitle) -> dict:
        out = self._update(id, title, plot, dataset, bind, options, text, limit, dataset2, bind2, frame, hide_title, locked, image)
        if subtitle is not None:
            self._looks(w, None, None, None, subtitle)
            out = self._brief(w)
        if where is not None:
            if where in ({}, [], ""):
                w.pop("where", None)
            else:
                if w["kind"] in ("image", "section", "filter"):
                    raise OpError(f"a {w['kind']} tile takes no where")
                w["where"] = self._check_where(w, where)
            out = self._brief(w)
        if w["kind"] == "kpi":
            self._check_kpi(w)
        if w["kind"] == "table":
            self._check_table(w)
        if w["kind"] == "plot":
            self._check_column_opts(w)
        for d in (w.get("dataset"), w.get("dataset2")):
            self._use_source(d)
        return out

    def _update(self, id: str, title: str | None, plot: str | None, dataset: str | None, bind: dict | None, options: dict | None,
                text: str | None, limit: bool | None, dataset2: str | None, bind2: dict | None, frame: str | None,
                hide_title: bool | None, locked: bool | None, image: str | None) -> dict:
        args = dict(id=id, title=title, plot=plot, dataset=dataset, bind=bind, options=options, limit=limit)
        _, w = self._find(id)
        kind = w["kind"]
        self._looks(w, frame, hide_title, locked)
        if image is not None:
            if kind != "image":
                raise OpError("only image widgets have an image")
            if image:
                w["image"] = self._image(image)
            else:
                w.pop("image", None)
        if kind == "plot" and w.get("plot") == "custom" and plot in (None, "custom") and (options or {}).get("spec") is not None:
            spec, fields = self.check_spec(dataset or w["dataset"], options["spec"])
            options = {k: v for k, v in options.items() if k != "spec"}
            w["opts"] = {**(w.get("opts") or {}), "spec": spec}
            w["bind"] = {"fields": fields}
            if dataset:
                w["dataset"] = dataset
                dataset = None
        if kind in ("text", "section", "image"):
            if dataset is not None:
                if kind != "text":
                    raise OpError(f"a {kind} widget has no dataset")
                if dataset:
                    self._dataset(dataset)
                    w["dataset"] = dataset
                else:
                    w.pop("dataset", None)
            if text is not None:
                if kind == "image":
                    raise OpError("image widgets have no text")
                w["text"] = text
            if kind == "text":
                self._check_live(w)
            if options is not None:
                w["opts"] = {k: v for k, v in {**(w.get("opts") or {}), **self._check_opts(kind, None, options)}.items() if v is not None}
            if title is not None:
                if title:
                    w["title"] = title
                else:
                    w.pop("title", None)
            self._note("update_widget", args, f"updated {id}")
            return self._brief(w)
        if plot is not None:
            if kind != "plot":
                raise OpError("only plot widgets have a plot type")
            p = self._plot(plot)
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
            w["opts"] = {k: v for k, v in {**(w.get("opts") or {}), **self._check_opts(kind, p, options)}.items() if v is not None}
        if title is not None:
            w["title"] = title or None
            if not w["title"]:
                w.pop("title")
        if text is not None:
            raise OpError("only text and section widgets have text")
        if limit is not None:
            if limit:
                w["limit"] = True
            else:
                w.pop("limit", None)
        self._note("update_widget", args, f"updated {id}")
        note = self._scope_note(w)
        return {**self._brief(w), "note": note} if note else self._brief(w)

    def move_widget(self, id: str, x: int, y: int, page: int | str | None = None) -> dict:
        """Move a tile to x, y (cells), optionally to another page; tiles in the way move down (free / packed pages)."""
        pg, w = self._find(id)
        if page is not None:
            target = self._page(page)
            if target is not pg:
                pg["widgets"].remove(w)
                self._settle(pg)
                pg = target
        self._place(pg, w, x, y)
        self._note("move_widget", dict(id=id, x=x, y=y, page=page), f"moved {id} to x{w['x']} y{w['y']}")
        return self._brief(w)

    def resize_widget(self, id: str, w: int, h: int) -> dict:
        """Resize a tile to w x h cells (24 columns across; a row is 30 px)."""
        pg, wd = self._find(id)
        wd["w"] = max(2, min(COLS, int(w)))
        wd["h"] = max(2, min(MAX_H, int(h)))
        wd["x"] = min(wd["x"], COLS - wd["w"])
        self._settle(pg, id)
        self._note("resize_widget", dict(id=id, w=w, h=h), f"resized {id} to {wd['w']}x{wd['h']}")
        return self._brief(wd)

    def remove_widget(self, id: str) -> dict:
        """Remove a tile."""
        pg, w = self._find(id)
        pg["widgets"].remove(w)
        self._settle(pg)
        self._note("remove_widget", dict(id=id), f"removed {id}")
        return {"removed": id}

    def arrange(self, columns: int = 2, order: list[str] | None = None, page: int | str | None = None) -> dict:
        """Tidy a page: KPIs in a band on top, then the other tiles in rows of `columns` equal widths."""
        pg = self._page(page)
        ws = [w for w in pg["widgets"] if w["kind"] != "section" and not w.get("locked")]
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
        arrange_list(pg["widgets"], "packed")
        self._note("arrange", dict(columns=columns, page=page), f"arranged {len(ws)} tiles in {cols} columns")
        return {"widgets": [self._brief(w) for w in ws]}

    # ================================================================ layout
    def set_page_layout(self, layout: str | None = None, fit: bool | None = None, page: int | str | None = None) -> dict:
        """free (tiles stay where put; gaps kept), packed (tiles float up) or layered (overlap allowed, z order);
        fit: the page scales its rows to fill the window height (a one-screen dashboard)."""
        pg = self._page(page)
        if layout is not None:
            if layout not in LAYOUTS:
                raise OpError(f"layout must be one of {list(LAYOUTS)}")
            if layout == "free":
                pg.pop("layout", None)
            else:
                pg["layout"] = layout
            if layout != "layered":
                self._settle(pg)
        if fit is not None:
            if fit:
                pg["fit"] = True
            else:
                pg.pop("fit", None)
        self._note("set_page_layout", dict(layout=layout, fit=fit, page=page), f"page {pg['name']!r}: {pg.get('layout', 'free')}{', fit' if pg.get('fit') else ''}")
        return {"page": pg["name"], "layout": pg.get("layout", "free"), "fit": bool(pg.get("fit"))}

    def align_widgets(self, ids: list[str], how: str) -> dict:
        """left / right / top / bottom: to the outermost edge; width / height / size: match the LAST id;
        hspread: share the row's width equally, left to right."""
        if how not in ALIGNS:
            raise OpError(f"how must be one of {list(ALIGNS)}")
        found = [self._find(i) for i in ids]
        if len(found) < 2:
            raise OpError("give two or more widget ids")
        pg = found[0][0]
        if any(p is not pg for p, _ in found):
            raise OpError("the widgets must be on one page")
        ws = [w for _, w in found]
        ref = ws[-1]
        l, r = min(w["x"] for w in ws), max(w["x"] + w["w"] for w in ws)
        t, b = min(w["y"] for w in ws), max(w["y"] + w["h"] for w in ws)
        for w in ws:
            if how == "left":
                w["x"] = l
            elif how == "right":
                w["x"] = r - w["w"]
            elif how == "top":
                w["y"] = t
            elif how == "bottom":
                w["y"] = b - w["h"]
            if how in ("width", "size"):
                w["w"] = ref["w"]
            if how in ("height", "size"):
                w["h"] = ref["h"]
        if how == "hspread":
            row = sorted(ws, key=lambda w: w["x"])
            each = max(1, (r - l) // len(row))
            for i, w in enumerate(row):
                w["x"] = l + i * each
                w["w"] = each if i < len(row) - 1 else r - l - each * (len(row) - 1)
        self._settle(pg, *ids)
        self._note("align_widgets", dict(ids=ids, how=how), f"aligned {len(ws)} ({how})")
        return {"widgets": [self._brief(w) for w in ws]}

    def order_widget(self, id: str, where: str) -> dict:
        """front / back on a layered page"""
        if where not in ("front", "back"):
            raise OpError("where must be front or back")
        pg, w = self._find(id)
        zs = [o.get("z", 0) for o in pg["widgets"] if o is not w]
        w["z"] = (max([0, *zs]) + 1) if where == "front" else (min([0, *zs]) - 1)
        self._note("order_widget", dict(id=id, where=where), f"{id} to the {where}")
        return self._brief(w)

    def add_heading(self, text: str, subtitle: str | None = None, size: str = "l", x: int | None = None, y: int | None = None,
                    w: int | None = None, h: int | None = None, page: int | str | None = None) -> dict:
        """A page or section heading: large text, no card, no title bar."""
        body = f"# {text}" + (f"\n{subtitle}" if subtitle else "")
        return self.add_widget(kind="text", text=body, options={"size": size}, frame="none", hide_title=True,
                               x=x, y=y, w=w or 16, h=h or (3 if subtitle else 2), page=page)

    def add_section(self, title: str = "Section", note: str | None = None, x: int | None = None, y: int | None = None,
                    w: int | None = None, h: int | None = None, page: int | str | None = None, frame: str | None = None) -> dict:
        """A background panel; tiles placed fully on it move with it in the app. Place it first, then the tiles on it."""
        return self.add_widget(kind="section", title=title, text=note, x=x, y=y, w=w, h=h, page=page, frame=frame)

    # ================================================================ custom plots
    def check_spec(self, dataset: str, spec: Any) -> tuple[dict, list[str]]:
        """Validate a custom plot spec against a dataset; returns (spec, the fields it reads)."""
        cols = self.columns(dataset)
        if isinstance(spec, str):
            try:
                spec = json.loads(spec)
            except ValueError as exc:
                raise OpError(f"spec is not JSON: {exc}") from exc
        if not isinstance(spec, dict):
            raise OpError("spec must be an object: {mark, x, y, color, ...} or {layers: [...]}")
        bad = [k for k in spec if k not in SPEC_KEYS]
        if bad:
            raise OpError(f"unknown spec key(s) {bad}; keys: {sorted(SPEC_KEYS)}")
        layers = spec.get("layers")
        if layers is not None and (not isinstance(layers, list) or not layers or not all(isinstance(l, dict) for l in layers)):
            raise OpError("layers must be a non-empty list of objects")
        base = {k: spec[k] for k in CHANNELS + ("opacity", "stack") if k in spec}
        eff = [{**base, **l, "mark": l.get("mark") or spec.get("mark")} for l in (layers or [{}])]
        fields: list[str] = []

        def kind_of(e: dict) -> str:
            return cols[e["field"]].get("kind") if e.get("field") in cols else ""

        for i, l in enumerate(eff):
            where = f"layer {i}" if layers else "spec"
            badk = [k for k in l if k not in LAYER_KEYS]
            if badk:
                raise OpError(f"{where}: unknown key(s) {badk}; a layer has {sorted(LAYER_KEYS)}")
            m = l.get("mark")
            if m not in MARKS:
                raise OpError(f"{where}: mark must be one of {list(MARKS)}")
            for ch in CHANNELS:
                e = l.get(ch)
                if e is None:
                    continue
                if not isinstance(e, dict):
                    raise OpError(f"{where}.{ch} must be an object like {{\"field\": \"col\"}} or {{\"value\": ...}}")
                badk = [k for k in e if k not in ENC_KEYS]
                if badk:
                    raise OpError(f"{where}.{ch}: unknown key(s) {badk}; an encoding has {sorted(ENC_KEYS)}")
                f = e.get("field")
                if f is not None:
                    if f not in cols:
                        raise OpError(f"{where}.{ch}: dataset {dataset!r} has no column {f!r}; columns: {list(cols)[:60]}")
                    if f not in fields:
                        fields.append(f)
                agg = e.get("agg")
                if agg is not None:
                    if agg not in SPEC_AGGS:
                        raise OpError(f"{where}.{ch}.agg must be one of {list(SPEC_AGGS)}")
                    if agg != "count" and not f:
                        raise OpError(f"{where}.{ch}: agg {agg!r} needs a field")
                    if agg not in ("count", "first", "last") and f and kind_of(e) == "cat":
                        raise OpError(f"{where}.{ch}: {f!r} is a category; agg {agg!r} needs a number (use count)")
                if e.get("bin") not in (None, False):
                    b = e["bin"]
                    if ch not in ("x", "y"):
                        raise OpError(f"{where}.{ch}: only x and y can bin")
                    ok = b is True or (isinstance(b, int) and not isinstance(b, bool) and 2 <= b <= 200)
                    if isinstance(b, dict):
                        st, cn = b.get("step"), b.get("count")
                        an = b.get("anchor", 0)
                        ok = (set(b) in ({"step"}, {"step", "anchor"}, {"count"}) and isinstance(an, (int, float)) and not isinstance(an, bool) and (
                            (isinstance(st, (int, float)) and not isinstance(st, bool) and st > 0) or (isinstance(cn, int) and 2 <= cn <= 200)))
                        rng = (cols.get(f) or {}) if f else {}
                        if ok and st and rng.get("min") is not None and rng.get("max") is not None and (rng["max"] - rng["min"]) / st > 500:
                            raise OpError(f"{where}.{ch}.bin step {st} makes over 500 bins on {f!r} ({rng['min']}..{rng['max']})")
                    if not ok:
                        raise OpError(f'{where}.{ch}.bin must be true, a bin count 2..200, {{"count": n}} or {{"step": width}} (bins of that width, edges on its multiples; "anchor": 1 moves the edges to 1 + k * width)')
                    if not f or kind_of(e) == "cat":
                        raise OpError(f"{where}.{ch}: bin needs a numeric field")
                if e.get("scale") not in (None, "linear", "log"):
                    raise OpError(f"{where}.{ch}.scale must be linear or log")
                if e.get("sort") not in (None, "asc", "desc"):
                    raise OpError(f"{where}.{ch}.sort must be asc or desc")
                if "value" in e:
                    v = e["value"]
                    if ch == "color" and not (v in HUES or (isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v))):
                        raise OpError(f"{where}.color.value must be one of {list(HUES)} or a #rrggbb hex")
                    if ch == "size" and not isinstance(v, (int, float)):
                        raise OpError(f"{where}.size.value must be a number (marker radius)")
                    if ch in ("x", "y", "text", "series"):
                        raise OpError(f"{where}.{ch}: use a field, not a constant (rules draw constant lines)")
                elif f is None and agg != "count":
                    raise OpError(f"{where}.{ch} needs a field (or agg count, or a value for color / size)")

            def has(ch: str) -> bool:
                e = l.get(ch) or {}
                return bool(e.get("field") or e.get("agg"))

            def band(ch: str) -> bool:
                e = l.get(ch) or {}
                return (kind_of(e) == "cat" and not e.get("agg")) or e.get("bin") not in (None, False)

            if m in ("point", "line", "area", "text") and not (has("x") and has("y")):
                raise OpError(f"{where}: a {m} mark needs x and y")
            if m == "text" and not has("text"):
                raise OpError(f"{where}: a text mark needs a text encoding (a field)")
            if m == "bar":
                xb, yb = band("x"), band("y")
                if not (xb or yb):
                    raise OpError(f"{where}: a bar needs a category or binned axis (x or y), e.g. x: {{field: zone}} or x: {{field: PHIE, bin: 20}}")
                other = "y" if xb else "x"
                oe = l.get(other) or {}
                if (l.get("x") or {}).get("bin") is None and (l.get("y") or {}).get("bin") is None and not oe.get("agg"):
                    raise OpError(f"{where}: bars per category need an aggregate on {other} (agg sum / mean / count ...), else rows overdraw")
            if m == "rect":
                if not (band("x") and band("y")):
                    raise OpError(f"{where}: rect cells need x and y to be categories or binned")
                if not has("color"):
                    raise OpError(f"{where}: rect cells need a color encoding (e.g. {{\"agg\": \"count\"}} or {{\"field\": \"PHIE\", \"agg\": \"mean\"}})")
            if m == "rule" and not (has("x") or has("y")):
                raise OpError(f"{where}: a rule needs x or y")
            if m in ("line", "area") and band("y") and not band("x"):
                raise OpError(f"{where}: lines run along x; put the category or bins on x")
        # one kind of axis per channel across layers
        for ch in ("x", "y"):
            kinds = set()
            for l in eff:
                e = l.get(ch) or {}
                if e.get("field") and not e.get("agg") and e.get("bin") in (None, False):
                    kinds.add("cat" if kind_of(e) == "cat" else "num")
                elif e.get("agg") or e.get("bin") not in (None, False):
                    kinds.add("num" if e.get("agg") else "bin")
            if "cat" in kinds and len(kinds) > 1:
                raise OpError(f"layers mix a category {ch} axis with a numeric one")
        rules = spec.get("rules", [])
        if not isinstance(rules, list) or not all(isinstance(r, dict) and ("x" in r or "y" in r) for r in rules):
            raise OpError("rules: a list of {x: number, label?} or {y: number, label?}")
        for r in rules:
            for k in ("x", "y"):
                if k in r and not isinstance(r[k], (int, float)):
                    raise OpError("a rule's x / y is a number")
        if not fields:
            raise OpError("the spec reads no column: give x / y fields")
        return copy.deepcopy(spec), fields

    def add_custom_plot(self, dataset: str, spec: Any, title: str | None = None, x: int | None = None, y: int | None = None,
                        w: int | None = None, h: int | None = None, page: int | str | None = None, frame: str | None = None,
                        hide_title: bool | None = None, limit: bool | None = None, where: Any = None, options: dict | None = None,
                        subtitle: str | None = None) -> dict:
        """A new plot from a spec (step 3 of reuse -> template -> new). See spec_help. options: the common plot options (legend, xtitle, ytitle, colormap); where: the tile's own filters."""
        self._dataset(dataset)
        sp, fields = self.check_spec(dataset, spec)
        extra = {k: v for k, v in self._check_opts("plot", self.plots.get("custom"), {k: v for k, v in (options or {}).items() if k != "spec"}).items()
                 if v is not None}
        pg = self._page(page)
        dw, dh = SIZE["plot"]
        wd: dict[str, Any] = {"id": _uid(), "kind": "plot", "plot": "custom", "x": 0, "y": 0,
                              "w": max(2, min(COLS, int(w or dw))), "h": max(2, min(MAX_H, int(h or dh))),
                              "title": title or "Custom plot", "dataset": dataset, "bind": {"fields": fields}, "opts": {"spec": sp, **extra},
                              "origin": "custom"}
        if limit:
            wd["limit"] = True
        if where:
            wd["where"] = self._check_where(wd, where)
        self._looks(wd, frame, hide_title, None, subtitle)
        self._check_column_opts(wd)
        self._use_source(dataset)
        self._place(pg, wd, x, y)
        self._note("add_custom_plot", dict(dataset=dataset, title=title), f"added custom plot {wd['id']}")
        return self._brief(wd)

    def spec_help(self) -> dict:
        """The custom plot spec: marks, encodings, examples."""
        return SPEC_HELP

    # ================================================================ app sources (step 1: reuse)
    def _need_sources(self):
        if self.sources is None:
            raise OpError("no app sources in this session")
        return self.sources

    def list_app_sources(self) -> list[dict]:
        """Apps (LogAtlas, SimAtlas ...) whose projects / samples can supply data and ready-made visuals."""
        used = {(s.get("app"), s.get("sample"), s.get("path")) for s in self.doc.get("sources", [])}
        out = []
        for a in self._need_sources().apps():
            out.append({"app": a["id"], "name": a["name"], "description": a.get("description", ""), "available": a.get("available", True),
                        "samples": [{"sample": s["id"], "name": s.get("name", s["id"]), "in_dashboard": (a["id"], s["id"], None) in used}
                                    for s in a.get("samples", [])]})
        return out

    def _open_source(self, app: str, sample: str | None, path: str | None) -> dict:
        try:
            r = self._need_sources().visuals(app, sample, path)
        except OpError:
            raise
        except Exception as exc:  # noqa: BLE001 - an unknown app or a project that does not open is an answer, not a crash
            raise OpError(str(exc)) from exc
        self.know_source(r["source"], r.get("metas", []))
        return r

    def know_source(self, source: dict, metas: list[dict]) -> None:
        """make a source's datasets bindable (a tile on one adds the source to the dashboard)"""
        for m in metas:
            self.datasets[m["id"]] = m
            self.ds_source[m["id"]] = source

    def _field(self, ds: str | None) -> str:
        """where a dataset comes from: an app source (app / sample or path), else the engine's own data"""
        src = self.ds_source.get(ds or "")
        return f"{src.get('app')}/{src.get('sample') or src.get('path')}" if src else "engine"

    def _used_datasets(self) -> set[str]:
        return {d for pg in self.doc["pages"] for w in pg["widgets"] for d in (w.get("dataset"), w.get("dataset2")) if d}

    def _use_source(self, ds: str | None) -> None:
        src = self.ds_source.get(ds or "")
        if not src:
            return
        key = (src.get("app"), src.get("sample"), src.get("path"))
        srcs = self.doc.setdefault("sources", [])
        if not any((s.get("app"), s.get("sample"), s.get("path")) == key for s in srcs):
            srcs.append(copy.deepcopy(src))

    def list_app_visuals(self, app: str, sample: str | None = None, path: str | None = None) -> dict:
        """Open an app source and list its ready-made visuals (plot + binding on its datasets)."""
        r = self._open_source(app, sample, path)
        vis = []
        for v in r["visuals"]:
            p = self.plots.get(v["plot"], {})
            vis.append({"visual": v["id"], "name": v["name"], "plot": v["plot"], "plot_name": p.get("name"), "dataset": v["dataset"],
                        "bind": v["bind"], **({"opts": v["opts"]} if v.get("opts") else {}), "size": [v.get("w"), v.get("h")]})
        return {"source": r["source"], "datasets": [m["id"] for m in r.get("metas", [])], "visuals": vis}

    def add_app_visual(self, app: str, visual: str, sample: str | None = None, path: str | None = None, title: str | None = None,
                       x: int | None = None, y: int | None = None, w: int | None = None, h: int | None = None, page: int | str | None = None,
                       options: dict | None = None, frame: str | None = None, hide_title: bool | None = None, where: Any = None,
                       subtitle: str | None = None) -> dict:
        """Add an app's ready-made visual as a tile (step 1 of reuse -> template -> new). The dashboard records the source. where: the tile's own filters (a visual may bring one, e.g. the first run of a multi-run source; {} drops it)."""
        r = self._open_source(app, sample, path)
        v = next((v for v in r["visuals"] if v["id"] == visual), None)
        if v is None:
            raise OpError(f"{app} {sample or path} has no visual {visual!r}; visuals: {[x['id'] for x in r['visuals']]}")
        out = self.add_widget(kind="plot", plot=v["plot"], dataset=v["dataset"], bind=v["bind"],
                              options={**(v.get("opts") or {}), **(options or {})}, title=title or v["name"],
                              dataset2=v.get("dataset2"), bind2=v.get("bind2"), x=x, y=y, w=w or v.get("w"), h=h or v.get("h"), page=page,
                              frame=frame, hide_title=hide_title, subtitle=subtitle, origin=f"app:{app}/{sample or path}/{visual}",
                              where=v.get("where") if where is None else (where or None))
        self._use_source(v["dataset"])
        return out

    # ================================================================ find: reuse -> template -> new
    def find(self, need: str, dataset: str | None = None, app: str | None = None, sample: str | None = None, limit: int = 6) -> dict:
        """What to add for a need, in the order to use it: 1 reuse an app's visual, 2 a library plot as a
        template (with a proposed binding), 3 a new custom plot. Each candidate carries the call to make."""
        want = _terms(need)
        if not want:
            raise OpError("describe the need in a few words, e.g. 'oil rate per well over time'")
        # a ranking shows the first 15 unless the need names how many ("top 10 wells")
        m = re.search(r"\b(?:top|best|worst|largest|biggest|highest|lowest|first)\s+(\d{1,2})\b", need.lower())
        top_n = max(3, min(50, int(m.group(1)))) if m else 15
        limit = max(1, min(20, int(limit)))
        reuse, skipped = [], []
        if self.sources is not None:
            inuse = {(s.get("app"), s.get("sample")) for s in self.doc.get("sources", [])}
            for a in self.sources.apps():
                if app and a["id"] != app or not a.get("available", True):
                    continue
                samples = [s for s in a.get("samples", []) if not sample or s["id"] == sample]
                # opening a project takes time: the ones in use, then the first few
                samples.sort(key=lambda s: (a["id"], s["id"]) not in inuse)
                if len(samples) > FIND_SAMPLES:
                    skipped.append(f"{len(samples) - FIND_SAMPLES} more of {a['id']}")
                for smp in samples[:FIND_SAMPLES]:
                    try:
                        r = self._open_source(a["id"], smp["id"], None)
                    except Exception:  # noqa: BLE001 - one broken source does not hide the others
                        continue
                    ctx = f"{a['id']} {a['name']} {smp['id']} {smp.get('name', '')}"
                    for v in r["visuals"]:
                        p = self.plots.get(v["plot"], {})
                        cols = " ".join(x for val in v["bind"].values() for x in (val if isinstance(val, list) else [val]))
                        sc = _score(want, v["name"], f"{v['plot']} {p.get('name', '')} {p.get('blurb', '')} {cols} {v['dataset']} {ctx}")
                        if sc >= 1.5:
                            reuse.append({"step": 1, "use": "reuse", "score": round(sc, 2), "name": v["name"], "from": f"{a['name']} · {smp.get('name', smp['id'])}",
                                          "plot": v["plot"], "dataset": v["dataset"], "bind": v["bind"],
                                          "call": {"op": "add_app_visual", "args": {"app": a["id"], "sample": smp["id"], "visual": v["id"]}}})
        reuse.sort(key=lambda c: -c["score"])
        # the same visual of several samples of an app: one entry, the best-matching sample first
        grouped: dict[tuple, dict] = {}
        for c in reuse:
            k = (c["call"]["args"]["app"], c["call"]["args"]["visual"])
            if k in grouped:
                grouped[k].setdefault("also_in_samples", []).append(c["call"]["args"]["sample"])
            else:
                grouped[k] = c
        reuse = list(grouped.values())
        # the dashboard's data: reuse from the same source first, and say when a candidate is from another one
        used = self._used_datasets()
        fields = {self._field(d) for d in used}
        for c in reuse:
            del c["step"], c["use"]
            f = self._field(c["dataset"])
            if fields and f in fields:
                c["score"] = round(c["score"] + 0.8, 2)
            elif fields:
                c["score"] = round(c["score"] - 0.5, 2)
                c["note"] = f"from {f}, not the source of this dashboard's data ({', '.join(sorted(fields))}): another field?"
        reuse.sort(key=lambda c: -c["score"])
        # datasets worth binding a template to (those of the app / sample asked for, if any)
        if dataset:
            self._dataset(dataset)
            dss = every = [dataset]
        else:
            pool = [m for m in self.datasets.values()
                    if not (app or sample) or ((src := self.ds_source.get(m["id"])) and (not app or src.get("app") == app)
                                              and (not sample or src.get("sample") == sample))]
            # the datasets the dashboard already shows come first at equal fit (one field per dashboard)
            ranked = sorted(pool, key=lambda m: (-(_score(want, m.get("name", "") + " " + m["id"],
                                                          " ".join(c["name"] for c in m["columns"]) + " " + (m.get("description") or ""))
                                                   + (1.5 if m["id"] in used else 0)), m["id"]))
            dss = [m["id"] for m in ranked[:4]]
            every = [m["id"] for m in ranked]
        template = []
        for p in self.plots.values():
            if p["id"] == "custom":
                continue
            ps = _score(want, p["name"], f"{p['id']} {p['blurb']} {p['group']}")
            # the plot's own sample dataset, with its curated binding, is a known-good fit when it is here
            own = p["sample"]["dataset"]
            free = not dataset and not (app or sample) and own in self.datasets
            # a plot the need names (lorenz, hall, pareto) tries every dataset, not only those the need's words rank first
            tries = dss + ([d for d in every if d not in dss] if not dataset and ps >= 2 else [])
            for ds in tries + ([own] if free and own not in tries else []):
                if free and ds == own:
                    b, quality = copy.deepcopy(p["sample"]["bind"]), 1.0
                else:
                    ab = self._autobind(p, ds, want)
                    if ab is None:
                        continue
                    b, quality = ab
                cols = " ".join(x for val in b.values() for x in (val if isinstance(val, list) else [val]))
                sc = ((ps + 0.6 * _score(want, "", cols + " " + ds)) * (0.4 + 0.6 * quality) + (0.4 if free and ds == own else 0)
                      + (0.6 if ds in used else 0))
                if ps >= 1 and sc >= 1.5 and quality >= 0.5:
                    args = {"kind": "plot", "plot": p["id"], "dataset": ds, "bind": b}
                    if free and ds == own:
                        if p["sample"].get("opts"):
                            args["options"] = copy.deepcopy(p["sample"]["opts"])
                        if p["sample"].get("dataset2") and p["sample"]["dataset2"] in self.datasets:
                            args["dataset2"], args["bind2"] = p["sample"]["dataset2"], copy.deepcopy(p["sample"].get("bind2", {}))
                    agg = next((a for t, a in (("average", "mean"), ("mean", "mean"), ("total", "sum"), ("sum", "sum"), ("count", "count"),
                                                ("median", "median"), ("max", "max"), ("min", "min")) if t in want), None)
                    if agg and any(o["key"] == "agg" and agg in (o.get("choices") or []) for o in p.get("options", [])):
                        args["options"] = {**args.get("options", {}), "agg": agg}
                    if want & {"field", "total", "overall", "all"} and any(o["key"] == "scope" and "all" in (o.get("choices") or []) for o in p.get("options", [])):
                        args["options"] = {**{k: v for k, v in args.get("options", {}).items() if k != "well"}, "scope": "all"}
                    if want & _RANK and any(o["key"] == "sort" and "desc" in (o.get("choices") or []) for o in p.get("options", [])):
                        keys = {o["key"] for o in p.get("options", [])}
                        args["options"] = {**args.get("options", {}), "sort": "desc",
                                           **({"horizontal": True} if "horizontal" in keys else {}),
                                           **({"top": top_n} if "top" in keys else {})}
                        sc += 2.5  # a ranking need is a sorted bar first
                    template.append({"score": round(sc, 2), "plot": p["id"], "name": p["name"], "blurb": p["blurb"],
                                     "dataset": ds, "bind": b, "call": {"op": "add_widget", "args": args}})
        template.sort(key=lambda c: -c["score"])
        seen, tl = set(), []
        for c in template:  # best dataset per plot
            if c["plot"] not in seen:
                seen.add(c["plot"])
                tl.append(c)
        tl = self._kpi_candidates(want, dss) + tl if want & _HEADLINE else tl
        best = dss[0] if dss else None
        new = {"call": {"op": "add_custom_plot", "args": {"dataset": best, "spec": "<see spec_help>"}},
               "when": "only if no reuse or template candidate shows what is needed"}
        return {"need": need, "order": "Take the first that shows what is needed: 1 reuse (an app's visual), 2 template (a library plot), 3 new (custom spec).",
                "1_reuse": reuse[:limit], "2_template": tl[:limit], "3_new": new,
                **({"note": "no app sources in this session: reuse is empty"} if self.sources is None else
                   {"note": f"not every project was searched ({', '.join(skipped)}): give app and sample to search one (list_app_sources)"} if skipped else {})}

    def _kpi_candidates(self, want: set[str], dss: list[str]) -> list[dict]:
        """headline numbers for a need ('total oil produced', 'how many wells'): KPI tiles on the best-matching column"""
        out = []
        agg = next((a for t, a in (("average", "mean"), ("mean", "mean"), ("max", "max"), ("peak", "max"), ("min", "min"), ("median", "median"),
                                    ("latest", "last"), ("current", "last")) if t in want), None)
        for ds in dss[:2]:
            cols = self.columns(ds)
            scored = sorted(((_score(want, n, ""), n, c) for n, c in cols.items()), key=lambda t: -t[0])
            for sc, n, c in scored[:6]:
                if sc <= 0:
                    break
                if c.get("kind") == "cat":
                    if not want & {"many", "count", "number"}:
                        continue
                    args = {"kind": "kpi", "dataset": ds, "bind": {"value": n}, "options": {"agg": "distinct", "format": "int"},
                            "title": f"{n.replace('_', ' ').title()}s"}
                elif c.get("kind") == "num":
                    date = next((m for m, cc in cols.items() if cc.get("kind") == "date"), None)
                    a = agg or "sum"
                    args = {"kind": "kpi", "dataset": ds, "bind": {"value": n, **({"x": date} if date else {})},
                            "options": {"agg": a, **({"at": "all"} if date and want & {"total", "cumulative", "overall"} else {})},
                            "title": n.replace("_", " ")}
                else:
                    continue
                out.append({"score": round(1.5 + sc, 2), "plot": "kpi", "name": "KPI tile", "blurb": "a headline number (describe_plot kpi)",
                            "dataset": ds, "bind": args["bind"], "call": {"op": "add_widget", "args": args}})
                break
        return out

    def _autobind(self, p: dict, ds: str, want: set[str]) -> tuple[dict, float] | None:
        """A binding of plot p on dataset ds and how sensible it is (0..1): the sample's on the sample dataset;
        else for each role a column of the right kind that its meaning (key, label) or the need names.
        None when a required role cannot be filled."""
        if ds == p["sample"]["dataset"]:
            return copy.deepcopy(p["sample"]["bind"]), 1.0
        cols = self.columns(ds)
        used: set[str] = set()
        out: dict[str, Any] = {}
        good = total = 0
        for r in p["roles"]:
            cands = [n for n, c in cols.items() if fits(r["kind"], c.get("kind"))]
            if not cands:
                if r.get("required"):
                    return None
                continue
            meaning = _role_terms(r, p)

            def fit(n: str) -> float:
                return 2 * _score(meaning, n, "") + _score(want, n, "")

            scored = sorted(cands, key=lambda n: (-fit(n), n in used))
            hit = [n for n in scored if fit(n) > 0 and n not in used]
            if r.get("required") and meaning and not any(_score(meaning, n, "") > 0 for n in hit):
                return None  # the dataset has nothing this role means (a depth, a date ...)
            if r.get("multi"):
                top = fit(hit[0]) if hit else 0
                pick = [n for n in hit if fit(n) >= 0.75 * top][:4] or ([scored[0]] if r.get("required") else [])
                if pick:
                    out[r["key"]] = pick
                    used.update(pick)
            elif r.get("required") or hit:
                choice = (hit or [n for n in scored if n not in used] or scored)[0]
                out[r["key"]] = choice
                used.add(choice)
            if r.get("required"):
                total += 1
                good += 1 if hit else (0.5 if not meaning else 0)
        return out, (good / total if total else 1.0)

    # ================================================================ checks
    def peek(self, dataset: str, value: str | None = None, agg: str = "sum", x: str | None = None, at: str | None = None,
             where: Any = None, by: str | None = None) -> dict:
        """Compute a number the way a KPI or a live value would, to check it: agg (sum, mean, max, min, count, distinct, median, last) of
        value over the rows that pass the dashboard's filters and `where`; with x (a date) and at last, at the latest step of x only;
        by a category column: the number per label (largest first). Reads stored columns, not calculated ones."""
        import numpy as np

        self._dataset(dataset)
        if self.data is None:
            raise OpError("values are not reachable in this session")
        if agg not in AGGS:
            raise OpError(f"agg must be one of {list(AGGS)}")
        ds = self.data(dataset)
        cols = self.columns(dataset)
        for n in (value, x, by):
            if n and n not in cols:
                raise OpError(f"no column {n!r} in {dataset!r}; columns: {list(cols)[:40]}")
            if n and cols[n].get("calculated"):
                raise OpError(f"{n!r} is a calculated column: the app computes it; peek reads stored columns ({cols[n]['expr']})")
        n_rows = ds.rows
        keep = np.ones(n_rows, dtype=bool)
        own = self._check_where({"dataset": dataset}, where) if where else []
        shared = [f for f in self.doc.get("filters", []) if f["col"] in cols and not cols[f["col"]].get("calculated")]
        # a number that does not tell the cases (simulation runs) apart is that of the first one the filters leave, as in a tile
        case, shown = self._dataset(dataset).get("case"), None
        if case and case not in (value, x, by) and not any(f["col"] == case for f in own):
            labels = self._labels(dataset, case)
            left = [v for v in labels if all(v in f["values"] for f in shared if f["col"] == case)]
            if len(labels) > 1 and left:
                shown = left[0]
                own = [*own, {"col": case, "kind": "set", "values": [shown]}]
        for f in shared + own:
            c = ds.column(f["col"])
            if f["kind"] == "set":
                ok = np.zeros(len(c.labels or []) + 1, dtype=bool)
                for k, lab in enumerate(c.labels or []):
                    ok[k] = lab in f["values"]
                codes = np.asarray(c.data, dtype=np.int64)
                keep &= (codes >= 0) & (codes < len(c.labels or [])) & ok[np.clip(codes, 0, len(ok) - 1)]
            else:
                v = np.asarray(c.data, dtype=np.float64)
                keep &= (v >= f["min"]) & (v <= f["max"])
        rows = np.flatnonzero(keep)
        when = None
        if x and (at or "last") == "last":
            xv = np.asarray(ds.column(x).data, dtype=np.float64)[rows]
            if xv.size and np.isfinite(xv).any():
                last = np.nanmax(xv)
                rows = rows[xv == last]
                when = float(last)

        def one(rs) -> float | None:
            if agg == "count" or not value:
                return int(rs.size)
            c = ds.column(value)
            if c.kind == "cat":
                codes = np.asarray(c.data, dtype=np.int64)[rs]
                codes = codes[(codes >= 0) & (codes < len(c.labels or []))]
                if agg == "distinct":
                    return int(np.unique(codes).size)
                raise OpError(f"{value!r} is a category: agg count or distinct")
            v = np.asarray(c.data, dtype=np.float64)[rs]
            v = v[np.isfinite(v)]
            if agg == "distinct":
                return int(np.unique(v).size)
            if not v.size:
                return None
            return float({"sum": np.sum, "mean": np.mean, "max": np.max, "min": np.min, "median": np.median}.get(agg, lambda a: a[-1])(v))

        out: dict[str, Any] = {"value": one(rows), "rows": int(rows.size), "agg": agg, "column": value}
        if when is not None:
            import datetime as _dt

            out["at"] = _dt.datetime.fromtimestamp(when / 1000, _dt.timezone.utc).date().isoformat() if cols[x].get("kind") == "date" else when
        if shown is not None:
            out["case"] = {case: shown}
        if shared:
            out["shared_filters"] = [f["col"] for f in shared]
        if by:
            c = ds.column(by)
            if c.kind != "cat":
                raise OpError(f"by takes a category column; {by!r} is {c.kind}")
            codes = np.asarray(c.data, dtype=np.int64)[rows]
            per = {}
            for k, lab in enumerate(c.labels or []):
                rs = rows[codes == k]
                if rs.size:
                    per[lab] = one(rs)
            out["by"] = dict(sorted(per.items(), key=lambda kv: -(kv[1] if kv[1] is not None else -1e300))[:30])
        return out

    def validate(self) -> dict:
        """Problems the app would show: bad bindings, broken specs, live text on missing columns, overlapping tiles;
        notes: things that may be intended (a page mixing data sources)."""
        issues: list[str] = []
        notes: list[str] = []
        for i, pg in enumerate(self.doc["pages"]):
            lay = pg.get("layout", "free")
            ws = pg["widgets"]
            for w in ws:
                where = f"page {i} {w['id']} ({w.get('title') or w.get('plot') or w['kind']})"
                try:
                    if w["kind"] == "plot":
                        if w.get("plot") == "custom":
                            self.check_spec(w.get("dataset", ""), (w.get("opts") or {}).get("spec"))
                        else:
                            self._check_bind("plot", self._plot(w.get("plot", "")), w.get("dataset", ""), w.get("bind"))
                    elif w["kind"] in ("kpi", "table", "filter", "crosstab"):
                        self._check_bind(w["kind"], None, w.get("dataset", ""), w.get("bind"), partial=w["kind"] != "crosstab")
                    elif w["kind"] == "text":
                        self._check_live(w)
                    if w.get("where"):
                        self._check_where(w, w["where"])
                    if w["kind"] == "kpi":
                        self._check_kpi(w)
                    if w["kind"] == "table" and w.get("dataset"):
                        self._check_table(w)
                except OpError as exc:
                    issues.append(f"{where}: {exc}")
                if w["x"] < 0 or w["x"] + w["w"] > COLS:
                    issues.append(f"{where}: outside the 24 columns")
            mixed = sorted({self._field(d) for w in ws for d in (w.get("dataset"), w.get("dataset2")) if d})
            if len(mixed) > 1:
                notes.append(f"page {i} shows data from {len(mixed)} sources ({', '.join(mixed)}): one field per page, unless the comparison is the point")
            if lay != "layered":
                solid = [w for w in ws if w["kind"] != "section"]
                for a in range(len(solid)):
                    for b in range(a + 1, len(solid)):
                        if _overlap(solid[a], solid[b]):
                            issues.append(f"page {i}: {solid[a]['id']} and {solid[b]['id']} overlap")
        return {"ok": not issues, "issues": issues, **({"notes": notes} if notes else {})}

    # ================================================================ pages
    def add_page(self, name: str) -> dict:
        """A new page (it becomes the current page)."""
        self.doc["pages"].append({"id": _uid("p"), "name": name or f"Page {len(self.doc['pages']) + 1}", "widgets": []})
        self.page = len(self.doc["pages"]) - 1
        self._note("add_page", dict(name=name), f"added page {name!r}")
        return {"index": self.page, "name": self.doc["pages"][-1]["name"]}

    def rename_page(self, name: str, page: int | str | None = None) -> dict:
        """Rename a page (the current one when page is left out)."""
        p = self._page(page)
        p["name"] = name
        self._note("rename_page", dict(page=page, name=name), f"renamed page to {name!r}")
        return {"name": name}

    def remove_page(self, page: int | str) -> dict:
        """Remove a page and its tiles."""
        if len(self.doc["pages"]) < 2:
            raise OpError("a dashboard keeps at least one page")
        p = self._page(page)
        self.doc["pages"].remove(p)
        self.page = min(self.page, len(self.doc["pages"]) - 1)
        self._note("remove_page", dict(page=page), f"removed page {p['name']!r}")
        return {"removed": p["name"]}

    def show_page(self, page: int | str) -> dict:
        """Make a page the current one (ops without `page` act on it)."""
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
                raise OpError(f"{column!r} has no label(s) {bad}; labels: {sorted(labels, key=_natural)[:40]}")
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
        """Clear one column's filter, or every filter."""
        before = len(self.doc["filters"])
        self.doc["filters"] = [f for f in self.doc["filters"] if column and f["col"] != column]
        self._note("clear_filters", dict(column=column), f"cleared {before - len(self.doc['filters'])} filter(s)")
        return {"filters": self.doc["filters"]}

    def add_calculated_column(self, dataset: str, name: str, expression: str) -> dict:
        """A new column from an expression on other columns, e.g. [oil] / ([oil] + [water]) or if([PHIE] > 0.1, 'net', 'non-net')."""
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
        """Remove a calculated column."""
        before = len(self.doc["calc"])
        self.doc["calc"] = [c for c in self.doc["calc"] if not (c["dataset"] == dataset and c["name"] == name)]
        if len(self.doc["calc"]) == before:
            raise OpError(f"no calculated column {dataset}.{name}")
        self._note("remove_calculated_column", dict(dataset=dataset, name=name), f"removed {dataset}.{name}")
        return {"removed": f"{dataset}.{name}"}

    # ================================================================ looks
    def set_theme(self, palette: str | None = None, domain_colors: bool | None = None) -> dict:
        """The dashboard's colours: its palette theme (one per dashboard: basin, the default, warm;
        jewel, cool; atlas, the old neutral look; or a re-order of atlas), and whether domain colours
        apply (default on: gas red, oil green, water blue, producer / injector, lithology colours for
        facies / lithology / rock-type columns; off = the palette only). Fixed category colours win."""
        if palette is None and domain_colors is None:
            raise OpError("give palette and/or domain_colors")
        if palette is not None:
            if palette not in PALETTES:
                raise OpError(f"palette must be one of {list(PALETTES)}")
            if palette == "basin":
                self.doc.pop("palette", None)
            else:
                self.doc["palette"] = palette
        if domain_colors is not None:
            if domain_colors:
                self.doc.pop("semantic", None)
            else:
                self.doc["semantic"] = False
        cur = {"palette": self.doc.get("palette", "basin"), "domain_colors": self.doc.get("semantic", True) is not False}
        self._note("set_theme", dict(palette=palette, domain_colors=domain_colors), f"theme {cur['palette']}, domain colours {'on' if cur['domain_colors'] else 'off'}")
        return cur

    def set_category_color(self, column: str, label: str, color: str | None) -> dict:
        """Fix the colour of one category label everywhere (hue name or #hex; null: automatic)."""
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
        """The dashboard's name and description."""
        if name:
            self.doc["name"] = name
        if description is not None:
            self.doc["description"] = description
        self._note("set_dashboard_info", dict(name=name, description=description), "renamed" if name else "described")
        return {"name": self.doc["name"], "description": self.doc.get("description", "")}
