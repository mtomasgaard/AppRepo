"""The scripted stand-in for a language model (``policy.py``) and its OpenAI-compatible test
endpoint (``server.py``). See ``docs/assistant.md``, "What is real and what is simulated"."""

from .policy import SCENARIOS, next_step, route  # noqa: F401
