"""Assistant settings, from the environment only. Keys are never stored in files: a BYOK key is
named by the environment variable that holds it.

* ``DASHATLAS_AI``: ``off`` | ``auto`` (default: Copilot when its runtime is found, else off) |
  ``copilot`` | ``scripted`` (offline stand-in for tests and demos)
* ``DASHATLAS_AI_MODEL``: model id (provider default when empty)
* ``DASHATLAS_COPILOT_CLI`` or ``COPILOT_CLI_PATH``: the Copilot runtime binary
* BYOK (a company model endpoint instead of GitHub Copilot): ``DASHATLAS_AI_BYOK_URL``,
  ``DASHATLAS_AI_BYOK_TYPE`` (openai | azure | anthropic | ollama), ``DASHATLAS_AI_BYOK_KEY_ENV``
  (the NAME of the variable holding the key), ``DASHATLAS_AI_BYOK_AZURE_VERSION``
* ``DASHATLAS_AI_TIMEOUT``: seconds one request may take (default 300)
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AiSettings:
    mode: str = "auto"
    model: str | None = None
    runtime: str | None = None
    byok_url: str | None = None
    byok_type: str = "openai"
    byok_key_env: str | None = None
    azure_version: str | None = None
    timeout: float = 300.0
    looked_at: list[str] = field(default_factory=list)

    @property
    def provider(self) -> str:
        return "byok" if self.byok_url else "github"

    def byok_key(self) -> str | None:
        return os.environ.get(self.byok_key_env) if self.byok_key_env else None


def settings() -> AiSettings:
    env = os.environ.get
    looked = []
    rt = env("DASHATLAS_COPILOT_CLI") or env("COPILOT_CLI_PATH")
    if rt:
        looked.append(rt)
        if not Path(rt).exists():
            rt = None
    if not rt:
        found = shutil.which("copilot")
        looked.append("copilot on PATH")
        rt = found
    return AiSettings(mode=(env("DASHATLAS_AI") or "auto").lower(), model=env("DASHATLAS_AI_MODEL") or None, runtime=rt,
                      byok_url=env("DASHATLAS_AI_BYOK_URL") or None, byok_type=env("DASHATLAS_AI_BYOK_TYPE") or "openai",
                      byok_key_env=env("DASHATLAS_AI_BYOK_KEY_ENV") or None, azure_version=env("DASHATLAS_AI_BYOK_AZURE_VERSION") or None,
                      timeout=float(env("DASHATLAS_AI_TIMEOUT") or 300), looked_at=looked)
