"""Assistant settings, from the environment only. Keys are never stored in files: a BYOK key is
named by the environment variable that holds it.

* ``DASHATLAS_AI``: ``off`` | ``auto`` (default: Copilot when its runtime is found, else off) |
  ``copilot`` | ``scripted`` (offline stand-in for tests and demos)
* ``DASHATLAS_AI_MODEL``: model id (provider default when empty)
* ``DASHATLAS_COPILOT_CLI`` or ``COPILOT_CLI_PATH``: the Copilot runtime binary; else the one the SDK has downloaded
  (``python -m copilot download-runtime``), else ``copilot`` on PATH
* BYOK (a company model endpoint instead of GitHub Copilot): ``DASHATLAS_AI_BYOK_URL``,
  ``DASHATLAS_AI_BYOK_TYPE`` (openai | azure | anthropic | ollama), ``DASHATLAS_AI_BYOK_KEY_ENV``
  (the NAME of the variable holding the key), ``DASHATLAS_AI_BYOK_AZURE_VERSION``
* ``DASHATLAS_AI_TIMEOUT``: seconds one request may take (default 300)
"""

from __future__ import annotations

import importlib.util
import os
import platform
import re
import shutil
import sys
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


def sdk_runtime() -> str | None:
    """Where the SDK keeps the runtime it downloads (its ``_cli_download.py``), without importing the SDK."""
    spec = importlib.util.find_spec("copilot")
    if spec is None or not spec.submodule_search_locations:
        return None
    try:
        pinned = re.search(r'^CLI_VERSION[^=]*=\s*"([^"]+)"', (Path(spec.submodule_search_locations[0]) / "_cli_version.py").read_text(encoding="utf-8"), re.M)
    except OSError:
        return None
    if not pinned:
        return None
    if os.environ.get("COPILOT_CLI_EXTRACT_DIR"):
        root = Path(os.environ["COPILOT_CLI_EXTRACT_DIR"])
    else:
        base = {"win32": os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local", "darwin": Path.home() / "Library" / "Caches"}.get(
            sys.platform, os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        root = Path(base) / "copilot-sdk" / "cli" / re.sub(r"[^A-Za-z0-9._-]", "_", pinned.group(1))
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    system = {"win32": "win32", "darwin": "darwin"}.get(sys.platform, "linux")
    return str(root / "prebuilds" / f"{system}-{arch}" / ("copilot-runtime.exe" if system == "win32" else "copilot-runtime"))


def settings() -> AiSettings:
    env = os.environ.get
    looked = []
    rt = env("DASHATLAS_COPILOT_CLI") or env("COPILOT_CLI_PATH")
    if rt:
        looked.append(rt)
        if not Path(rt).exists():
            rt = None
    if not rt and (own := sdk_runtime()):
        looked.append(own)
        rt = own if Path(own).is_file() else None
    if not rt:
        found = shutil.which("copilot")
        looked.append("copilot on PATH")
        rt = found
    return AiSettings(mode=(env("DASHATLAS_AI") or "auto").lower(), model=env("DASHATLAS_AI_MODEL") or None, runtime=rt,
                      byok_url=env("DASHATLAS_AI_BYOK_URL") or None, byok_type=env("DASHATLAS_AI_BYOK_TYPE") or "openai",
                      byok_key_env=env("DASHATLAS_AI_BYOK_KEY_ENV") or None, azure_version=env("DASHATLAS_AI_BYOK_AZURE_VERSION") or None,
                      timeout=float(env("DASHATLAS_AI_TIMEOUT") or 300), looked_at=looked)
