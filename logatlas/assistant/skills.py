"""Skills: ``skills/<name>/SKILL.md`` folders (YAML-like front matter ``name`` / ``description``,
then the instructions). The same folders serve the Copilot runtime (session option
``skills.directories`` + its built-in ``skill`` tool) and the simulated backend (our ``skill``
tool with the runtime's name and schema)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent / "skills"


def _front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    head, _, body = text[3:].partition("\n---")
    meta = {}
    for line in head.strip().splitlines():
        k, _, v = line.partition(":")
        if k.strip():
            meta[k.strip()] = v.strip()
    return meta, body.lstrip("\n")


@lru_cache(maxsize=1)
def load() -> dict[str, dict]:
    out = {}
    for f in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        text = f.read_text(encoding="utf-8")
        meta, body = _front_matter(text)
        name = meta.get("name") or f.parent.name
        out[name] = {"name": name, "description": meta.get("description", ""), "path": str(f), "text": text, "body": body}
    return out


def listing() -> list[dict]:
    return [{"name": s["name"], "description": s["description"]} for s in load().values()]


def read(name: str) -> str | None:
    s = load().get((name or "").strip().lstrip("/"))
    return s["text"] if s else None
