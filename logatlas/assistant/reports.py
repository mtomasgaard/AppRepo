"""Reports: one self-contained HTML file (text, tables, the conversation's SVG charts in the fixed
light theme, the filter and data provenance, and a line saying an AI assistant drafted it).

The assistant DRAFTS a report into the app's own folder (``<cache>/assistant/reports`` or the
``reportsDir`` setting) without asking; the user SAVES a copy where they choose with a click in
the panel (``assistant_report_save``) - the assistant has no tool for that.
"""

from __future__ import annotations

import html
import re
import time
from pathlib import Path

CSS = """
body{font-family:system-ui,'Segoe UI',sans-serif;color:#191919;background:#f9f9f9;margin:0}
main{max-width:860px;margin:0 auto;padding:32px 28px 48px;background:#fff}
h1{font-size:24px;margin:0 0 4px} h2{font-size:17px;margin:28px 0 8px;border-bottom:1px solid #e7e7e7;padding-bottom:4px}
p{line-height:1.5;margin:8px 0} .meta{color:#666;font-size:12px}
table{border-collapse:collapse;font-size:12px;margin:10px 0;font-variant-numeric:tabular-nums}
th,td{border-bottom:1px solid #e7e7e7;padding:4px 10px;text-align:right} th{background:#f3f3f3}
th:first-child,td:first-child{text-align:left}
figure{margin:14px 0} figcaption{color:#666;font-size:11px;margin-top:2px} svg{max-width:100%;height:auto}
.prov{margin-top:36px;padding-top:10px;border-top:1px solid #e7e7e7;color:#666;font-size:11px}
.ai{background:#fff7e0;border:1px solid #f2d28b;padding:6px 10px;font-size:12px;border-radius:4px}
"""


def _esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def _paragraphs(text: str) -> str:
    out = []
    for block in re.split(r"\n\s*\n", str(text or "").strip()):
        if not block.strip():
            continue
        if all(ln.strip().startswith(("- ", "* ")) for ln in block.splitlines() if ln.strip()):
            items = "".join(f"<li>{_esc(ln.strip()[2:])}</li>" for ln in block.splitlines() if ln.strip())
            out.append(f"<ul>{items}</ul>")
        else:
            out.append(f"<p>{_esc(block.strip())}</p>")
    return "".join(out)


def _num(v) -> str:
    if isinstance(v, bool) or v is None:
        return _esc(v if v is not None else "")
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        a = abs(v)
        return f"{v:,.0f}" if a >= 1000 else f"{v:.4g}"
    return _esc(v)


def table_html(table: dict) -> str:
    cols = list(table.get("columns") or [])
    rows = list(table.get("rows") or [])
    if rows and isinstance(rows[0], dict):
        cols = cols or list(rows[0])
        rows = [[r.get(c) for c in cols] for r in rows]
    head = "".join(f"<th>{_esc(c)}</th>" for c in cols)
    body = "".join("<tr>" + "".join(f"<td>{_num(v)}</td>" for v in r) + "</tr>" for r in rows[:500])
    cap = f"<caption>{_esc(table['caption'])}</caption>" if table.get("caption") else ""
    return f"<table>{cap}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def build_html(title: str, sections: list[dict], charts: dict, meta: dict) -> str:
    """``sections``: [{heading, text?, table?: {columns, rows, caption?}, charts?: [chartId]}];
    ``charts``: chartId -> {svgFile, title, provenance}."""
    parts = [f"<h1>{_esc(title)}</h1>",
             f'<p class="meta">{_esc(meta.get("project") or "")} · {_esc(meta.get("date"))}</p>',
             '<p class="ai">Drafted by an AI assistant in LogAtlas from the app\'s own data and tools during one '
             'conversation. Check the numbers and the wording before you rely on it or pass it on.</p>']
    used = []
    for s in sections:
        parts.append(f"<h2>{_esc(s.get('heading') or '')}</h2>")
        for cid in s.get("charts") or []:
            c = charts.get(cid)
            if c is None:
                parts.append(f'<p class="meta">(chart {_esc(cid)} not found)</p>')
                continue
            used.append(cid)
            parts.append(f"<figure>{c['svgFile']}<figcaption>{_esc(c['title'])} · "
                         f"{_esc((c.get('provenance') or {}).get('filter', ''))}</figcaption></figure>")
        if s.get("text"):
            parts.append(_paragraphs(s["text"]))
        if s.get("table"):
            parts.append(table_html(s["table"]))
    prov = ["<div class='prov'><b>Provenance</b><br>",
            f"Project: {_esc(meta.get('project'))} ({_esc(meta.get('path'))})<br>",
            f"Filter in force when drafted: {_esc(meta.get('filter'))}<br>"]
    for cid in used:
        c = charts[cid]
        p = c.get("provenance") or {}
        prov.append(f"Chart {cid} ({_esc(c['title'])}): {_esc(p.get('source'))}; filter {_esc(p.get('filter'))}"
                    + (f"; n = {p['n']:,}" if isinstance(p.get("n"), int) else "") + "<br>")
    prov.append(f"Assistant: {_esc(meta.get('backend'))}. LogAtlas {_esc(meta.get('version'))}.</div>")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{_esc(title)}</title>"
            f"<meta name='generator' content='LogAtlas assistant'><style>{CSS}</style></head>"
            f"<body><main>{''.join(parts)}{''.join(prov)}</main></body></html>")


def safe_filename(title: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._ -]+", "", title).strip().replace(" ", "_")[:60]
    return s or "report"


def write_draft(folder: Path, report_id: str, title: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{report_id}-{safe_filename(title)}.html"
    path.write_text(text, encoding="utf-8")
    return path
