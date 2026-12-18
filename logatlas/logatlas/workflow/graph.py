"""The model chain as a graph of recipes, and how up to date each result is.

Pure logic: no API, grid or project imports. Everything that has to look at the
current state of the project (property values, contacts, the data filter) goes
through a :class:`Probe` supplied by the caller.

Vocabulary
----------
* A **node** is one result of the chain: a grid property (or a realisation set,
  or the Sw property with its companions) or the model's in-place volumes.
* A node is made by one or more **calls** of an existing endpoint. A modelling
  property is filled zone by zone, so a ``modeling_run`` node has one call per
  interval; everything else has one call. A call's ``params`` are the exact
  keyword arguments the endpoint was called with: the **recipe**.
* A call's **inputs** are what its result depends on: other grid properties
  (possibly made by other nodes - that is where the edges of the graph come
  from - or imported from files), the saved fluid contacts and
  saturation-height model, the data filter, the manual data-quality edits.
* When a call runs, the fingerprint of its recipe and of every input is
  recorded. Later, the node is **current** when every fingerprint still
  matches, every output is still in the grid unchanged, and everything
  upstream is current; **stale** otherwise (with the reasons); **failed** when
  its last re-run raised; **never** when it has a recipe but no run.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Protocol

# Stages in chain order (the order of the Petrel / RMS-style workflow). Within the
# dependency order, ties are broken by stage, so the chain reads facies -> volumes.
STAGES = ("facies", "porosity", "permeability", "ntg", "property", "sw", "derived", "volumes")
STAGE_LABELS = {
    "facies": "Facies", "porosity": "Porosity", "permeability": "Permeability", "ntg": "N/G",
    "property": "Property", "sw": "Water saturation", "derived": "Derived", "volumes": "Volumes",
}

STATES = ("current", "stale", "failed", "never")


def fingerprint(obj: Any) -> str:
    """Short stable hash of a JSON-able object."""
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.blake2b(text.encode("utf-8"), digest_size=10).hexdigest()


@dataclass(frozen=True)
class Input:
    """Something a call depends on.

    ``kind``: ``property`` (a grid property or realisation set by ``name``, optionally only
    layers ``scope = (k0, k1)`` 0-based half-open), ``contacts`` / ``satModel`` (the project's
    saved saturation set-up; ``name`` = 'sw' when only what changes Sw counts, 'all' for
    volumes), ``filter`` (the data filter of a modelling job) or ``dataEdits`` (manual
    exclusions and position-uncertainty settings).
    """

    kind: str
    name: str | None = None
    scope: tuple[int, int] | None = None

    @property
    def key(self) -> str:
        s = f"@{self.scope[0]}-{self.scope[1]}" if self.scope else ""
        return f"{self.kind}:{self.name or ''}{s}"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "name": self.name, "scope": list(self.scope) if self.scope else None}

    @classmethod
    def from_dict(cls, d: dict) -> "Input":
        sc = d.get("scope")
        return cls(str(d["kind"]), d.get("name"), (int(sc[0]), int(sc[1])) if sc else None)


@dataclass
class Call:
    """One endpoint call of a node: the recipe and what was recorded when it last ran."""

    key: str
    method: str
    params: dict
    inputs: list[Input]
    order: int = 0  # position among the node's calls (first layer of a modelling interval)
    ran: dict | None = None  # {"recipe": fp, "inputs": {key: fp}, "at": iso time, "ms": float}
    error: str | None = None  # message of the last failed re-run (cleared by a successful run)

    def to_dict(self) -> dict:
        return {"key": self.key, "method": self.method, "params": self.params, "order": self.order,
                "inputs": [i.to_dict() for i in self.inputs], "ran": self.ran, "error": self.error}

    @classmethod
    def from_dict(cls, d: dict) -> "Call":
        return cls(str(d["key"]), str(d["method"]), dict(d.get("params") or {}),
                   [Input.from_dict(i) for i in d.get("inputs") or []], int(d.get("order") or 0),
                   d.get("ran"), d.get("error"))


@dataclass
class Node:
    """One result of the chain (see the module docstring)."""

    id: str
    stage: str
    method: str
    outputs: list[str]
    calls: dict[str, Call] = field(default_factory=dict)
    set: str | None = None  # realisation set name (modeling_realizations)
    output_fp: dict[str, str] = field(default_factory=dict)  # outputs' fingerprints after the last run
    headline: dict | None = None  # headline numbers after the last run
    previous: dict | None = None  # headline numbers of the run before
    notes: list[str] = field(default_factory=list)  # engine notes / warnings of the last run, verbatim
    updated: str | None = None  # when the last run finished
    ms: float | None = None  # duration of the last run (all calls)

    def ordered_calls(self) -> list[Call]:
        return sorted(self.calls.values(), key=lambda c: (c.order, c.key))

    def names(self) -> set[str]:
        """Names other nodes can refer to this node by: its outputs and its set name."""
        return set(self.outputs) | ({self.set} if self.set else set())

    def to_dict(self) -> dict:
        return {"id": self.id, "stage": self.stage, "method": self.method, "outputs": self.outputs, "set": self.set,
                "calls": [c.to_dict() for c in self.ordered_calls()], "outputFp": self.output_fp,
                "headline": self.headline, "previous": self.previous, "notes": self.notes,
                "updated": self.updated, "ms": self.ms}

    @classmethod
    def from_dict(cls, d: dict) -> "Node":
        calls = [Call.from_dict(c) for c in d.get("calls") or []]
        return cls(str(d["id"]), str(d.get("stage") or "property"), str(d["method"]), list(d.get("outputs") or []),
                   {c.key: c for c in calls}, d.get("set"), dict(d.get("outputFp") or {}), d.get("headline"),
                   d.get("previous"), list(d.get("notes") or []), d.get("updated"), d.get("ms"))


class Probe(Protocol):
    """The current state of the project, as the graph needs to see it."""

    def input_fp(self, inp: Input, call: Call) -> str | None:
        """Current fingerprint of an input of ``call``; None when it does not exist (a missing property)."""

    def output_fp(self, name: str) -> str | None:
        """Current fingerprint of an output property; None when it is not in the grid."""

    def recipe_fp(self, call: Call) -> str:
        """Fingerprint of the call's recipe as it would run now."""

    def describe(self, inp: Input, call: Call, producer: "Node | None") -> str:
        """Why this input makes a call stale, in the user's words."""


@dataclass
class NodeState:
    state: str  # one of STATES
    reasons: list[str]
    upstream: list[str]  # ids of the nodes this one depends on
    downstream: list[str]  # ids of the nodes that depend on this one


def producers(nodes: Iterable[Node]) -> dict[str, Node]:
    """Property / set name -> the node that makes it."""
    out: dict[str, Node] = {}
    for n in nodes:
        for name in n.names():
            out[name] = n
    return out


def dependencies(nodes: list[Node]) -> dict[str, list[str]]:
    """Node id -> ids of the nodes it reads from (no self edges)."""
    by_name = producers(nodes)
    deps: dict[str, list[str]] = {}
    for n in nodes:
        ups: list[str] = []
        for c in n.calls.values():
            for i in c.inputs:
                if i.kind != "property" or i.name not in by_name:
                    continue
                u = by_name[i.name].id
                if u != n.id and u not in ups:
                    ups.append(u)
        deps[n.id] = ups
    return deps


def order(nodes: list[Node]) -> list[Node]:
    """Nodes in dependency order; ties (and any cycle) broken by stage, then id."""
    rank = {s: i for i, s in enumerate(STAGES)}
    key = {n.id: (rank.get(n.stage, len(STAGES)), n.id) for n in nodes}
    by_id = {n.id: n for n in nodes}
    deps = dependencies(nodes)
    done: list[Node] = []
    placed: set[str] = set()
    pending = sorted(by_id, key=key.__getitem__)
    while pending:
        ready = [i for i in pending if all(u in placed for u in deps[i])] or pending[:1]  # a cycle: take the first
        nxt = min(ready, key=key.__getitem__)
        done.append(by_id[nxt])
        placed.add(nxt)
        pending.remove(nxt)
    return done


def evaluate(nodes: list[Node], probe: Probe) -> dict[str, NodeState]:
    """The state of every node, with reasons, in one pass in dependency order."""
    ordered = order(nodes)
    by_name = producers(nodes)
    deps = dependencies(nodes)
    down: dict[str, list[str]] = {n.id: [] for n in nodes}
    for nid, ups in deps.items():
        for u in ups:
            down[u].append(nid)
    out: dict[str, NodeState] = {}
    for n in ordered:
        reasons: list[str] = []
        calls = n.ordered_calls()
        failed = [c for c in calls if c.error]
        never = [c for c in calls if c.ran is None]
        for c in calls:
            if c.ran is None:
                continue
            if c.ran.get("recipe") != probe.recipe_fp(c):
                reasons.append(f"its parameters were edited after it ran ({c.key})" if c.key else "its parameters were edited after it ran")
            recorded = c.ran.get("inputs") or {}
            for i in c.inputs:
                producer = by_name.get(i.name) if i.kind == "property" else None
                if producer is not None and producer.id == n.id:
                    continue
                if probe.input_fp(i, c) != recorded.get(i.key):
                    text = probe.describe(i, c, producer)
                    if text not in reasons:
                        reasons.append(text)
        if not never:
            for name in n.outputs:
                now = probe.output_fp(name)
                if now is None:
                    reasons.append(f"{name} is not in the grid: computed properties are not kept when the project is "
                                   "closed - rebuild it from its recipe")
                    break
                if n.output_fp.get(name) not in (None, now):
                    reasons.append(f"{name} was changed outside the model chain")
                    break
        for u in deps[n.id]:
            us = out.get(u)
            if us is not None and us.state != "current":
                reasons.append(f"waits for {u} ({'failed' if us.state == 'failed' else 'out of date'})")
        if failed:
            state = "failed"
            reasons = [f"the last re-run failed: {failed[0].error}"] + reasons
        elif len(never) == len(calls):
            state = "never"
        elif reasons or never:
            state = "stale"
            if never:
                reasons.append("part of its recipe has not run yet")
        else:
            state = "current"
        out[n.id] = NodeState(state, reasons, deps[n.id], down[n.id])
    return out


def descendants(nodes: list[Node], start: str) -> set[str]:
    """``start`` and every node downstream of it."""
    deps = dependencies(nodes)
    out = {start}
    changed = True
    while changed:
        changed = False
        for nid, ups in deps.items():
            if nid not in out and any(u in out for u in ups):
                out.add(nid)
                changed = True
    return out


def ancestors(nodes: list[Node], end: str) -> set[str]:
    """``end`` and every node upstream of it."""
    deps = dependencies(nodes)
    out, todo = {end}, [end]
    while todo:
        for u in deps.get(todo.pop(), []):
            if u not in out:
                out.add(u)
                todo.append(u)
    return out
