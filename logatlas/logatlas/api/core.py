"""Endpoint registry and dispatcher.

Writing an endpoint::

    from logatlas.api.core import endpoint, ApiError
    from logatlas.encoding import nd

    @endpoint(cache=True)
    def histogram(api, curve: str, filter: dict | None = None, bins: int = 40):
        project = api.require_project()
        ...
        return {"edges": edges, "counts": nd(counts, "i4")}

* The function name is the method name the frontend calls.
* The first argument is the :class:`Api` instance (application state); the
  rest are keyword arguments taken from the JSON params object (camelCase keys
  from the frontend are passed through unchanged - name parameters to match).
* Return plain JSON-able structures; wrap large numeric arrays with ``nd()``.
* Raise :class:`ApiError` for expected, user-facing problems (bad input, no
  data after filtering). Anything else is reported as an internal error with a
  traceback.
* ``cache=True`` memoises the encoded response per (method, params) until the
  project changes. Use it for pure, expensive computations only.
* ``mutates=True`` marks an endpoint that changes application state (opens a
  project, loads a grid, edits exclusions...). It runs alone: calls already in
  flight finish first and later calls wait, so readers never see a half-changed
  project whichever transport delivers the calls.
* ``lock=False`` lets an endpoint run without the project read / write lock. Only for
  endpoints that never touch the project and must answer while a state-changing call runs
  (the assistant's poll, ``logatlas/api/endpoints_assistant.py``: it reports the progress of
  a change the assistant itself started). Such an endpoint cannot be cached or mutating.
"""

from __future__ import annotations

import importlib
import inspect
import json
import os
import pkgutil
import sys
import threading
import time
import traceback
from collections import OrderedDict
from typing import Any, Callable

from ..encoding import dumps

_REGISTRY: dict[str, "_Endpoint"] = {}
_DISCOVERED = False
_DISCOVER_LOCK = threading.Lock()
_CACHE_SIZE = 96
# The cache also stops at this many megabytes of encoded responses (a grid shell mesh or a
# layer of a 10-million-cell grid is tens of MB); a response larger than a quarter of it is
# not cached at all. LOGATLAS_CACHE_MB overrides.
_CACHE_MB = 512.0


def release_memory() -> None:
    """Collect garbage and hand freed heap back to the operating system.

    After a state change (another project or grid, new properties) the old arrays are
    freed, but glibc keeps most of the freed heap mapped, so the resident size of the
    process kept the high-water mark of every project opened. ``malloc_trim`` returns
    it (Linux / glibc only; elsewhere this is just a garbage collection).
    """
    import gc

    gc.collect()
    if sys.platform.startswith("linux"):
        try:
            import ctypes

            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):
            pass


class ApiError(Exception):
    """An expected failure whose message is shown to the user as-is."""


class _ReadWriteLock:
    """Many concurrent readers or one writer; a waiting writer holds new readers back."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._readers = 0
        self._writer = False
        self._writers_waiting = 0

    def acquire(self, write: bool) -> None:
        with self._cond:
            if write:
                self._writers_waiting += 1
                try:
                    while self._writer or self._readers:
                        self._cond.wait()
                finally:
                    self._writers_waiting -= 1
                self._writer = True
            else:
                while self._writer or self._writers_waiting:
                    self._cond.wait()
                self._readers += 1

    def release(self, write: bool) -> None:
        with self._cond:
            if write:
                self._writer = False
            else:
                self._readers -= 1
            self._cond.notify_all()


class _Endpoint:
    __slots__ = ("name", "fn", "cache", "mutates", "lock", "params", "accepts_kwargs", "doc")

    def __init__(self, name: str, fn: Callable, cache: bool, mutates: bool = False, lock: bool = True):
        self.name = name
        self.fn = fn
        self.cache = cache
        self.mutates = mutates
        self.lock = lock
        sig = inspect.signature(fn)
        self.params = list(sig.parameters)[1:]
        self.accepts_kwargs = any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        self.doc = inspect.getdoc(fn) or ""


def endpoint(
    fn: Callable | None = None, *, name: str | None = None, cache: bool = False, mutates: bool = False,
    lock: bool = True,
):
    """Register ``fn(api, **params)`` as an API method. Usable bare or with options."""

    def register(f: Callable) -> Callable:
        key = name or f.__name__
        if key in _REGISTRY and _REGISTRY[key].fn.__module__ != f.__module__:
            raise RuntimeError(
                f"endpoint {key!r} is defined in both {_REGISTRY[key].fn.__module__} and {f.__module__}"
            )
        if cache and mutates:
            raise RuntimeError(f"endpoint {key!r}: a state-changing endpoint cannot be cached")
        if not lock and (cache or mutates):
            raise RuntimeError(f"endpoint {key!r}: only a plain reader can run without the state lock")
        _REGISTRY[key] = _Endpoint(key, f, cache, mutates, lock)
        return f

    return register(fn) if fn is not None else register


def _discover() -> None:
    """Import every ``logatlas.api.endpoints_*`` module exactly once."""
    global _DISCOVERED
    if _DISCOVERED:
        return
    with _DISCOVER_LOCK:
        if _DISCOVERED:
            return
        package = importlib.import_module(__package__)
        for mod in pkgutil.iter_modules(package.__path__):
            if mod.name.startswith("endpoints_"):
                importlib.import_module(f"{__package__}.{mod.name}")
        _DISCOVERED = True


def warm_up() -> threading.Thread:
    """Import the endpoint modules in the background so the first UI call does not pay for it,
    then compile / load the optional compiled kernels (:mod:`logatlas.kernels`; a request that
    comes first runs the numpy code instead of waiting)."""

    def run() -> None:
        _discover()
        from .. import kernels

        kernels.warm_up(background=False)

    thread = threading.Thread(target=run, name="logatlas-warmup", daemon=True)
    thread.start()
    return thread


def list_endpoints() -> dict[str, dict]:
    _discover()
    return {
        n: {"params": e.params, "cache": e.cache, "mutates": e.mutates, "doc": e.doc.split("\n\n")[0]}
        for n, e in sorted(_REGISTRY.items())
    }


def is_mutating(method: str) -> bool:
    """Whether ``method`` changes application state (unknown methods: False)."""
    _discover()
    ep = _REGISTRY.get(method)
    return bool(ep and ep.mutates)


class Api:
    """Application state plus the single ``call`` entry point used by all transports."""

    def __init__(self) -> None:
        self.project = None  # logatlas.model.Project | None
        self.window = None  # pywebview window when running as a desktop app (file dialogs)
        self.state: dict[str, Any] = {}  # scratch space for endpoint modules
        self._generation = 0
        self._cache: OrderedDict[tuple, str] = OrderedDict()
        self._cache_bytes = 0  # total length of the cached responses
        self._lock = threading.RLock()
        self._state_lock = _ReadWriteLock()

    # ------------------------------------------------------------------ state
    @property
    def generation(self) -> int:
        """Counter that changes whenever the project or anything derived from it may have
        changed (new project, grid loaded, exclusions edited...). Endpoint modules that keep
        their own caches compare it to know when to drop them."""
        return self._generation

    def set_project(self, project) -> None:
        """Make ``project`` current and drop cached results.

        Applies the user's saved data-quality edits (exclusions, position-uncertainty
        settings) and adds the derived geometry curves.
        """
        edits_path = None
        if project is not None:
            from ..edits import load_edits

            edits_path = load_edits(project)
            project.update_geometry_curves()
        with self._lock:
            self.project = project
            self.state["editsPath"] = str(edits_path) if edits_path else None
            self.invalidate()

    def _remember(self, key: tuple, out: str) -> None:
        """Keep an encoded response, within the entry and size bounds (LRU)."""
        limit = float(os.environ.get("LOGATLAS_CACHE_MB", _CACHE_MB)) * 1e6
        if len(out) > limit / 4:
            return
        with self._lock:
            self._cache[key] = out
            self._cache_bytes += len(out)
            while len(self._cache) > _CACHE_SIZE or (self._cache_bytes > limit and len(self._cache) > 1):
                _, old = self._cache.popitem(last=False)
                self._cache_bytes -= len(old)

    def invalidate(self) -> None:
        """Drop cached results; call after mutating the project (new zones, grid, wells...)."""
        with self._lock:
            self._generation += 1
            self._cache.clear()
            self._cache_bytes = 0

    def require_project(self):
        if self.project is None:
            raise ApiError("No project is open.")
        return self.project

    # --------------------------------------------------------------- dispatch
    def invoke(self, method: str, /, **params: Any) -> Any:
        """Python-level call returning the raw (un-encoded) result. Raises on error.

        ``method`` is positional-only so endpoints may themselves take a ``method`` parameter.
        """
        _discover()
        ep = _REGISTRY.get(method)
        if ep is None:
            raise ApiError(f"Unknown API method {method!r}.")
        if not ep.accepts_kwargs:
            unknown = [k for k in params if k not in ep.params]
            if unknown:
                raise ApiError(f"{method}: unexpected parameter(s) {unknown}; accepts {ep.params}.")
        return ep.fn(self, **params)

    def call(self, method: str, params_json: str | None = None) -> str:
        """JSON-in / JSON-out. Never raises: returns ``{"ok":true,"result":..}`` or
        ``{"ok":false,"error":{"kind","message","trace"}}`` plus ``ms`` timing."""
        t0 = time.perf_counter()
        try:
            params = json.loads(params_json) if params_json else {}
            if not isinstance(params, dict):
                raise ApiError("params must be a JSON object")
            _discover()
            ep = _REGISTRY.get(method)
            key = None
            if ep is not None and ep.cache:
                key = (method, json.dumps(params, sort_keys=True), self._generation)
                with self._lock:
                    hit = self._cache.get(key)
                    if hit is not None:
                        self._cache.move_to_end(key)
                        return hit
            write = bool(ep is not None and ep.mutates)
            locked = ep is None or ep.lock
            if locked:
                self._state_lock.acquire(write)
            try:
                body = dumps(self.invoke(method, **params))
                if write:
                    release_memory()  # a replaced project / grid leaves gigabytes of freed heap
            finally:
                if locked:
                    self._state_lock.release(write)
            ms = round((time.perf_counter() - t0) * 1000, 1)
            out = f'{{"ok":true,"ms":{ms},"result":{body}}}'
            if key is not None and key[2] == self._generation:
                self._remember(key, out)
            return out
        except ApiError as exc:
            return dumps({"ok": False, "error": {"kind": "user", "message": str(exc), "trace": None}})
        except Exception as exc:  # noqa: BLE001 - the boundary must never raise
            return dumps(
                {
                    "ok": False,
                    "error": {
                        "kind": "internal",
                        "message": f"{type(exc).__name__}: {exc}",
                        "trace": traceback.format_exc(),
                    },
                }
            )
