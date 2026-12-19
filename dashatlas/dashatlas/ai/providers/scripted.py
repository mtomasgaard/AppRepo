"""Offline stand-in for a model: reads a request as short commands and runs canvas ops.

    "heading Field review; oil rate per well; theme ember; arrange 2"

Each part is a command (heading / title, theme, arrange, layout, page) or else a NEED: it runs
``find`` and takes the first candidate in the order reuse -> template; a need neither covers is
reported (a scripted provider writes no custom specs). Used by tests and demos; the real
assistant is a model through a provider such as Copilot.
"""

from __future__ import annotations

import json
import re

from . import Execute, Provider
from ..tools import ToolSpec


class ScriptedProvider(Provider):
    name = "scripted"

    @property
    def label(self) -> str:
        return "Scripted (offline, no model)"

    def turn(self, prompt: str, system: str, tools: list[ToolSpec], execute: Execute) -> str:
        done: list[str] = []
        if "[Request]" in prompt:
            prompt = prompt.split("[Request]", 1)[1]
        for part in [p.strip() for p in re.split(r"[;\n]+", prompt) if p.strip()]:
            low = part.lower()
            m = re.match(r"(heading|title)\s+(.+)", part, re.I)
            if m:
                ok, out = execute("add_heading", {"text": m.group(2)})
                done.append(f"heading {m.group(2)!r}" if ok else json.loads(out)["error"])
                continue
            m = re.match(r"theme\s+(\w+)", low)
            if m:
                ok, out = execute("set_theme", {"palette": m.group(1)})
                done.append(f"theme {m.group(1)}" if ok else json.loads(out)["error"])
                continue
            m = re.match(r"arrange(?:\s+(\d))?", low)
            if m:
                ok, out = execute("arrange", {"columns": int(m.group(1) or 2)})
                done.append("arranged" if ok else json.loads(out)["error"])
                continue
            m = re.match(r"layout\s+(free|packed|layered)", low)
            if m:
                ok, out = execute("set_page_layout", {"layout": m.group(1)})
                done.append(f"{m.group(1)} layout" if ok else json.loads(out)["error"])
                continue
            m = re.match(r"(?:new )?page\s+(.+)", part, re.I)
            if m:
                ok, out = execute("add_page", {"name": m.group(1)})
                done.append(f"page {m.group(1)!r}" if ok else json.loads(out)["error"])
                continue
            ok, out = execute("find", {"need": part, "limit": 3})
            if not ok:
                done.append(json.loads(out)["error"])
                continue
            r = json.loads(out)
            reuse, tpl = next(iter(r.get("1_reuse") or []), None), next(iter(r.get("2_template") or []), None)
            # a model judges what fits; this stand-in takes the app's visual unless a template matches clearly better
            pick = reuse if reuse and (not tpl or reuse["score"] >= tpl["score"] - 0.5) else tpl
            if pick is None:
                done.append(f"{part!r}: no app visual or library plot fits; a custom plot would be needed")
                continue
            ok, out = execute(pick["call"]["op"], pick["call"]["args"])
            step = "reused" if pick["call"]["op"] == "add_app_visual" else "template"
            done.append(f"{step}: {pick['name']}" if ok else json.loads(out)["error"])
        return "Done: " + "; ".join(done) if done else "Nothing to do."
