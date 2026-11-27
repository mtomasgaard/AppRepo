"""Knowledge tools: the app manual, skills, and a question to the user."""

from __future__ import annotations

from .base import READ, STR, Output, ToolContext, ToolError, ToolSpec, arr, d, obj
from .. import manual, skills


def app_guide(ctx: ToolContext, args: dict):
    r = manual.lookup(args.get("topic"))
    return Output(r, f"manual: {r.get('topic')}")


def skill(ctx: ToolContext, args: dict):
    """The simulated backend's stand-in for the Copilot runtime's built-in ``skill`` tool."""
    name = args.get("skill") or args.get("name")
    text = skills.read(name)
    if text is None:
        raise ToolError(f"No skill {name!r}. Skills: {', '.join(skills.load())}")
    # as the Copilot runtime does: the tool result says it is loaded, and the skill's text follows as a
    # skill-context user message (added by the simulated backend, see skill_context)
    return Output(f'Skill "{name}" loaded successfully. Follow the instructions in the skill context.', f"skill {name}")


def skill_context(name: str) -> str | None:
    """The message the runtime injects after a skill is loaded (same shape)."""
    s = skills.load().get(name)
    if s is None:
        return None
    from pathlib import Path

    return (f'<skill-context name="{name}">\nBase directory for this skill: {Path(s["path"]).parent}\n\n'
            f'{s["body"]}\n</skill-context>')


def ask_user(ctx: ToolContext, args: dict):
    """The simulated backend's stand-in for the runtime's built-in ``ask_user`` tool."""
    q = args.get("question")
    if not q:
        raise ToolError("ask_user needs a question.")
    answer = ctx.service.ask_blocking(ctx, q, list(args.get("choices") or []), True)
    if answer is None:
        return Output("The user did not answer.", "no answer")
    return Output(f"The user answered: {answer}", f"answer: {answer}")


def _skill_description() -> str:
    lines = ["Load a skill into the conversation: instructions for a task (which tools, in which order, what to "
             "check, how to present). If a skill matches the request, load it first.", "<available_skills>"]
    for s in skills.listing():
        lines.append(f"<skill><name>{s['name']}</name><description>{s['description']}</description></skill>")
    lines.append("</available_skills>")
    return "\n".join(lines)


TOOLS = [
    ToolSpec("app_guide", "The LogAtlas manual: what each view shows and its controls, the analysis workflow, the "
             "filter and marking concepts, the model chain, a glossary, settings, the methods notes (modelling, "
             "saturation, simulation-ready...) and the endpoint reference. No topic = the index; a section id "
             "(e.g. 'view:map', 'concept:filter', 'method:modeling') = that section; other words = a search.",
             obj({"topic": d(STR, "Section id or search words.")}), app_guide, READ),
    ToolSpec("skill", _skill_description(), obj({"skill": d(STR, "The skill name.")}, ["skill"]), skill, READ,
             sdk_builtin=True),
    ToolSpec("ask_user", "Ask the user a question and wait for the answer. Use it when the request is ambiguous (which "
             "zone, which curve, which value). One question at a time; prefer giving choices.",
             obj({"question": STR, "choices": arr(STR, "Optional choices.")}, ["question"]), ask_user, READ,
             sdk_builtin=True),
]
