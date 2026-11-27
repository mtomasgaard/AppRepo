"""The normalised event log: what the panel polls, what the activity view shows.

Both backends (the Copilot SDK and the in-process simulation) produce exactly these events;
the wire types are in ``frontend/src/lib/api/types.assistant.ts`` and ``docs/assistant.md``.

Every event is a dict with ``seq`` (strictly increasing), ``t`` (unix seconds), ``type`` and the
type's fields. The panel polls ``assistant_poll(after=<last seq it has>)``.

==================  =================================================================
type                fields
==================  =================================================================
status              state, backend, label
turn_start          turnId, text, context (the block sent to the model)
message_delta       turnId, text (a piece of the answer, streamed)
message             turnId, text (a complete answer, or the text before tool calls)
tool_start          turnId, callId, tool, args, kind ('read' | 'view' | 'change')
tool_end            turnId, callId, tool, status ('ok' | 'error' | 'denied'), summary,
                    sent (exactly what went to the model), bytes, truncated, ms
approval_request    turnId, approvalId, callId, tool, args, sentence, grantKey, sessionAllowed
approval_result     approvalId, decision ('once' | 'session' | 'deny' | 'timeout' | 'cancelled')
question            turnId, questionId, question, choices, allowFreeform
question_answer     questionId, answer (null when not answered)
ui_action           turnId, callId, action {kind, ...}, undo {kind, ...} | null
refresh             turnId, scopes [...], generation, method
chart               turnId, chartId, title, svg, provenance
report              turnId, reportId, title, path, bytes
error               turnId | null, kind, message
usage               turnId, model, inputTokens, outputTokens, cacheReadTokens, reasoningTokens,
                    cost, requestBytes, ms - one per call to the model (Copilot backend only)
context             turnId, tokens, limit, messages, systemTokens, toolDefinitionsTokens,
                    conversationTokens - how full the context window is (Copilot backend only)
turn_end            turnId, status ('done' | 'cancelled' | 'error' | 'timeout')
==================  =================================================================
"""

from __future__ import annotations

import threading
import time

MAX_EVENTS = 4000  # older events are dropped from the log (a poll from before them is told so)


class EventLog:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._events: list[dict] = []
        self._seq = 0
        self._dropped = 0  # seq of the newest event dropped

    @property
    def seq(self) -> int:
        return self._seq

    def emit(self, type: str, **fields) -> dict:
        with self._cond:
            self._seq += 1
            ev = {"seq": self._seq, "t": round(time.time(), 3), "type": type, **fields}
            self._events.append(ev)
            if len(self._events) > MAX_EVENTS:
                cut = len(self._events) - MAX_EVENTS
                self._dropped = self._events[cut - 1]["seq"]
                del self._events[:cut]
            self._cond.notify_all()
            return ev

    def since(self, after: int = 0, wait: float = 0.0, limit: int = 500) -> tuple[list[dict], bool]:
        """Events with ``seq > after`` (at most ``limit``), waiting up to ``wait`` seconds for one.
        Also whether events after ``after`` were dropped from the log (the panel should reload
        the conversation)."""
        deadline = time.monotonic() + max(0.0, wait)
        with self._cond:
            while self._seq <= after:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(left)
            gap = after < self._dropped
            out = [e for e in self._events if e["seq"] > after][:limit]
            return out, gap

    def all(self) -> list[dict]:
        with self._cond:
            return list(self._events)

    def clear(self) -> None:
        with self._cond:
            self._events.clear()
            self._dropped = self._seq
            self._cond.notify_all()
