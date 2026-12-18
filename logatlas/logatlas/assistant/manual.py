"""The app manual the assistant reads through ``app_guide``: assembled from the code and the docs
so it follows the app.

* hand-written pages (``manual/app.md``): the views (one per view id of
  ``frontend/src/views/index.ts``; a test checks all are there), the workflow, concepts, glossary;
* the methods notes from ``docs/`` (modelling, saturation, simulation-ready, model chain, linked
  views), split at their ``##`` headings - read from the source tree, so an installed wheel
  without ``docs/`` says so instead;
* the settings table (app and assistant environment variables);
* the endpoint reference from the API registry (``api:<method>``, generated, cannot rot).
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "docs"
METHOD_DOCS = {"modeling": "modeling.md", "saturation": "saturation.md", "simulation-ready": "simulation-ready.md",
               "model-chain": "model-chain.md", "linked-views": "linked-views.md"}
APP_SETTINGS = [
    ("LOGATLAS_DATA", "folder of the bundled samples"),
    ("LOGATLAS_CACHE_DIR", "the app's cache folder (off = no project cache)"),
    ("LOGATLAS_CACHE_MB", "response cache size in MB (default 512)"),
    ("LOGATLAS_NUMBA", "0 turns the compiled kernels off (results identical, slower)"),
    ("LOGATLAS_NO_GPU", "1 keeps the window off the GPU (also --no-gpu)"),
    ("LOGATLAS_LOAD_WORKERS", "processes that parse well files"),
    ("LOGATLAS_MMAP / LOGATLAS_STORE_MB / LOGATLAS_PRELOCATE / LOGATLAS_CACHE_KEEP / LOGATLAS_CACHE_MIN_MB",
     "performance settings, see docs/performance-handover.md"),
]
MAX_SECTION = 7000


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:50]


def _split(text: str, level: str = "## ") -> list[tuple[str, str]]:
    out, title, buf = [], None, []
    for line in text.splitlines():
        if line.startswith(level):
            if title is not None:
                out.append((title, "\n".join(buf).strip()))
            title, buf = line[len(level):].strip(), []
        elif title is not None:
            buf.append(line)
    if title is not None:
        out.append((title, "\n".join(buf).strip()))
    return out


@lru_cache(maxsize=1)
def hand_pages() -> dict[str, tuple[str, str]]:
    pages = {}
    for head, body in _split((HERE / "manual" / "app.md").read_text(encoding="utf-8")):
        sid, _, title = head.partition("|")
        pages[sid.strip()] = (title.strip() or sid.strip(), body)
    return pages


@lru_cache(maxsize=1)
def method_pages() -> dict[str, tuple[str, str]]:
    pages = {}
    for key, fname in METHOD_DOCS.items():
        p = DOCS / fname
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8")
        first = text.splitlines()[0].lstrip("# ").strip() if text else key
        parts = _split(text)
        intro = text.split("\n## ", 1)[0]
        listing = "\n".join(f"- method:{key}#{_slug(t)}  {t}" for t, _ in parts)
        pages[f"method:{key}"] = (first, intro.strip() + "\n\nSections:\n" + listing)
        for t, body in parts:
            pages[f"method:{key}#{_slug(t)}"] = (f"{first}: {t}", body)
    return pages


def settings_page() -> tuple[str, str]:
    from .config import _FIELDS

    lines = ["App (environment variables):"] + [f"- {k}: {v}" for k, v in APP_SETTINGS]
    lines += ["", "Assistant (environment variable / assistant.json key):"]
    lines += [f"- {var} / {key}" for var, key, _ in _FIELDS.values()]
    return "Settings", "\n".join(lines)


def api_pages() -> dict[str, tuple[str, str]]:
    from ..api.core import list_endpoints
    from .policy import endpoint_kind

    pages, lines = {}, []
    for name, e in list_endpoints().items():
        kind = endpoint_kind(name)
        if kind is None:
            continue
        pages[f"api:{name}"] = (name, f"kind: {kind} ({'api_change, user approves' if kind == 'change' else 'api_call'})\n"
                                      f"params: {', '.join(e['params']) or '-'}\n{e['doc']}")
        lines.append(f"- api:{name} [{kind}] {e['doc'][:90]}")
    pages["api"] = ("Endpoint reference", "Every endpoint the assistant can reach (generated from the registry):\n"
                    + "\n".join(lines))
    return pages


def sections() -> dict[str, tuple[str, str]]:
    out = dict(hand_pages())
    out["settings"] = settings_page()
    out.update(method_pages())
    out.update(api_pages())
    if not method_pages():
        out["methods"] = ("Methods notes", f"The methods notes (docs/*.md) are not installed here ({DOCS}); "
                                           "run the app from its source folder to have them.")
    else:
        out["methods"] = ("Methods notes", "\n".join(f"- method:{k}  {t}" for k, (t, _) in method_pages().items()
                                                    if "#" not in k))
    return out


def index() -> str:
    s = sections()
    groups: dict[str, list[str]] = {}
    for sid, (title, _) in s.items():
        if sid.startswith("api:") or "#" in sid:
            continue
        groups.setdefault(sid.split(":")[0] if ":" in sid else "app", []).append(f"{sid} - {title}")
    out = ["LogAtlas manual. Call app_guide(topic) with a section id, or with words to search.", ""]
    for g in ("app", "view", "workflow", "concept", "method"):
        if g in groups:
            out.append(f"[{g}] " + "; ".join(groups[g]))
    out.append("[api] api (the endpoint list), api:<method> for one endpoint")
    return "\n".join(out)


def short_map() -> str:
    """A few lines for the system message."""
    hp = hand_pages()
    views = [k for k in hp if k.startswith("view:")]
    return ("Manual sections (app_guide): about, views, " + ", ".join(views) + ", workflows, workflow:data-in, "
            "workflow:qc, concept:filter, concept:marking, concept:model-chain, concept:horizontal-wells, glossary, "
            "settings, assistant, methods (method:modeling, method:saturation, method:simulation-ready, "
            "method:model-chain, method:linked-views, each with #sections), api (endpoint reference).")


def lookup(topic: str | None) -> dict:
    s = sections()
    if not topic or topic.strip().lower() in ("index", "toc", "contents"):
        return {"topic": "index", "text": index()}
    t = topic.strip()
    if t in s:
        title, body = s[t]
        cut = len(body) > MAX_SECTION
        return {"topic": t, "title": title, "text": body[:MAX_SECTION] + (" ... [section cut]" if cut else "")}
    words = [w for w in re.split(r"\W+", t.lower()) if len(w) > 2]
    scored = []
    for sid, (title, body) in s.items():
        hay_t, hay_b = (sid + " " + title).lower(), body.lower()
        score = sum(5 * hay_t.count(w) + min(hay_b.count(w), 10) for w in words)
        if sid.startswith("api:"):
            score *= 0.5
        if score:
            scored.append((score, sid))
    scored.sort(key=lambda x: -x[0])
    if not scored:
        return {"topic": t, "text": "Nothing found. " + index()}
    best = scored[0][1]
    title, body = s[best]
    return {"topic": best, "title": title, "text": body[:MAX_SECTION], "alsoMatching": [sid for _, sid in scored[1:8]]}
