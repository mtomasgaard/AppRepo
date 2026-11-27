"""Is the Copilot SDK installed, which version, and is its native runtime on disk - answered
WITHOUT importing the SDK (importing it pulls in pydantic and httpx, and the app must not pay
for that at start-up or when the assistant is off). The paths follow the SDK's own rules
(``copilot/_cli_download.py``, version 2.0.3)."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import platform
import re
import sys
from pathlib import Path

DIST = "microsoft-copilot-sdk"
_PLATFORMS = {("linux", "x86_64"): "linux-x64", ("linux", "aarch64"): "linux-arm64", ("linux", "arm64"): "linux-arm64",
              ("darwin", "x86_64"): "darwin-x64", ("darwin", "arm64"): "darwin-arm64",
              ("win32", "AMD64"): "win32-x64", ("win32", "ARM64"): "win32-arm64"}


def sdk_version() -> str | None:
    if importlib.util.find_spec("copilot") is None:
        return None
    try:
        return importlib.metadata.version(DIST)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def runtime_version() -> str | None:
    """The runtime version the installed SDK pins (its ``_cli_version.py``)."""
    spec = importlib.util.find_spec("copilot")
    if spec is None or not spec.submodule_search_locations:
        return None
    f = Path(list(spec.submodule_search_locations)[0]) / "_cli_version.py"
    try:
        m = re.search(r'^CLI_VERSION:\s*str\s*\|\s*None\s*=\s*"([^"]+)"', f.read_text(encoding="utf-8"), re.M)
    except OSError:
        return None
    return m.group(1) if m else None


def _cache_dir(version: str) -> Path:
    override = os.environ.get("COPILOT_CLI_EXTRACT_DIR")
    if override:
        return Path(override)
    if sys.platform == "darwin":
        root = Path.home() / "Library" / "Caches" / "copilot-sdk"
    elif sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "copilot-sdk"
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "copilot-sdk"
    return root / "cli" / re.sub(r"[^A-Za-z0-9._-]", "_", version)


def runtime_path(explicit: str | None = None) -> tuple[str | None, str]:
    """(path of the runtime executable or None, where it was looked for)."""
    for cand, how in ((explicit, "setting runtimePath"), (os.environ.get("COPILOT_CLI_PATH"), "COPILOT_CLI_PATH")):
        if cand:
            return (cand if Path(cand).is_file() else None), f"{how}: {cand}"
    ver = runtime_version()
    if ver is None:
        return None, "the SDK is not installed"
    plat = _PLATFORMS.get((sys.platform, platform.machine()))
    if plat is None:
        return None, f"no runtime build for {sys.platform} {platform.machine()}"
    exe = "copilot-runtime.exe" if sys.platform == "win32" else "copilot-runtime"
    p = _cache_dir(ver) / "prebuilds" / plat / exe
    return (str(p) if p.is_file() else None), str(p)
