"""Custom charts as SVG, drawn in Python (no plotting library).

A chart is a small declarative spec the assistant fills in (``show_chart``)::

    {"kind": "histogram", "curve": "PHIT", "groupBy": "zone", "bins": 30, "zones": ["Valysar"]}

kinds: histogram, box, bar, depth (curve against TVDSS), scatter (x against y, coloured by
zone), map (one bubble per well: a curve's mean in the filter), line (explicit series).
Data come from the app's endpoints under the app's filter, like the views. ``bar`` and
``line`` may also carry explicit ``data`` (values the assistant read from tool results, e.g. a
sensitivity table); the chart then says so in its provenance.

Two themes: ``app`` uses the app's CSS variables (``--ink``, ``--grid``, ``--cat-1`` ...) with
the light values as fallbacks, so the chart follows light / dark in the panel; ``file`` uses
fixed light colours (reports). Every data mark has ``class="mark"`` (tests count them).
"""

from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass, field

import numpy as np

KINDS = ("histogram", "box", "bar", "depth", "scatter", "map", "line")
PANEL_SIZE = (440, 300)  # the drawing shown in the assistant panel (reports use 640 x 360)
LIGHT = {"ink": "#191919", "ink-2": "#666666", "grid": "#e7e7e7", "axis": "#c2c2c2", "surface": "#ffffff",
         "accent": "#257de0"}
CATS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SEQ = ["#1757ac", "#3f88c5", "#8cc0dd", "#f2e6a6", "#f4a259", "#d1495b", "#8f1d2c"]  # value colour ramp


class ChartError(ValueError):
    pass


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def nice_ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return []
    if hi == lo:
        hi = lo + (abs(lo) or 1.0)
    span = hi - lo
    raw = span / max(1, n)
    mag = 10 ** math.floor(math.log10(raw))
    step = min((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), default=10 * mag)
    start = math.ceil(lo / step - 1e-9) * step
    out, v = [], start
    while v <= hi + step * 1e-9:
        out.append(round(v, 12))
        v += step
    return out


def fmt(v: float) -> str:
    if v == 0:
        return "0"
    a = abs(v)
    if a >= 1e6:
        return f"{v / 1e6:g}M"
    if a >= 1e4:
        return f"{v / 1e3:g}k"
    if a >= 100:
        return f"{v:.0f}"
    if a >= 1:
        return f"{v:.3g}"
    return f"{v:.3g}"


@dataclass
class Frame:
    """A plot area with linear (or log) scales."""

    w: int = 640
    h: int = 360
    left: int = 64
    right: int = 16
    top: int = 34
    bottom: int = 44
    x0: float = 0.0
    x1: float = 1.0
    y0: float = 0.0
    y1: float = 1.0
    logx: bool = False
    flipy: bool = False  # depth axes: y grows downward

    def _t(self, v, lo, hi, log):
        if log:
            v, lo, hi = (math.log10(max(x, 1e-12)) for x in (v, lo, hi))
        return 0.0 if hi == lo else (v - lo) / (hi - lo)

    def sx(self, v):
        return self.left + self._t(v, self.x0, self.x1, self.logx) * (self.w - self.left - self.right)

    def sy(self, v):
        t = self._t(v, self.y0, self.y1, False)
        if self.flipy:
            return self.top + t * (self.h - self.top - self.bottom)
        return self.h - self.bottom - t * (self.h - self.top - self.bottom)


@dataclass
class Svg:
    theme: str = "app"
    w: int = 640
    h: int = 360
    parts: list = field(default_factory=list)
    marks: int = 0

    def c(self, name: str) -> str:
        if self.theme == "file":
            return LIGHT[name]
        return f"var(--{name}, {LIGHT[name]})"

    def cat(self, i: int) -> str:
        if self.theme == "file":
            return CATS[i % len(CATS)]
        return f"var(--cat-{i % 8 + 1}, {CATS[i % 8]})"

    def add(self, s: str):
        self.parts.append(s)

    def mark(self, s: str):
        self.marks += 1
        self.parts.append(s)

    def text(self, x, y, s, size=11, anchor="start", color="ink-2", weight=None, rotate=None):
        extra = f' font-weight="{weight}"' if weight else ""
        if rotate is not None:
            extra += f' transform="rotate({rotate} {x:.1f} {y:.1f})"'
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{self.c(color)}"{extra}>'
                 f"{esc(s)}</text>")

    def render(self, title: str, label: str) -> str:
        bg = "" if self.theme == "app" else f'<rect width="{self.w}" height="{self.h}" fill="{LIGHT["surface"]}"/>'
        font = "var(--font-sans, system-ui, sans-serif)" if self.theme == "app" else "system-ui, 'Segoe UI', sans-serif"
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" '
                f'height="{self.h}" role="img" aria-label="{esc(label)}" font-family="{font}" class="la-chart">'
                f"<title>{esc(title)}</title>{bg}" + "".join(self.parts) + "</svg>")


def axes(svg: Svg, f: Frame, xlabel: str, ylabel: str, xticks=None, yticks=None, xcats=None, slant: bool = False):
    svg.add(f'<g class="axes">')
    for t in (yticks if yticks is not None else nice_ticks(min(f.y0, f.y1), max(f.y0, f.y1))):
        y = f.sy(t)
        svg.add(f'<line x1="{f.left}" x2="{f.w - f.right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{svg.c("grid")}"/>')
        svg.text(f.left - 6, y + 4, fmt(t), 10, "end")
    if xcats is not None:
        for x, lab in xcats:
            lab = lab if len(lab) < 16 else lab[:15] + "…"
            if slant:
                svg.text(x + 3, f.h - f.bottom + 12, lab, 10, "end", rotate=-37)
            else:
                svg.text(x, f.h - f.bottom + 14, lab, 10, "middle")
    else:
        if xticks is None:
            if f.logx:
                xticks = [10.0 ** e for e in range(math.floor(math.log10(max(f.x0, 1e-12))),
                                                   math.ceil(math.log10(max(f.x1, 1e-12))) + 1)]
                xticks = [t for t in xticks if f.x0 <= t <= f.x1]
            else:
                xticks = nice_ticks(f.x0, f.x1)
        for t in xticks:
            x = f.sx(t)
            svg.add(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{f.h - f.bottom}" y2="{f.h - f.bottom + 4}" stroke="{svg.c("axis")}"/>')
            svg.text(x, f.h - f.bottom + 15, fmt(t), 10, "middle")
    svg.add(f'<line x1="{f.left}" x2="{f.w - f.right}" y1="{f.h - f.bottom}" y2="{f.h - f.bottom}" stroke="{svg.c("axis")}"/>')
    svg.add("</g>")
    svg.text((f.left + f.w - f.right) / 2, f.h - 8, xlabel, 11, "middle")
    svg.text(14, (f.top + f.h - f.bottom) / 2, ylabel, 11, "middle", rotate=-90)


def legend(svg: Svg, items: list[tuple[str, str]], x: float, y: float):
    cx = x
    for label, color in items[:10]:
        svg.add(f'<rect x="{cx:.1f}" y="{y - 8:.1f}" width="10" height="10" rx="2" fill="{color}"/>')
        svg.text(cx + 14, y + 1, label, 10)
        cx += 22 + 6.2 * len(label)


def text_width(s, size: float) -> float:
    """A rough width of a text in px (no font metrics here): enough to decide a layout."""
    return len(str(s)) * size * 0.56


def clip(s, width: float, size: float) -> str:
    """``s`` cut with an ellipsis to fit ``width`` px at ``size``."""
    s = str(s)
    n = max(1, int(width / (size * 0.56)))
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def heading(svg: Svg, title: str, sub: str = "") -> int:
    """Title (and subtitle). Returns the extra height it took: the subtitle goes on a line of its
    own when it does not fit beside the title (a chart at the width of the assistant panel)."""
    svg.text(12, 18, clip(title, svg.w - 24, 13 * 1.08), 13, color="ink", weight="600")
    if not sub:
        return 0
    if 12 + text_width(title, 13 * 1.08) + 16 + text_width(sub, 10) <= svg.w - 12:
        svg.text(svg.w - 12, 18, sub, 10, "end")
        return 0
    svg.text(12, 32, clip(sub, svg.w - 24, 10), 10)
    return 14


LEGEND_TOP = 48  # the plot starts here when a legend row stands above it (else Frame.top)


def category_axis(labels, plot_width: float) -> tuple[int, bool]:
    """(bottom margin, slanted?) for category labels under ``plot_width`` px: labels that would
    run into each other are slanted, and the margin grows to hold them."""
    labels = [str(lab) if len(str(lab)) < 16 else str(lab)[:15] + "…" for lab in labels]
    if not labels:
        return 44, False
    widest = max(text_width(lab, 10) for lab in labels)
    if widest <= plot_width / len(labels) - 6:
        return 44, False
    return int(46 + widest * 0.6), True


def _finite(a) -> np.ndarray:
    a = np.asarray(a, dtype=float)
    return a[np.isfinite(a)]


# =========================================================== drawing per kind
def draw_histogram(svg: Svg, d: dict):
    edges = np.asarray(d["edges"], dtype=float)
    series = d["series"]  # [(label, fractions)]
    ymax = max((float(np.nanmax(s)) for _, s in series if len(s)), default=1.0) or 1.0
    n = len(series)
    f = Frame(svg.w, svg.h, x0=float(edges[0]), x1=float(edges[-1]), y0=0, y1=ymax * 1.08, logx=d.get("log", False),
              top=LEGEND_TOP if n > 1 else 34)
    axes(svg, f, d["xlabel"], "fraction of weight" if d.get("weighted", True) else "fraction")
    for gi, (label, frac) in enumerate(series):
        color = d.get("colors", [None] * n)[gi] or svg.cat(gi)
        for i, v in enumerate(frac):
            if not np.isfinite(v):
                continue
            xa, xb = f.sx(edges[i]), f.sx(edges[i + 1])
            if n > 1:  # bars side by side within the bin
                wbin = (xb - xa) / n
                xa, xb = xa + gi * wbin, xa + (gi + 1) * wbin
            y = f.sy(v)
            svg.mark(f'<rect class="mark" x="{xa + 0.5:.1f}" y="{y:.1f}" width="{max(0.5, xb - xa - 1):.1f}" '
                     f'height="{max(0.0, f.sy(0) - y):.1f}" fill="{color}" fill-opacity="{0.85 if n == 1 else 0.8}">'
                     f"<title>{esc(label)}: {fmt(edges[i])}-{fmt(edges[i + 1])}: {v:.3f}</title></rect>")
    if n > 1:
        legend(svg, [(lab, d.get("colors", [None] * n)[i] or svg.cat(i)) for i, (lab, _) in enumerate(series)], f.left, 30)


def draw_box(svg: Svg, d: dict):
    groups = d["groups"]  # [{label, p10, p25, p50, p75, p90, mean, n}]
    vals = _finite([g.get(k) for g in groups for k in ("p10", "p90", "min", "max") if g.get(k) is not None])
    if not vals.size:
        raise ChartError("no statistics to draw")
    lo, hi = float(vals.min()), float(vals.max())
    pad = (hi - lo) * 0.06 or 0.1
    bottom, slant = category_axis([g["label"] for g in groups], svg.w - 80)
    f = Frame(svg.w, svg.h, x0=0, x1=len(groups), y0=lo - pad, y1=hi + pad, top=44, bottom=bottom)
    step = (f.w - f.left - f.right) / max(1, len(groups))
    cats = [(f.left + step * (i + 0.5), str(g["label"])) for i, g in enumerate(groups)]
    axes(svg, f, d["xlabel"], d["ylabel"], xcats=cats, slant=slant)
    for i, g in enumerate(groups):
        cx = f.left + step * (i + 0.5)
        bw = min(46, step * 0.5)
        color = g.get("color") or svg.cat(i)
        if None in (g.get("p25"), g.get("p75"), g.get("p50")):
            continue
        y25, y75, y50 = f.sy(g["p25"]), f.sy(g["p75"]), f.sy(g["p50"])
        y10, y90 = f.sy(g.get("p10", g["p25"])), f.sy(g.get("p90", g["p75"]))
        svg.add(f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{y90:.1f}" y2="{y10:.1f}" stroke="{svg.c("ink-2")}"/>')
        svg.mark(f'<rect class="mark" x="{cx - bw / 2:.1f}" y="{y75:.1f}" width="{bw:.1f}" height="{max(1, y25 - y75):.1f}" '
                 f'fill="{color}" fill-opacity="0.75" stroke="{color}"><title>{esc(g["label"])}: p10 {fmt(g.get("p10", 0))}, '
                 f'p50 {fmt(g["p50"])}, p90 {fmt(g.get("p90", 0))}, n {g.get("n")}</title></rect>')
        svg.add(f'<line x1="{cx - bw / 2:.1f}" x2="{cx + bw / 2:.1f}" y1="{y50:.1f}" y2="{y50:.1f}" stroke="{svg.c("ink")}" stroke-width="2"/>')
        if g.get("mean") is not None:
            svg.add(f'<circle cx="{cx:.1f}" cy="{f.sy(g["mean"]):.1f}" r="2.5" fill="{svg.c("surface")}" stroke="{svg.c("ink")}"/>')
        if g.get("n") is not None and step >= 44:
            svg.text(cx, f.top - 4, f"n {g['n']:,}", 9, "middle")


def draw_bar(svg: Svg, d: dict):
    labels, series = d["labels"], d["series"]  # series: [(name, values)]
    vals = _finite([v for _, vs in series for v in vs if v is not None])
    if not vals.size:
        raise ChartError("no values to draw")
    lo, hi = min(0.0, float(vals.min())), max(0.0, float(vals.max()))
    ns = len(series)
    bottom, slant = category_axis(labels, svg.w - 80)
    f = Frame(svg.w, svg.h, x0=0, x1=len(labels), y0=lo, y1=hi + (hi - lo) * 0.08 or 1, bottom=bottom,
              top=LEGEND_TOP if ns > 1 else 34)
    step = (f.w - f.left - f.right) / max(1, len(labels))
    axes(svg, f, d["xlabel"], d["ylabel"], xcats=[(f.left + step * (i + 0.5), str(lab)) for i, lab in enumerate(labels)],
         slant=slant)
    for si, (name, values) in enumerate(series):
        for i, v in enumerate(values):
            if v is None or not math.isfinite(v):
                continue
            bw = step * 0.7 / ns
            x = f.left + step * i + step * 0.15 + si * bw
            y, y0 = f.sy(max(v, 0)), f.sy(min(v, 0))
            color = (d.get("colors") or {}).get(str(labels[i])) if ns == 1 else None
            svg.mark(f'<rect class="mark" x="{x:.1f}" y="{y:.1f}" width="{max(1, bw - 2):.1f}" height="{max(0.5, y0 - y):.1f}" '
                     f'fill="{color or svg.cat(si)}"><title>{esc(labels[i])} {esc(name)}: {fmt(v)}</title></rect>')
    if ns > 1:
        legend(svg, [(n, svg.cat(i)) for i, (n, _) in enumerate(series)], f.left, 30)


def draw_lines(svg: Svg, d: dict, depth: bool = False):
    xs = np.asarray(d["x"], dtype=float)
    series = d["series"]  # [(name, values, band(lo, hi) | None)]
    allv = _finite(np.concatenate([np.asarray(v, dtype=float) for _, v, _ in series]
                                  + [np.asarray(b[0], dtype=float) for _, _, b in series if b]
                                  + [np.asarray(b[1], dtype=float) for _, _, b in series if b]))
    if not allv.size or not _finite(xs).size:
        raise ChartError("no values to draw")
    lo, hi = float(allv.min()), float(allv.max())
    pad = (hi - lo) * 0.06 or 0.1
    if depth:  # value on x, depth down on y
        f = Frame(svg.w, svg.h, x0=lo - pad, x1=hi + pad, y0=float(np.nanmin(xs)), y1=float(np.nanmax(xs)), flipy=True,
                  bottom=44, top=LEGEND_TOP if len(series) > 1 else 34)
        axes(svg, f, d["ylabel"], d["xlabel"])
        pt = lambda xv, v: (f.sx(v), f.sy(xv))  # noqa: E731
    else:
        f = Frame(svg.w, svg.h, x0=float(np.nanmin(xs)), x1=float(np.nanmax(xs)), y0=lo - pad, y1=hi + pad,
                  top=LEGEND_TOP if len(series) > 1 else 34)
        axes(svg, f, d["xlabel"], d["ylabel"])
        pt = lambda xv, v: (f.sx(xv), f.sy(v))  # noqa: E731
    for si, (name, values, band) in enumerate(series):
        color = svg.cat(si)
        if band:
            a = [pt(x, v) for x, v in zip(xs, band[0]) if np.isfinite(v) and np.isfinite(x)]
            b = [pt(x, v) for x, v in zip(xs, band[1]) if np.isfinite(v) and np.isfinite(x)]
            if a and b:
                poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in a + b[::-1])
                svg.add(f'<polygon points="{poly}" fill="{color}" fill-opacity="0.15" stroke="none"/>')
        pts = [pt(x, v) for x, v in zip(xs, values) if v is not None and np.isfinite(v) and np.isfinite(x)]
        if pts:
            path = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
            svg.mark(f'<path class="mark" d="{path}" fill="none" stroke="{color}" stroke-width="2"><title>{esc(name)}</title></path>')
            for x, y in pts if len(pts) <= 60 else []:
                svg.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2" fill="{color}"/>')
    if len(series) > 1:
        legend(svg, [(n, svg.cat(i)) for i, (n, _, _) in enumerate(series)], f.left, 30)


def draw_scatter(svg: Svg, d: dict):
    x, y, g = (np.asarray(d[k], dtype=float) for k in ("x", "y", "group"))
    ok = np.isfinite(x) & np.isfinite(y)
    if d.get("logx"):
        ok &= x > 0
    if d.get("logy"):
        ok &= y > 0
    x, y, g = x[ok], y[ok], g[ok]
    if not x.size:
        raise ChartError("no points to draw")
    ly = d.get("logy")
    yv = np.log10(y) if ly else y
    ypad = (float(yv.max()) - float(yv.min())) * 0.04
    xpad = 0.0 if d.get("logx") else (float(x.max()) - float(x.min())) * 0.03
    f = Frame(svg.w, svg.h, x0=float(x.min()) - xpad, x1=float(x.max()) + xpad, y0=float(yv.min()) - ypad,
              y1=float(yv.max()) + ypad, logx=bool(d.get("logx")), top=LEGEND_TOP)
    yt = [float(e) for e in range(math.ceil(f.y0), math.floor(f.y1) + 1)] if ly else None  # decades inside the frame
    axes(svg, f, d["xlabel"], d["ylabel"], yticks=yt)
    if ly:  # relabel log ticks as powers of ten
        pass
    names = d.get("groupNames") or {}
    colors = d.get("groupColors") or {}
    for xi, yi, gi in zip(x, yv, g):
        code = int(gi) if np.isfinite(gi) else -1
        color = colors.get(code) or (svg.cat(code) if code >= 0 else svg.c("ink-2"))
        svg.mark(f'<circle class="mark" cx="{f.sx(xi):.1f}" cy="{f.sy(yi):.1f}" r="2.2" fill="{color}" fill-opacity="0.7"/>')
    legend(svg, [(names[c], colors.get(c) or svg.cat(c)) for c in sorted(names)], f.left, 30)


def draw_map(svg: Svg, d: dict):
    xs, ys, vs, labels = (d[k] for k in ("x", "y", "value", "label"))
    xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
    if not xs.size:
        raise ChartError("no wells to draw")
    dx, dy = float(xs.max() - xs.min()) or 1.0, float(ys.max() - ys.min()) or 1.0
    pad = 0.08 * max(dx, dy)
    # equal scale in x and y
    aw, ah = svg.w - 80, svg.h - 86
    s = min(aw / (dx + 2 * pad), ah / (dy + 2 * pad))
    cx0 = 60 + (aw - s * (dx + 2 * pad)) / 2
    cy0 = 34 + (ah - s * (dy + 2 * pad)) / 2
    X = lambda v: cx0 + (v - xs.min() + pad) * s  # noqa: E731
    Y = lambda v: cy0 + (ys.max() + pad - v) * s  # noqa: E731
    svg.add(f'<rect x="{cx0:.1f}" y="{cy0:.1f}" width="{s * (dx + 2 * pad):.1f}" height="{s * (dy + 2 * pad):.1f}" '
            f'fill="none" stroke="{svg.c("grid")}"/>')
    v = np.asarray([np.nan if x is None else x for x in vs], dtype=float)
    fin = v[np.isfinite(v)]
    lo, hi = (float(fin.min()), float(fin.max())) if fin.size else (0.0, 1.0)
    for xi, yi, vi, lab in zip(xs, ys, v, labels):
        if np.isfinite(vi):
            t = 0.5 if hi == lo else (vi - lo) / (hi - lo)
            color = SEQ[min(len(SEQ) - 1, int(t * (len(SEQ) - 1) + 0.5))]
        else:
            color = svg.c("axis")
        svg.mark(f'<circle class="mark" cx="{X(xi):.1f}" cy="{Y(yi):.1f}" r="6" fill="{color}" stroke="{svg.c("ink")}" '
                 f'stroke-width="0.6"><title>{esc(lab)}: {fmt(vi) if np.isfinite(vi) else "no data"}</title></circle>')
        svg.text(X(xi) + 8, Y(yi) + 3, lab, 9)
    if fin.size:  # colour bar
        bx, by = svg.w - 150, svg.h - 26
        for i, c in enumerate(SEQ):
            svg.add(f'<rect x="{bx + i * 14:.1f}" y="{by - 8}" width="14" height="8" fill="{c}"/>')
        svg.text(bx - 4, by, fmt(lo), 9, "end")
        svg.text(bx + 14 * len(SEQ) + 4, by, fmt(hi), 9)
    svg.text(12, svg.h - 8, clip(d.get("xlabel", ""), svg.w - 24, 10), 10)


DRAW = {"histogram": draw_histogram, "box": draw_box, "bar": draw_bar, "scatter": draw_scatter, "map": draw_map,
        "depth": lambda s, d: draw_lines(s, d, depth=True), "line": draw_lines}


def render(kind: str, data: dict, title: str, sub: str = "", theme: str = "app", width: int = 640,
           height: int = 360) -> tuple[str, int]:
    """SVG text and the number of data marks."""
    if kind not in DRAW:
        raise ChartError(f"unknown chart kind {kind!r}; kinds: {', '.join(KINDS)}")
    svg = Svg(theme, width, height)
    dy = heading(svg, title, sub)
    body = Svg(theme, width, height - dy)
    DRAW[kind](body, data)
    inner = "".join(body.parts)
    svg.add(f'<g transform="translate(0 {dy})">{inner}</g>' if dy else inner)
    return svg.render(title, f"{title}. {sub}"), body.marks


# ================================================== data from the app (a spec)
_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}|[a-zA-Z]{3,20}|rgba?\([0-9., %]{5,40}\)")


def safe_color(value) -> str | None:
    """A zone colour from the project file as it may stand in an SVG attribute: a hex colour, a
    colour name or rgb(...) - anything else is dropped (the chart then uses its own palette)."""
    v = str(value).strip() if value else ""
    return v if _COLOR.fullmatch(v) else None


def _zone_colors(project) -> dict:
    out = {z.name: safe_color(getattr(z, "color", None)) for z in project.zones}
    return {k: v for k, v in out.items() if v}


def prepare(ctx, spec: dict) -> tuple[str, dict, str, str, dict]:
    """(kind, data, title, subtitle, provenance) for a spec, reading through the app's endpoints."""
    from .tools.base import ToolError, describe_filter

    kind = spec.get("kind")
    if kind not in KINDS:
        raise ToolError(f"Unknown chart kind {kind!r}; kinds: {', '.join(KINDS)}.")
    flt = ctx.filter(spec)
    prov = {"filter": describe_filter(flt), "source": "app endpoints"}
    title = spec.get("title")
    explicit = spec.get("data")
    if kind in ("bar", "line") and explicit:
        prov["source"] = "values given by the assistant from earlier tool results"
        if kind == "bar":
            labels = list(explicit.get("labels") or [])
            series = [(s.get("name", ""), list(s.get("values") or [])) for s in explicit.get("series") or []]
            if not series and explicit.get("values") is not None:
                series = [(spec.get("ylabel", "value"), list(explicit["values"]))]
            data = {"labels": labels, "series": series, "xlabel": spec.get("xlabel", ""), "ylabel": spec.get("ylabel", "")}
        else:
            data = {"x": list(explicit.get("x") or []),
                    "series": [(s.get("name", ""), list(s.get("values") or []), None) for s in explicit.get("series") or []],
                    "xlabel": spec.get("xlabel", ""), "ylabel": spec.get("ylabel", "")}
        return kind, data, title or "Chart", prov["source"], prov
    project = ctx.project()
    zcolors = _zone_colors(project)
    curve = spec.get("curve")
    unit = lambda c: (project.curves[c].unit if c in project.curves and project.curves[c].unit else "")  # noqa: E731
    lab = lambda c: f"{c} ({unit(c)})" if unit(c) else str(c)  # noqa: E731
    if kind in ("histogram", "box", "bar", "depth", "map") and curve not in project.curves:
        raise ToolError(f"Unknown curve {curve!r}; curves: {sorted(project.curves)}.")
    group = spec.get("groupBy") or ("zone" if kind in ("box", "bar") else "none")
    if kind == "histogram":
        p = {"curve": curve, "filter": flt, "bins": int(spec.get("bins") or 30)}
        if group != "none":
            p["groupBy"] = group
        h = ctx.call("histogram", p)
        groups = h.get("groups") or []
        series = [(g.get("label"), np.asarray(g.get("fraction") or [], dtype=float)) for g in groups] if group != "none" \
            else [("all", np.asarray(h["overall"].get("fraction") or [], dtype=float))]
        n = sum(int(np.sum(g.get("counts") or [])) for g in (groups if group != "none" else [h["overall"]]))
        colors = [zcolors.get(lb) if group == "zone" else None for lb, _ in series]
        data = {"edges": h["edges"], "series": series, "xlabel": lab(curve), "log": bool(h.get("log")),
                "weighted": h.get("weighted", True), "colors": colors}
        sub = f"{n:,} samples · {prov['filter']}"
        title = title or f"{curve} distribution" + (f" by {group}" if group != "none" else "")
        prov["n"] = n
    elif kind in ("box", "bar"):
        st = ctx.call("statistics", {"curves": [curve], "filter": flt, "groupBy": group})
        gs = []
        for g in st.get("groups") or []:
            x = (g.get("stats") or {}).get(curve)
            if x and x.get("n"):
                gs.append({"label": g["label"], **{k: x.get(k) for k in ("p10", "p25", "p50", "p75", "p90", "mean", "n", "min", "max")},
                           "color": zcolors.get(g["label"]) if group == "zone" else None})
        if not gs:
            raise ToolError(f"No {curve} data per {group} under the filter ({prov['filter']}).")
        n = sum(g["n"] for g in gs)
        prov["n"] = n
        sub = f"{n:,} samples · {prov['filter']}"
        if kind == "box":
            data = {"groups": gs, "xlabel": group, "ylabel": lab(curve)}
            title = title or f"{curve} by {group}"
        else:
            data = {"labels": [g["label"] for g in gs], "series": [("mean", [g["mean"] for g in gs])],
                    "xlabel": group, "ylabel": f"mean {lab(curve)}",
                    "colors": {g["label"]: g["color"] for g in gs if g.get("color")}}
            title = title or f"Mean {curve} by {group}"
    elif kind == "depth":
        t = ctx.call("depth_trend", {"curve": curve, "filter": flt, "binSize": spec.get("binSize") or 5, "maxPoints": 10})
        b = t["bins"]
        data = {"x": b["centre"], "series": [("mean", b["mean"], (b.get("p10"), b.get("p90")) if b.get("p10") else None)],
                "xlabel": "TVDSS (m)", "ylabel": lab(curve)}
        prov["n"] = t.get("nTotal")
        sub = f"{t.get('nTotal', 0):,} samples · mean and p10-p90 per {t.get('binSize')} m · {prov['filter']}"
        title = title or f"{curve} against depth"
    elif kind == "scatter":
        x, y = spec.get("x"), spec.get("y")
        for c in (x, y):
            if c not in project.curves:
                raise ToolError(f"Unknown curve {c!r}; curves: {sorted(project.curves)}.")
        cp = ctx.call("crossplot", {"x": x, "y": y, "filter": flt, "maxPoints": int(spec.get("maxPoints") or 1500)})
        pts = cp["points"]
        zone_by_code = {z.code: z.name for z in project.zones}
        codes = sorted({int(c) for c in np.unique(pts["zone"]) if int(c) in zone_by_code})
        data = {"x": pts["x"], "y": pts["y"], "group": pts["zone"], "xlabel": lab(x), "ylabel": lab(y) + (" (log10)" if cp["y"].get("log") else ""),
                "logx": bool(cp["x"].get("log")), "logy": bool(cp["y"].get("log")),
                "groupNames": {c: zone_by_code[c] for c in codes},
                "groupColors": {c: zcolors.get(zone_by_code[c]) for c in codes if zcolors.get(zone_by_code[c])}}
        prov["n"] = cp.get("nTotal")
        sub = f"{cp.get('nShown', 0):,} of {cp.get('nTotal', 0):,} samples shown · {prov['filter']}"
        title = title or f"{y} against {x}"
    elif kind == "map":
        zt = ctx.call("zone_table", {"curves": [curve], "filter": flt})
        acc: dict[str, list] = {}
        for r in zt.get("rows", []):
            c = (r.get("curves") or {}).get(curve) or {}
            if c.get("mean") is None:
                continue
            a = acc.setdefault(r["well"], [r.get("thicknessX") or r.get("x"), r.get("thicknessY") or r.get("y"), 0.0, 0.0])
            wgt = float(r.get("tvdThickness") or 0) or 1.0
            a[2] += c["mean"] * wgt
            a[3] += wgt
        wells = sorted(acc)
        data = {"x": [acc[w][0] for w in wells], "y": [acc[w][1] for w in wells],
                "value": [acc[w][2] / acc[w][3] for w in wells], "label": wells,
                "xlabel": f"well mean of {lab(curve)} (thickness-weighted over the filtered zones)"}
        prov["n"] = len(wells)
        sub = f"{len(wells)} wells · {prov['filter']}"
        title = title or f"{curve} per well"
    else:
        raise ToolError("A line chart needs explicit data {x: [...], series: [{name, values}]}.")
    return kind, data, title, sub, prov


def chart_summary(kind: str, data: dict) -> dict:
    """What the model is told about a chart it drew (it cannot see the picture)."""
    if kind == "histogram":
        return {"groups": [lb for lb, _ in data["series"]], "bins": len(data["edges"]) - 1,
                "range": [float(data["edges"][0]), float(data["edges"][-1])]}
    if kind == "box":
        return {"groups": [{k: g.get(k) for k in ("label", "n", "p10", "p50", "p90", "mean")} for g in data["groups"]]}
    if kind == "bar":
        return {"labels": data["labels"], "series": [{"name": n, "values": v} for n, v in data["series"]]}
    if kind == "scatter":
        return {"points": int(np.size(data["x"])), "groups": list((data.get("groupNames") or {}).values())}
    if kind == "map":
        return {"wells": len(data["label"])}
    return {"series": [n for n, *_ in data["series"]], "points": len(data["x"])}
