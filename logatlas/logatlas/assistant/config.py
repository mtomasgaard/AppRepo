"""Assistant settings: environment variables over an optional JSON file over defaults.

Nothing here imports the Copilot SDK, pydantic or httpx: the app reads its settings (and the
panel says what is missing) without the optional extra installed.

Secrets never go into the file. A key or token is named by the environment variable that holds
it (``byokKeyEnv``, ``githubTokenEnv``); a file entry that looks like a secret is ignored with a
warning in :attr:`Settings.warnings`.

=============================  =====================================  ===========================
environment variable           file key (``assistant.json``)          default
=============================  =====================================  ===========================
LOGATLAS_ASSISTANT             mode: off | auto | copilot | simulated off (DEFAULT_MODE)
LOGATLAS_ASSISTANT_MODEL       model                                  (the service's default)
LOGATLAS_ASSISTANT_PROVIDER    provider: github | byok                github
LOGATLAS_ASSISTANT_BYOK_TYPE   byokType: openai|azure|anthropic|...   openai
LOGATLAS_ASSISTANT_BYOK_URL    byokBaseUrl                            -
LOGATLAS_ASSISTANT_BYOK_KEY_ENV byokKeyEnv (NAME of the variable)     -
LOGATLAS_ASSISTANT_BYOK_WIRE_API byokWireApi: completions|responses   -
LOGATLAS_ASSISTANT_AZURE_API_VERSION azureApiVersion                  -
LOGATLAS_ASSISTANT_TOKEN_ENV   githubTokenEnv (NAME of the variable)  COPILOT_GITHUB_TOKEN
LOGATLAS_ASSISTANT_TRANSPORT   transport: stdio | inprocess           stdio
LOGATLAS_ASSISTANT_RUNTIME     runtimePath (a copilot-runtime binary) the SDK's cache
LOGATLAS_ASSISTANT_HOME        runtimeHome (the runtime's own folder) <cache>/assistant/copilot-home
LOGATLAS_ASSISTANT_RESULT_BYTES resultBytes                           12000
LOGATLAS_ASSISTANT_TABLE_ROWS  tableRows                              40
LOGATLAS_ASSISTANT_WEB         web: 0 | 1                             0
LOGATLAS_ASSISTANT_REPORTS     reportsDir                             <cache>/assistant/reports
LOGATLAS_ASSISTANT_APPROVAL_TIMEOUT approvalTimeout (s)               600
LOGATLAS_ASSISTANT_TURN_TIMEOUT turnTimeout (s)                       900
LOGATLAS_ASSISTANT_EFFORT      reasoningEffort: low|medium|high|...   -
LOGATLAS_ASSISTANT_CONFIG      (path of the JSON file itself)         <user config>/logatlas/assistant.json
=============================  =====================================  ===========================
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

MODES = ("off", "auto", "copilot", "simulated")
# The assistant is switched OFF by default since 2026-12-18 (the user's request: "turn the ai thing
# off (but make it easy to re-apply)"): no button, no Ctrl+I, no panel, nothing imported. Its code
# and tests stay. To turn it back on, any one of:
#   * this line: DEFAULT_MODE = "auto"                       (for everyone)
#   * LOGATLAS_ASSISTANT=auto python -m logatlas ...         (one start)
#   * {"mode": "auto"} in assistant.json (config_path())     (this machine)
# "auto" uses the Copilot SDK when it is installed and signed in; "simulated" is the scripted demo.
DEFAULT_MODE = "off"
PROVIDERS = ("github", "byok")
TRANSPORTS = ("stdio", "inprocess")
BYOK_TYPES = ("openai", "azure", "anthropic", "google")
# Only the variable whose name says it is for Copilot. GH_TOKEN / GITHUB_TOKEN are what git, the
# gh CLI and CI set for other purposes: they are used only when githubTokenEnv names them, so the
# field's data never reaches GitHub Copilot on a token nobody chose for it.
TOKEN_ENV_DEFAULTS = ("COPILOT_GITHUB_TOKEN",)
# every variable the Copilot runtime would pick a token from by itself
RUNTIME_TOKEN_VARS = ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")

# setting -> (environment variable, file key, type)
_FIELDS: dict[str, tuple[str, str, type]] = {
    "mode": ("LOGATLAS_ASSISTANT", "mode", str),
    "model": ("LOGATLAS_ASSISTANT_MODEL", "model", str),
    "provider": ("LOGATLAS_ASSISTANT_PROVIDER", "provider", str),
    "byok_type": ("LOGATLAS_ASSISTANT_BYOK_TYPE", "byokType", str),
    "byok_base_url": ("LOGATLAS_ASSISTANT_BYOK_URL", "byokBaseUrl", str),
    "byok_key_env": ("LOGATLAS_ASSISTANT_BYOK_KEY_ENV", "byokKeyEnv", str),
    "byok_wire_api": ("LOGATLAS_ASSISTANT_BYOK_WIRE_API", "byokWireApi", str),
    "azure_api_version": ("LOGATLAS_ASSISTANT_AZURE_API_VERSION", "azureApiVersion", str),
    "github_token_env": ("LOGATLAS_ASSISTANT_TOKEN_ENV", "githubTokenEnv", str),
    "transport": ("LOGATLAS_ASSISTANT_TRANSPORT", "transport", str),
    "runtime_path": ("LOGATLAS_ASSISTANT_RUNTIME", "runtimePath", str),
    "runtime_home": ("LOGATLAS_ASSISTANT_HOME", "runtimeHome", str),
    "result_bytes": ("LOGATLAS_ASSISTANT_RESULT_BYTES", "resultBytes", int),
    "table_rows": ("LOGATLAS_ASSISTANT_TABLE_ROWS", "tableRows", int),
    "web": ("LOGATLAS_ASSISTANT_WEB", "web", bool),
    "reports_dir": ("LOGATLAS_ASSISTANT_REPORTS", "reportsDir", str),
    "approval_timeout": ("LOGATLAS_ASSISTANT_APPROVAL_TIMEOUT", "approvalTimeout", float),
    "turn_timeout": ("LOGATLAS_ASSISTANT_TURN_TIMEOUT", "turnTimeout", float),
    "reasoning_effort": ("LOGATLAS_ASSISTANT_EFFORT", "reasoningEffort", str),
}
# what the panel may change at run time (assistant_settings); the rest needs a restart
RUNTIME_SETTABLE = ("mode", "model", "web", "result_bytes", "table_rows", "approval_timeout")
_SECRET_WORDS = ("key", "token", "secret", "password")


@dataclass
class Settings:
    mode: str = DEFAULT_MODE
    model: str | None = None
    provider: str = "github"
    byok_type: str = "openai"
    byok_base_url: str | None = None
    byok_key_env: str | None = None
    byok_wire_api: str | None = None
    azure_api_version: str | None = None
    github_token_env: str | None = None
    transport: str = "stdio"
    runtime_path: str | None = None
    runtime_home: str | None = None
    result_bytes: int = 12000
    table_rows: int = 40
    web: bool = False
    reports_dir: str | None = None
    approval_timeout: float = 600.0
    turn_timeout: float = 900.0
    reasoning_effort: str | None = None
    # where each value came from: 'default' | 'file' | 'env' | 'panel'
    sources: dict = field(default_factory=dict)
    config_file: str | None = None
    warnings: list = field(default_factory=list)

    # ------------------------------------------------------------------ derived
    def token_env_names(self) -> list[str]:
        return [self.github_token_env] if self.github_token_env else list(TOKEN_ENV_DEFAULTS)

    def github_token(self) -> tuple[str | None, str | None]:
        """(the token, the variable it came from) - the first set of the candidate variables."""
        for name in self.token_env_names():
            v = os.environ.get(name)
            if v:
                return v, name
        return None, None

    def byok_key(self) -> str | None:
        return os.environ.get(self.byok_key_env) if self.byok_key_env else None

    def home_dir(self) -> Path:
        """The runtime's own folder (session state, its config): never ``~/.copilot``."""
        return Path(self.runtime_home).expanduser() if self.runtime_home else assistant_dir() / "copilot-home"

    def reports_path(self) -> Path:
        return Path(self.reports_dir).expanduser() if self.reports_dir else assistant_dir() / "reports"

    def public(self) -> dict:
        """The settings as the panel shows them (no secret values: only variable NAMES and
        whether they are set)."""
        d = {k: v for k, v in asdict(self).items() if k not in ("warnings",)}
        token, token_var = self.github_token()
        d["githubTokenSet"] = token is not None
        d["githubTokenVar"] = token_var
        d["byokKeySet"] = bool(self.byok_key())
        d["runtimeSettable"] = list(RUNTIME_SETTABLE)
        d["warnings"] = list(self.warnings)
        return _camel(d)


def _camel(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        parts = k.split("_")
        out[parts[0] + "".join(p.title() for p in parts[1:])] = v
    return out


def assistant_dir() -> Path:
    from ..kernels import cache_root

    return cache_root() / "assistant"


def config_dir() -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "logatlas"


def config_path() -> Path:
    env = os.environ.get("LOGATLAS_ASSISTANT_CONFIG")
    return Path(env).expanduser() if env else config_dir() / "assistant.json"


def _convert(kind: type, raw):
    if kind is bool:
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    if kind is int:
        return int(raw)
    if kind is float:
        return float(raw)
    s = str(raw).strip()
    return s or None


def validate(s: Settings) -> None:
    """Clamp and check values in place; problems go to ``s.warnings``."""
    def bad(name, value, allowed, default):
        s.warnings.append(f"{name}={value!r} is not one of {', '.join(allowed)}; using {default!r}")
        return default

    s.mode = (s.mode or DEFAULT_MODE).lower()
    if s.mode not in MODES:
        s.mode = bad("mode", s.mode, MODES, DEFAULT_MODE)
    if s.provider not in PROVIDERS:
        s.provider = bad("provider", s.provider, PROVIDERS, "github")
    if s.transport not in TRANSPORTS:
        s.transport = bad("transport", s.transport, TRANSPORTS, "stdio")
    if s.byok_type not in BYOK_TYPES and s.byok_type != "ollama":
        s.byok_type = bad("byokType", s.byok_type, BYOK_TYPES, "openai")
    s.result_bytes = max(1000, min(int(s.result_bytes), 200_000))
    s.table_rows = max(5, min(int(s.table_rows), 500))
    s.approval_timeout = max(5.0, float(s.approval_timeout))
    s.turn_timeout = max(30.0, float(s.turn_timeout))


def load(environ: dict | None = None, file: Path | None = None) -> Settings:
    """Settings from defaults, then the JSON file (if any), then environment variables."""
    env = os.environ if environ is None else environ
    s = Settings()
    for name in _FIELDS:
        s.sources[name] = "default"
    path = file if file is not None else config_path()
    s.config_file = str(path)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("the file must hold a JSON object")
        except (OSError, ValueError) as exc:
            s.warnings.append(f"could not read {path}: {exc}")
            data = {}
        known = {fk: name for name, (_, fk, _) in _FIELDS.items()}
        for k, v in data.items():
            if k not in known:
                if any(w in k.lower() for w in _SECRET_WORDS):
                    s.warnings.append(f"{path}: {k!r} ignored - put secrets in an environment variable "
                                      "and name the variable (byokKeyEnv / githubTokenEnv)")
                else:
                    s.warnings.append(f"{path}: unknown setting {k!r} ignored")
                continue
            name = known[k]
            try:
                setattr(s, name, _convert(_FIELDS[name][2], v))
                s.sources[name] = "file"
            except (TypeError, ValueError):
                s.warnings.append(f"{path}: {k}={v!r} is not valid")
    for name, (var, _, kind) in _FIELDS.items():
        if var in env and str(env[var]).strip() != "":
            try:
                setattr(s, name, _convert(kind, env[var]))
                s.sources[name] = "env"
            except (TypeError, ValueError):
                s.warnings.append(f"{var}={env[var]!r} is not valid")
    validate(s)
    return s


def apply_patch(s: Settings, patch: dict) -> list[str]:
    """Change the run-time settable values (camelCase keys, from the panel). Returns the names
    changed. Unknown or restart-only keys raise ValueError."""
    by_key = {fk: name for name, (_, fk, _) in _FIELDS.items()}
    changed = []
    for k, v in (patch or {}).items():
        name = by_key.get(k)
        if name is None or name not in RUNTIME_SETTABLE:
            raise ValueError(f"{k!r} cannot be changed from the panel (settable: "
                             f"{', '.join(_FIELDS[n][1] for n in RUNTIME_SETTABLE)})")
        setattr(s, name, _convert(_FIELDS[name][2], v) if v is not None else None)
        s.sources[name] = "panel"
        changed.append(name)
    validate(s)
    return changed
