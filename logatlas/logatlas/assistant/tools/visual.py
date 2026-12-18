"""Charts and reports (no approval: a chart is shown in the chat; a report is a draft in the app's
own folder that the user saves elsewhere by a click)."""

from __future__ import annotations

import time

from .base import INT, READ, STR, Output, ToolContext, ToolError, ToolSpec, arr, d, describe_filter, obj
from .. import charts as ch
from .. import reports as rp


def show_chart(ctx: ToolContext, args: dict):
    spec = dict(args.get("spec") or args)
    spec.pop("spec", None)
    kind, data, title, sub, prov = ch.prepare(ctx, spec)
    try:
        # in the chat the chart is drawn at the panel's width, so its text stays readable there
        # (a 640 px drawing scaled down to the panel had 7 px text); the report gets the wide one
        svg_app, marks = ch.render(kind, data, title, sub, theme="app", width=ch.PANEL_SIZE[0], height=ch.PANEL_SIZE[1])
        svg_file, _ = ch.render(kind, data, title, sub, theme="file")
    except ch.ChartError as exc:
        raise ToolError(f"Could not draw the chart: {exc}") from exc
    chart_id = ctx.service.next_id("c") if ctx.service else "c1"
    rec = {"chartId": chart_id, "title": title, "kind": kind, "spec": spec, "svg": svg_app, "svgFile": svg_file,
           "provenance": prov, "marks": marks, "subtitle": sub}
    if ctx.service:
        ctx.service.charts[chart_id] = rec
    ctx.emit("chart", turnId=ctx.turn_id, callId=ctx.call_id, chartId=chart_id, title=title, svg=svg_app,
             provenance=prov, marks=marks)
    return Output({"chartId": chart_id, "shown": True, "title": title, "subtitle": sub, "provenance": prov,
                   "content": ch.chart_summary(kind, data),
                   "note": "The user sees the chart in the chat. Refer to it by chartId in create_report."},
                  f"chart {chart_id}: {title}")


def create_report(ctx: ToolContext, args: dict):
    title = (args.get("title") or "").strip() or "LogAtlas report"
    sections = args.get("sections") or []
    if not isinstance(sections, list) or not sections:
        raise ToolError("A report needs sections: [{heading, text?, charts?: [chartId], table?: {columns, rows}}].")
    charts = ctx.service.charts if ctx.service else {}
    missing = [c for s in sections for c in (s.get("charts") or []) if c not in charts]
    if missing:
        raise ToolError(f"Unknown chart id(s) {missing}: draw them with show_chart first (ids {sorted(charts)}).")
    p = ctx.api.project
    from ... import __version__

    meta = {"project": p.name if p else None, "path": p.path if p else None, "date": time.strftime("%Y-%m-%d %H:%M"),
            "filter": describe_filter(ctx.user_filter()), "version": __version__,
            "backend": ctx.service.status().get("label") if ctx.service else "assistant"}
    text = rp.build_html(title, sections, charts, meta)
    report_id = ctx.service.next_id("r") if ctx.service else "r1"
    path = rp.write_draft(ctx.settings.reports_path(), report_id, title, text)
    rec = {"reportId": report_id, "title": title, "path": str(path), "bytes": len(text.encode())}
    if ctx.service:
        ctx.service.reports[report_id] = rec
    ctx.emit("report", turnId=ctx.turn_id, callId=ctx.call_id, **rec)
    return Output({**rec, "note": "Drafted in the app's own folder. The user saves a copy where they want from the "
                   "panel; you cannot save it elsewhere."}, f"report {report_id}: {title}")


SPEC = obj({
    "kind": d(STR, "histogram | box | bar | depth | scatter | map | line"),
    "curve": d(STR, "The curve (histogram, box, bar, depth, map)."),
    "x": d(STR, "scatter: x curve"), "y": d(STR, "scatter: y curve"),
    "groupBy": d(STR, "histogram / box / bar: 'zone', 'well', 'none' or a discrete curve."),
    "bins": INT, "title": STR,
    "zones": arr(STR, "Restrict to these zones (else the user's filter)."), "wells": arr(STR),
    "filter": d({"type": "object"}, "A full filter object instead of the user's."),
    "data": d({"type": "object"}, "bar / line only: explicit values you read from tool results: bar {labels, series:"
              "[{name, values}]}, line {x, series:[{name, values}]}. The chart says the values came from you."),
    "xlabel": STR, "ylabel": STR,
}, ["kind"])

TOOLS = [
    ToolSpec("show_chart", "Draw a chart in the chat from the app's data (histogram, box per group, bar of means, a "
             "curve against depth, a crossplot coloured by zone, a map of per-well means) or from explicit values "
             "(bar / line). Prefer a chart to a long table. Returns what the chart shows (counts, groups) and its id.",
             obj({"spec": SPEC}, ["spec"]), show_chart, READ,
             ("histogram", "statistics", "depth_trend", "crossplot", "zone_table")),
    ToolSpec("create_report", "Draft a self-contained HTML report (title, sections with short text, tables and charts "
             "drawn earlier with show_chart, the filter and data provenance, and a note that an AI assistant drafted "
             "it) into the app's own folder. The user saves it where they want.",
             obj({"title": STR, "sections": arr(obj({"heading": STR, "text": STR, "charts": arr(STR),
                                                     "table": obj({"columns": arr(STR), "rows": {"type": "array"},
                                                                   "caption": STR})}, ["heading"]))},
                 ["title", "sections"]), create_report, READ),
]
