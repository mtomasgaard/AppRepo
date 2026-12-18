"""The in-process simulated backend: the scripted stand-in for a language model
(``logatlas.assistant.simulated.policy``) drives the same tool / approval / question loop as the
Copilot backend, with no SDK and no runtime - so the panel can be demonstrated and tested
anywhere. Every status it reports says what it is."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from . import Backend
from ..prompt import system_message
from ..simulated import policy
from ..tools import catalogue

LABEL = "Simulated - no language model"


class SimulatedBackend(Backend):
    name = "simulated"
    label = LABEL

    def __init__(self, service):
        super().__init__(service)
        self.messages: list[dict] = [{"role": "system", "content": system_message()}]
        self._calls = 0

    async def run_turn(self, turn: dict) -> None:
        svc = self.service
        stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        # the same shape the Copilot runtime sends a model: datetime tag, then our context block and the text
        self.messages.append({"role": "user", "content": f"<current_datetime>{stamp}</current_datetime>\n\n"
                                                         f"{turn['block']}\n\n{turn['text']}"})
        names = list(catalogue())
        for _ in range(16):
            if turn.get("cancelled"):
                return
            step = policy.next_step(self.messages, names)
            await asyncio.sleep(0)
            if step.get("tool_calls"):
                calls = []
                for c in step["tool_calls"]:
                    self._calls += 1
                    calls.append({"id": f"sim_{self._calls}", "type": "function",
                                  "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}})
                self.messages.append({"role": "assistant", "content": None, "tool_calls": calls})
                for c in calls:
                    args = json.loads(c["function"]["arguments"])
                    status, text = await svc.execute_tool(turn, c["function"]["name"], args, c["id"])
                    self.messages.append({"role": "tool", "tool_call_id": c["id"], "content": text})
                    if c["function"]["name"] == "skill" and status == "ok":
                        from ..tools.knowledge import skill_context

                        self.messages.append({"role": "user", "content": skill_context(args.get("skill", ""))})
                    if turn.get("cancelled"):
                        return
                continue
            text = step.get("content") or ""
            for i, word in enumerate(text.split(" ")):
                if turn.get("cancelled"):
                    return
                svc.emit("message_delta", turnId=turn["id"], text=(" " if i else "") + word)
                if i % 8 == 7:
                    await asyncio.sleep(0.005)
            svc.emit("message", turnId=turn["id"], text=text)
            self.messages.append({"role": "assistant", "content": text})
            return
        svc.emit("message", turnId=turn["id"], text=f"I stop here: too many steps. {policy.TAG}")

    async def reset(self) -> None:
        self.messages = [{"role": "system", "content": system_message()}]

    async def list_models(self) -> list[dict]:
        return [{"id": "scripted", "name": "Scripted stand-in (not a language model)"}]

    def status(self) -> dict:
        return {"backend": self.name, "label": LABEL, "simulated": True}
