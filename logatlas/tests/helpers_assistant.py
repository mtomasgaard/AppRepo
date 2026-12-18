"""Shared helpers for the assistant tests: a private copy of a sample (so recipes and edits are
not written into data/), an Api with an assistant service on given settings, and a driver that
plays the user in the panel (polls, answers approvals and questions)."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest

from logatlas.api.core import Api
from logatlas.assistant import config as cfg
from logatlas.assistant.service import AssistantService
from logatlas.samples import get_sample

SIDECARS = ("logatlas.workflow.json", "logatlas.edits.json")


def sample_copy(tmp: Path, sample_id: str = "drogon", grid: bool = True) -> Path:
    s = get_sample(sample_id)
    if s is None or not s["available"] or (grid and not s["hasGrid"]):
        pytest.skip(f"sample {sample_id} {'with its grid ' if grid else ''}is not available")
    dst = tmp / sample_id
    if not dst.exists():
        shutil.copytree(s["path"], dst, ignore=shutil.ignore_patterns(*SIDECARS))
    return dst


def settings(tmp: Path, **over) -> cfg.Settings:
    s = cfg.load(environ={}, file=tmp / "no-such-assistant.json")
    s.reports_dir = str(tmp / "reports")
    for k, v in over.items():
        setattr(s, k, v)
    return s


def make_api(folder: Path | None, s: cfg.Settings) -> tuple[Api, AssistantService]:
    api = Api()
    if folder is not None:
        env = json.loads(api.call("open_project", json.dumps({"path": str(folder)})))
        assert env["ok"], env
    svc = AssistantService(api, s)
    setattr(api, "_assistant_service", svc)  # what logatlas.assistant.get_service uses
    return api, svc


def call(api: Api, method: str, **params):
    env = json.loads(api.call(method, json.dumps(params)))
    assert env["ok"], env.get("error")
    return env["result"]


CTX = {"view": "statistics", "filter": {"zones": ["Valysar", "Therys", "Volon"]}, "theme": "light"}


def run_turn(api: Api, text: str, context: dict | None = None, decision: str | None = "once", answer=None,
             timeout: float = 240.0, on_event=None) -> list[dict]:
    """Send ``text`` through the endpoints like the panel, poll until ``turn_end``; approvals get
    ``decision`` (None = leave them unanswered), questions get ``answer`` (default: the first
    choice). Returns the events of this turn."""
    seq = call(api, "assistant_poll", after=0)["seq"]
    call(api, "assistant_send", text=text, context=context if context is not None else CTX)
    events: list[dict] = []
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = call(api, "assistant_poll", after=seq, waitMs=300)
        for e in r["events"]:
            seq = e["seq"]
            events.append(e)
            if on_event:
                on_event(e)
            if e["type"] == "approval_request" and decision is not None:
                call(api, "assistant_respond", id=e["approvalId"], decision=decision)
            if e["type"] == "question":
                a = answer if answer is not None else (e["choices"][0] if e["choices"] else "yes")
                call(api, "assistant_respond", id=e["questionId"], answer=a)
            if e["type"] == "turn_end":
                return events
    raise AssertionError(f"no turn_end within {timeout} s; events: {[e['type'] for e in events]}")


def of(events: list[dict], type_: str) -> list[dict]:
    return [e for e in events if e["type"] == type_]


def tools_called(events: list[dict]) -> list[str]:
    return [e["tool"] for e in of(events, "tool_end")]


def final_text(events: list[dict]) -> str:
    m = of(events, "message")
    return m[-1]["text"] if m else ""
