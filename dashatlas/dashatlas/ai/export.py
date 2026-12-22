"""Write ``dashatlas/agent.json``: everything of the agent layer that is not code, for hosts in other languages.

The tools (one per canvas op, with description and parameters), the tables the checks use, the words `find` matches
with, the help texts and the assistant's instructions. The C# host reads it (``csharp/DashAtlas.Core/Agent``), so these
exist once. Run after a change in ``canvas.py``, ``tools.py`` or ``service.py``; a test says when it is out of date.

    python -m dashatlas.ai.export
"""

from __future__ import annotations

import json
from pathlib import Path

from . import canvas as c
from .service import SYSTEM
from .tools import WORDS, catalogue

FILE = Path(__file__).resolve().parent.parent / "agent.json"


def build() -> dict:
    return {
        "format": "dashatlas-agent/1",
        "system": SYSTEM,
        "tools": [{"name": t.name, "description": t.description, "parameters": t.parameters, "mutates": t.mutates} for t in catalogue().values()],
        "grid": {"cols": c.COLS, "max_h": c.MAX_H, "size": {k: list(v) for k, v in c.SIZE.items()}, "find_samples": c.FIND_SAMPLES},
        "lists": {"kinds": list(c.KINDS), "layouts": list(c.LAYOUTS), "frames": list(c.FRAMES), "aligns": list(c.ALIGNS), "live_funcs": list(c.LIVE_FUNCS),
                  "num_formats": list(c.NUM_FORMATS), "palettes": list(c.PALETTES), "hues": list(c.HUES), "aggs": list(c.AGGS),
                  "ref_stats": sorted(c.REF_STATS), "expr_words": sorted(c.EXPR_WORDS), "marks": list(c.MARKS), "channels": list(c.CHANNELS),
                  "spec_aggs": list(c.SPEC_AGGS), "enc_keys": sorted(c.ENC_KEYS), "layer_keys": sorted(c.LAYER_KEYS), "spec_keys": sorted(c.SPEC_KEYS)},
        "widget_roles": c.WIDGET_ROLES,
        "widget_options": c.WIDGET_OPTIONS,
        "help": {"table": c.TABLE_HELP, "look": c.LOOK_HELP, "kpi": c.KPI_HELP, "text": c.TEXT_HELP, "spec": c.SPEC_HELP},
        "find": {"stop": sorted(c._STOP), "synonyms": c._SYN, "rank": sorted(c._RANK), "headline": sorted(c._HEADLINE),
                 "roles": c._ROLE_SYN, "generic": sorted(c._GENERIC), "axis": c.AXIS_TERMS, "label_stop": sorted(c.LABEL_STOP)},
        "arg_words": WORDS,
    }


def text() -> str:
    return json.dumps(build(), indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    FILE.write_text(text(), encoding="utf-8")
    print(f"{FILE} ({FILE.stat().st_size // 1024} KB)")
