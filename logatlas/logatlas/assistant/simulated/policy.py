"""The scripted stand-in for a language model. NOT a language model, and never presented as one.

Given an OpenAI-style conversation (system, user, assistant with tool calls, tool results) and
the names of the tools offered, :func:`next_step` returns the next step deterministically: tool
calls, or the answer text. It reads tool results (JSON) to choose arguments and to word the
answer, so its numbers come from the app like a real model's should.

Two parts:

* scenario scripts, one per capability (tests and the demo): ``#data``, ``#howto``, ``#view``,
  ``#chain``, ``#chart``, ``#report``, ``#qc``, ``#explain``, ``#ask``, ``#grid``, ``#error``, ``#unknown``
  - a message starting with the tag forces the scenario;
* a small keyword router for free-typed prompts that picks one of them.

One implementation, two hosts: the in-process ``simulated`` backend, and an OpenAI-compatible
endpoint (``python -m logatlas.assistant.simulated.server``, tests only, 127.0.0.1) that the REAL
Copilot runtime calls as its model - so the real SDK and runtime run our tools end to end.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

TAG = "(scripted)"
SCENARIOS = ("data", "howto", "view", "chain", "chart", "report", "qc", "explain", "ask", "grid", "error", "unknown")
VIEW_WORDS = [("simulation", "simready"), ("grid qc", "gridqc"), ("3d", "view3d"), ("log", "logs"), ("map", "map"),
              ("statistic", "statistics"), ("spatial", "spatial"), ("variogram", "spatial"), ("modelling", "modeling"),
              ("modeling", "modeling"), ("overview", "overview")]
SKILL_WORDS = [("report", "write-report"), ("variogram", "spatial-analysis"), ("spatial", "spatial-analysis"),
               ("contact", "saturation-contacts"), ("saturation", "saturation-contacts"), ("export", "simulation-ready"),
               ("simulat", "simulation-ready"), ("sensitiv", "parameter-sensitivity"), ("chart", "custom-chart"),
               ("plot", "custom-chart"), ("qc", "data-qc-sweep"), ("compare", "compare-wells-zones"),
               ("model", "property-model"), ("method", "method-research")]
DENIED = ("declined", "not approved", "nothing was changed", "denied", "rejected", "user did not approve")


@dataclass
class Step:
    name: str
    args: dict
    content: str = ""

    @property
    def data(self):
        try:
            return json.loads(self.content)
        except (TypeError, ValueError):
            return None

    @property
    def ok(self) -> bool:
        c = (self.content or "").strip()
        return not (c.startswith(("Error", "Internal error", "Unknown tool")) or self.denied)

    @property
    def denied(self) -> bool:
        c = (self.content or "").lower()
        return any(w in c[:200] for w in DENIED) and not c.startswith("{")


@dataclass
class History:
    text: str
    context: dict
    steps: list[Step] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)  # other texts after the user message (skill contexts ...)

    def last(self, name: str) -> Step | None:
        for s in reversed(self.steps):
            if s.name == name:
                return s
        return None

    def called(self, name: str) -> int:
        return sum(1 for s in self.steps if s.name == name)


def _content(m) -> str:
    c = m.get("content")
    if isinstance(c, list):
        return "".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""


def _is_injected(text: str) -> bool:
    t = text.lstrip()
    return t.startswith(("<skill-context", "<system", "<reminder", "<system-reminder")) or "<skill-context" in t[:200]


def parse(messages: list[dict], tools: list[str] | None = None) -> History:
    """The last real user message (without the datetime / app-context blocks) and the tool steps
    after it."""
    idx = None
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if m.get("role") == "user" and not _is_injected(_content(m)):
            idx = i
            break
    raw = _content(messages[idx]) if idx is not None else ""
    ctx = {}
    m = re.search(r"<app_context>(.*?)</app_context>", raw, re.S)
    if m:
        for line in m.group(1).strip().splitlines():
            k, _, v = line.partition(":")
            ctx[k.strip()] = v.strip()
    text = re.sub(r"<current_datetime>.*?</current_datetime>", "", raw, flags=re.S)
    text = re.sub(r"<app_context>.*?</app_context>", "", text, flags=re.S).strip()
    h = History(text=text, context=ctx, tools=list(tools or []))
    calls: dict[str, Step] = {}
    for mm in messages[(idx or 0) + 1:]:
        role = mm.get("role")
        if role == "assistant":
            for tc in mm.get("tool_calls") or []:
                fn = tc.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                st = Step(fn.get("name", ""), args)
                calls[tc.get("id")] = st
                h.steps.append(st)
        elif role == "tool":
            st = calls.get(mm.get("tool_call_id"))
            if st is not None:
                st.content = _content(mm)
        elif role == "user":
            h.extra.append(_content(mm))
    return h


# ===================================================================== helpers
def call(_tool: str, **args) -> dict:
    return {"tool_calls": [{"name": _tool, "arguments": args}]}


def say(text: str) -> dict:
    return {"content": f"{text} {TAG}"}


def _fmt(v, unit: str | None = None) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, (int,)) and not isinstance(v, bool):
        s = f"{v:,}"
    elif isinstance(v, float):
        s = f"{v:,.0f}" if abs(v) >= 1000 else f"{v:.3g}"
    else:
        s = str(v)
    return f"{s} {unit}" if unit and unit not in ("-", "") else s


def _state(h: History) -> dict | None:
    s = h.last("app_state")
    return s.data if s and s.ok else None


def _curves(st: dict | None) -> list[dict]:
    return (st or {}).get("curves") or []


def _porosity(st: dict | None) -> str | None:
    cs = _curves(st)
    for c in cs:
        if c.get("family") == "porosity":
            return c["name"]
    cont = [c["name"] for c in cs if c.get("kind") == "continuous"]
    return cont[0] if cont else None


def _mentioned(text: str, names: list[str]) -> list[str]:
    low = text.lower()
    return [n for n in names if n and re.search(r"(?<![A-Za-z0-9_])" + re.escape(n.lower()) + r"(?![A-Za-z0-9_])", low)]


def _zones(st: dict | None) -> list[str]:
    return [z["name"] for z in (st or {}).get("zones") or []]


def _curve_in_text(h: History, st: dict | None) -> str | None:
    names = [c["name"] for c in _curves(st)]
    hit = _mentioned(h.text, names)
    if hit:
        return hit[0]
    if re.search(r"poros", h.text, re.I):
        return _porosity(st)
    for word, fam in (("permeab", "permeability"), ("saturat", "saturation"), ("shale", "vsh"), ("gamma", "gr")):
        if word in h.text.lower():
            for c in _curves(st):
                if (c.get("family") or "").startswith(fam):
                    return c["name"]
    return None


def _unknown_curve(h: History, st: dict | None) -> str | None:
    names = {c["name"] for c in _curves(st)} | set(_zones(st)) | {w for w in ((st or {}).get("wells") or {}).get("names", [])}
    for tok in re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", h.text):
        if tok not in names and tok not in ("PHIT",):
            return tok
    return None


def _range_m(text: str) -> float | None:
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(?:m\b|metres|meters)", text)
    return float(m.group(1).replace(",", "")) if m else None


def _sentences(text: str, limit: int) -> str:
    """Whole sentences of ``text`` (lines joined) up to about ``limit`` characters."""
    flat = " ".join(ln.strip() for ln in text.splitlines() if ln.strip())
    out = ""
    for sent in re.split(r"(?<=[.!?])\s+", flat):
        if out and len(out) + len(sent) > limit:
            break
        out = f"{out} {sent}".strip()
    return out


def _err(step: Step) -> str:
    return (step.content or "").replace("Error: ", "", 1).strip()


# =================================================================== scenarios
def s_unknown(h: History) -> dict:
    m = re.search(r"reply with the word (\w+)", h.text, re.I)
    if m:
        return say(m.group(1))
    return say("I can help with this project's data and with the app: statistics, wells, zones, maps, the model "
               "chain, charts and reports. That question is outside what I can answer here.")


def s_data(h: History) -> dict:
    st = _state(h)
    if st is None:
        return call("app_state") if not h.called("app_state") else say("I could not read the project state.")
    if st.get("project") is None:
        return say("No project is open. Open a sample or a project folder first.")
    stats = h.last("curve_statistics")
    if stats is None:
        curve = _unknown_curve(h, st) if re.search(r"\b(curve|log)\b", h.text, re.I) else None
        curve = curve or _curve_in_text(h, st) or _porosity(st)
        zones = _mentioned(h.text, _zones(st))
        args = {"curves": [curve], "groupBy": "zone"}
        if zones:
            args["zones"] = zones
        return call("curve_statistics", **args)
    if not stats.ok:
        return say(f"The app could not compute that: {_err(stats)}")
    d = stats.data or {}
    curve = stats.args.get("curves", ["?"])[0]
    unit = (d.get("units") or {}).get(curve)
    rows = [r for r in d.get("rows", []) if r.get("curve") == curve]
    zones = stats.args.get("zones") or []
    pick = [r for r in rows if r.get("group") in zones] or rows
    lines = [f"{r['group']}: mean {_fmt(r.get('mean'), unit)}, p10-p90 {_fmt(r.get('p10'))}-{_fmt(r.get('p90'))} "
             f"(n = {_fmt(r.get('n'))})" for r in pick[:6]]
    return say(f"{curve} " + ("in " + ", ".join(zones) if zones else "by zone") + ":\n" + "\n".join(lines)
               + f"\nFilter: {d.get('filter')}.")


def _skill_text(h: History) -> str:
    s = h.last("skill")
    texts = ([s.content] if s and s.content else []) + h.extra
    return "\n".join(t for t in texts if t)


def _skill_for(text: str, default: str = "explain-view") -> str:
    low = text.lower()
    for word, name in SKILL_WORDS:
        if word in low:
            return name
    return default


def s_howto(h: History) -> dict:
    name = _skill_for(h.text, "property-model")
    if not h.called("skill"):
        return call("skill", skill=name)
    if not h.called("app_guide"):
        topic = {"property-model": "view:modeling", "spatial-analysis": "view:spatial", "data-qc-sweep": "workflow:qc",
                 "saturation-contacts": "view:simready", "simulation-ready": "view:simready",
                 "write-report": "assistant", "custom-chart": "view:statistics"}.get(name, "workflows")
        return call("app_guide", topic=topic)
    text = _skill_text(h)
    m = re.search(r"## Tools, in order\n(.*?)(\n## |\Z)", text, re.S)
    steps: list[str] = []
    for ln in (m.group(1) if m else "").splitlines():
        if re.match(r"\s*\d+\.", ln):
            steps.append(ln.strip())
        elif steps and ln.startswith("   ") and ln.strip():
            steps[-1] += " " + ln.strip()
    guide = (h.last("app_guide").data or {}) if h.last("app_guide") else {}
    purpose = _sentences(guide.get("text") or "", 200)
    if not steps:
        return say("I loaded the guidance but it lists no steps. " + purpose)
    return say(f"{guide.get('title', 'How to')}: {purpose}\nSteps:\n" + "\n".join(steps[:7]))


def s_explain(h: History) -> dict:
    view = h.context.get("view") or "overview"
    if not h.called("skill"):
        return call("skill", skill="explain-view")
    if not h.called("app_guide"):
        return call("app_guide", topic=f"view:{view}")
    g = h.last("app_guide").data or {}
    return say(f"{g.get('title', view)}: " + _sentences(g.get("text") or "", 420))


def s_view(h: History) -> dict:
    st = _state(h)
    if st is None and not h.called("app_state"):
        return call("app_state")
    low = h.text.lower()
    view = next((v for w, v in VIEW_WORDS if w in low), "map")
    nav = h.last("navigate")
    if nav is None:
        return call("navigate", view=view)
    zones = _mentioned(h.text, _zones(st))
    flt = h.last("set_filter")
    if zones and flt is None:
        return call("set_filter", zones=zones)
    if not nav.ok:
        return say(f"I could not open the view: {_err(nav)}")
    return say(f"Opened the {view} view" + (f" with the filter on {', '.join(zones)}" if zones else "")
               + ". You can undo it from the activity line.")


def _model_target(h: History, st: dict) -> tuple[str | None, str | None]:
    curve = _curve_in_text(h, st) or _porosity(st)
    zones = _mentioned(h.text, _zones(st))
    ans = h.last("ask_user")
    if not zones and ans is not None and ans.ok:
        zones = _mentioned(ans.content, _zones(st))
    return curve, (zones[0] if zones else None)


def s_chain(h: History, ask_if_missing: bool = False) -> dict:
    st = _state(h)
    if st is None:
        return call("app_state") if not h.called("app_state") else say("I could not read the project state.")
    if not st.get("grid"):
        gl = h.last("api_change")
        if gl is None:
            return call("api_change", method="grid_load", params={})
        if not gl.ok:
            return say(("Understood - the grid was not loaded, so nothing was modelled." if gl.denied else
                        f"The grid could not be loaded: {_err(gl)}"))
        if h.called("app_state") < 2:
            return call("app_state")
    curve, zone = _model_target(h, st)
    if zone is None:
        if (ask_if_missing or "ask_user" in h.tools) and not h.called("ask_user"):
            return call("ask_user", question=f"Which zone should I model {curve} in?", choices=_zones(st))
        return say("Which zone should I model? (I did not get an answer.)")
    name = f"{curve}_model"
    rng = _range_m(h.text)
    run = h.last("run_model")
    if run is None:
        args = {"curve": curve, "zone": zone, "name": name}
        if rng:
            args.update(majorRange=rng, minorRange=rng)
        return call("run_model", **args)
    if run.denied:
        return say("Understood - you declined, so nothing was changed.")
    if not run.ok:
        return say(f"The modelling run failed: {_err(run)}")
    vol = h.last("volumes_summary")
    if vol is None:
        return call("volumes_summary", porosity=name, groupBy=["zone"])
    if not vol.ok:
        return say(f"{name} was modelled in {zone}, but the volumes could not be read: {_err(vol)}")
    v = vol.data or {}
    units = v.get("units") or {}
    row = next((r for r in v.get("rows", []) if r.get("zone") == zone), {})
    used = ((run.data or {}).get("used") or {}).get("variogram") or {}
    chain = (run.data or {}).get("chain") or {}
    return say(f"Modelled {curve} in {zone} into {name} (major range {_fmt(used.get('majorRange'), 'm')}). "
               f"Pore volume in {zone} with {name}: {_fmt(row.get('pv'), units.get('pv'))} over "
               f"{_fmt(row.get('nCells'))} cells. Model chain step {chain.get('step', name)}: {chain.get('state', '?')}.")


def s_grid(h: History) -> dict:
    gl = h.last("api_change")
    if gl is None:
        return call("api_change", method="grid_load", params={})
    if gl.denied:
        return say("Understood - you declined, so the grid was not loaded and nothing changed.")
    if not gl.ok:
        return say(f"The grid could not be loaded: {_err(gl)}")
    d = gl.data or {}
    return say(f"Loaded grid {d.get('name')}: {d.get('dimensions')} cells, {_fmt(d.get('nActive'))} active.")


def s_ask(h: History) -> dict:
    return s_chain(h, ask_if_missing=True)


def _chart_spec(h: History, st: dict) -> dict:
    low = h.text.lower()
    curves = _mentioned(h.text, [c["name"] for c in _curves(st)])
    zones = _mentioned(h.text, _zones(st))
    if ("crossplot" in low or " against " in low or "scatter" in low) and len(curves) >= 2:
        spec = {"kind": "scatter", "x": curves[0], "y": curves[1]}
    else:
        curve = curves[0] if curves else _curve_in_text(h, st) or _porosity(st)
        kind = "box" if "box" in low else "map" if "map" in low else "depth" if "depth" in low else \
            "bar" if "bar" in low else "histogram"
        spec = {"kind": kind, "curve": curve}
        if kind == "histogram" and ("by zone" in low or "per zone" in low):
            spec["groupBy"] = "zone"
    if zones:
        spec["zones"] = zones
    return spec


def s_chart(h: History) -> dict:
    st = _state(h)
    if st is None:
        return call("app_state") if not h.called("app_state") else say("I could not read the project state.")
    c = h.last("show_chart")
    if c is None:
        return call("show_chart", spec=_chart_spec(h, st))
    if not c.ok:
        return say(f"I could not draw it: {_err(c)}")
    d = c.data or {}
    return say(f"Chart {d.get('chartId')}: {d.get('title')} - {d.get('subtitle')}.")


def s_report(h: History) -> dict:
    st = _state(h)
    if st is None:
        return call("app_state") if not h.called("app_state") else say("I could not read the project state.")
    curve = _curve_in_text(h, st) or _porosity(st)
    zones = _mentioned(h.text, _zones(st))
    stats = h.last("curve_statistics")
    if stats is None:
        return call("curve_statistics", curves=[curve], groupBy="zone", **({"zones": zones} if zones else {}))
    if not stats.ok:
        return say(f"I could not read the statistics for the report: {_err(stats)}")
    chart = h.last("show_chart")
    if chart is None:
        return call("show_chart", spec={"kind": "box", "curve": curve, "groupBy": "zone", **({"zones": zones} if zones else {})})
    rep = h.last("create_report")
    if rep is None:
        d = stats.data or {}
        rows = [r for r in d.get("rows", []) if r.get("group") != "All"]
        cols = ["group", "n", "mean", "p10", "p50", "p90"]
        cid = (chart.data or {}).get("chartId") if chart.ok else None
        text = "; ".join(f"{r['group']} mean {_fmt(r.get('mean'))} (n = {_fmt(r.get('n'))})" for r in rows[:6])
        sections = [{"heading": f"{curve} by zone", "text": f"{text}. Filter: {d.get('filter')}.",
                     "charts": [cid] if cid else [], "table": {"columns": cols, "rows": [[r.get(c) for c in cols] for r in rows]}},
                    {"heading": "Data", "text": f"{st['project']['name']}: {st['wells']['n']} wells, "
                     f"{st['dataUnderFilter'].get('nSamples')} samples under the filter."}]
        return call("create_report", title=f"{curve} summary - {st['project']['name']}", sections=sections)
    if not rep.ok:
        return say(f"The report could not be written: {_err(rep)}")
    r = rep.data or {}
    return say(f"Drafted report {r.get('reportId')} '{r.get('title')}' ({_fmt(r.get('bytes'))} bytes) with a "
               "table and a chart. Save it from the panel where you want it.")


def s_qc(h: History) -> dict:
    if not h.called("skill"):
        return call("skill", skill="data-qc-sweep")
    st = _state(h)
    if st is None:
        return call("app_state") if not h.called("app_state") else say("I could not read the project state.")
    ds = h.last("data_summary")
    if ds is None:
        return call("data_summary")
    d = ds.data or {}
    n_wells = (st.get("wells") or {}).get("n") or 0
    flags = []
    for c in _curves(st):
        if c.get("nWells") is not None and n_wells and c["nWells"] < n_wells and c.get("family") != "geometry":
            flags.append(f"{c['name']} is logged in {c['nWells']} of {n_wells} wells")
    has = d.get("highAngleShare")
    if isinstance(has, (int, float)) and has > 0.3:
        flags.append(f"{has:.0%} of the statistical weight comes from hole steeper than 60 degrees")
    hw = d.get("heaviestWell") or {}
    if isinstance(hw.get("share"), (int, float)) and hw["share"] > 0.3:
        flags.append(f"well {hw.get('well')} carries {hw['share']:.0%} of the weight")
    for r in d.get("curves", []):
        if (r.get("curve") or "").upper().startswith("PHI") and isinstance(r.get("max"), (int, float)) and r["max"] > 0.45:
            flags.append(f"{r['curve']} reaches {r['max']} (above 0.45)")
    head = f"QC of {st['project']['name']} ({d.get('samples')} samples, {d.get('wells')} wells, filter: {d.get('filter')})."
    return say(head + ("\n- " + "\n- ".join(flags) if flags else " Nothing stands out in the summary."))


def s_error(h: History) -> dict:
    st = _state(h)
    if st is None and not h.called("app_state"):
        return call("app_state")
    s = h.last("curve_statistics")
    if s is None:
        return call("curve_statistics", curves=[_unknown_curve(h, st) or "NO_SUCH_CURVE"], groupBy="zone")
    if s.ok:
        return say("That worked after all.")
    return say(f"The app could not do that: {_err(s)}")


SCRIPTS = {"data": s_data, "howto": s_howto, "view": s_view, "chain": s_chain, "chart": s_chart, "report": s_report,
           "qc": s_qc, "explain": s_explain, "ask": s_ask, "grid": s_grid, "error": s_error, "unknown": s_unknown}


def route(text: str) -> str:
    """Scenario for a free-typed prompt (or the #tag it starts with)."""
    m = re.match(r"\s*#(\w+)", text)
    if m and m.group(1) in SCRIPTS:
        return m.group(1)
    low = text.lower()
    if "report" in low:
        return "report"
    if re.search(r"\bload\b.*\bgrid\b", low):
        return "grid"
    if re.search(r"\b(plot|chart|histogram|crossplot|box ?plot|draw)\b", low):
        return "chart"
    if re.search(r"\b(how do i|how to|how can i|steps to)\b", low):
        return "howto"
    if re.search(r"\b(run|model|build|re-?run)\b", low) and re.search(r"\bmodel", low):
        return "chain"
    if re.search(r"(what am i looking at|explain this|this view|what does this view)", low):
        return "explain"
    if re.search(r"\b(qc|check (my|the) data|data quality|problems in)\b", low):
        return "qc"
    if re.search(r"\b(show|open|go to|navigate|take me)\b", low) and any(w in low for w, _ in VIEW_WORDS):
        return "view"
    if re.search(r"\b(average|mean|statistic\w*|porosity|permeab\w*|how many|p50|median|saturation)\b", low):
        return "data"
    return "unknown"


def next_step(messages: list[dict], tools: list[str] | None = None) -> dict:
    """``{"content": text}`` or ``{"tool_calls": [{"name", "arguments"}]}``."""
    h = parse(messages, tools)
    if not h.text:
        return say("Hello. Ask me about the project or the app.")
    if len(h.steps) >= 12:
        return say("I stop here: too many steps for one question.")
    scenario = route(h.text)
    step = SCRIPTS[scenario](h)
    if "tool_calls" in step and tools:
        missing = [c["name"] for c in step["tool_calls"] if c["name"] not in tools]
        if missing:
            return say(f"I would need the tool(s) {missing}, which are not offered here.")
    return step
