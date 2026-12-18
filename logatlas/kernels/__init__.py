"""Compiled kernels (Numba), optional.

One place decides whether the compiled loops are used:

* ``LOGATLAS_NUMBA=0`` (or ``off`` / ``false``) turns them off; anything else, or unset, uses
  them when Numba imports.
* Numba missing, failing to import or failing to compile a kernel: the pure numpy / Python
  code runs instead, with one log line - never an error for the user. The numpy code stays
  the reference: every kernel returns bit-identical results to it (``tests/test_kernels.py``).
* Compilation is cached on disk (``NUMBA_CACHE_DIR``, by default ``<user cache>/logatlas/numba``;
  a package folder may be read-only) and happens in a background thread started with the
  engine (:func:`warm_up`). A request never waits for a compilation: until a kernel is ready,
  :func:`get` returns ``None`` and the caller runs its numpy path.
* No ``fastmath``: the arithmetic is IEEE in the written order, so the results do not depend
  on the machine's vector width or the number of cores.
* Each kernel is its own module, imported when it is built: one that cannot be imported or
  compiled on a machine (a missing C symbol, another scipy) turns only itself off.
* Kernels with a parallel loop (``prange``) run one at a time (:func:`one_at_a_time`): requests
  come in on several threads, and Numba's fallback threading layer (``workqueue``, used when
  neither TBB nor an OpenMP runtime loads) ends the process on concurrent use.

``status()`` says what is active, with the compile / cache-load time of every kernel; the
bench writes it into its JSON.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

_OFF = ("0", "off", "false", "no", "none")
_lock = threading.Lock()
_ready: dict[str, Callable] = {}
_times: dict[str, float] = {}
_failed: dict[str, str] = {}
_building: dict[str, threading.Event] = {}
_numba_error: str | None = None
_numba_checked = False
_warm_thread: threading.Thread | None = None

# kernel name -> its module in this package (imported only when the kernel is built)
_MODULES = {"gibbs_sweeps": "gibbs", "cells": "cells", "volumes": "volumes", "idw": "idw"}
# on-demand kernels (name -> absolute module): built by require() only, never by warm_up() /
# wait_ready(), so the app's start-up does not compile what a user may never call
_ON_DEMAND = {"seismic": "logatlas.seismic._numba"}

_PARALLEL = threading.Lock()


def one_at_a_time(fn: Callable) -> Callable:
    """A kernel with a parallel loop behind one process-wide lock.

    Such a kernel already uses every core, so two of them at once gain nothing; and with Numba's
    ``workqueue`` threading layer two at once end the process ("Concurrent access has been
    detected"). Which layer loads depends on the machine (TBB, an OpenMP runtime, else
    workqueue), so the kernels never rely on it (``tests/test_kernels.py``)."""

    def call(*args):
        with _PARALLEL:
            return fn(*args)

    call.__wrapped__ = fn
    call.__name__ = getattr(fn, "__name__", "kernel")
    return call


def wanted() -> bool:
    """Whether the user allows the kernels (``LOGATLAS_NUMBA``)."""
    return os.environ.get("LOGATLAS_NUMBA", "1").strip().lower() not in _OFF


def cache_root() -> Path:
    env = os.environ.get("LOGATLAS_CACHE_DIR")
    if env and env.strip().lower() not in ("", "0", "off", "none", "false"):
        return Path(env).expanduser()
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "logatlas"


def _numba():
    """Import Numba once (with its on-disk cache folder set first); None when unavailable."""
    global _numba_checked, _numba_error
    if not _numba_checked:
        _numba_checked = True
        if "NUMBA_CACHE_DIR" not in os.environ:
            try:
                d = cache_root() / "numba"
                d.mkdir(parents=True, exist_ok=True)
                os.environ["NUMBA_CACHE_DIR"] = str(d)
            except OSError:
                pass
        try:
            import numba  # noqa: F401
        except Exception as exc:  # noqa: BLE001 - absent or broken: numpy path
            _numba_error = f"{type(exc).__name__}: {exc}"
            log.info("Numba not available (%s): compiled kernels off, numpy code used", _numba_error)
    if _numba_error is not None:
        return None
    import numba

    return numba


def available() -> bool:
    return wanted() and _numba() is not None


def _build(name: str) -> Callable | None:
    """Compile (or load from the disk cache) one kernel and run it once on tiny inputs."""
    if not available():
        return None
    with _lock:
        if name in _ready:
            return _ready[name]
        if name in _failed:
            return None
        ev = _building.get(name)
        mine = ev is None
        if mine:
            ev = _building[name] = threading.Event()
    if not mine:
        ev.wait()
        return _ready.get(name)
    t0 = time.perf_counter()
    try:
        import importlib

        mod = f"{__name__}.{_MODULES[name]}" if name in _MODULES else _ON_DEMAND[name]
        fn = importlib.import_module(mod).build()
        with _lock:
            _ready[name] = fn
            _times[name] = round(time.perf_counter() - t0, 3)
        log.info("kernel %s ready in %.2f s", name, _times[name])
        return fn
    except Exception as exc:  # noqa: BLE001 - any import / compile failure: numpy path, one log line
        with _lock:
            _failed[name] = f"{type(exc).__name__}: {exc}"
        log.warning("kernel %s could not be built (%s): numpy code used", name, _failed[name])
        return None
    finally:
        ev.set()


def get(name: str) -> Callable | None:
    """The compiled kernel when it is ready, else None (never waits for a compilation)."""
    if not wanted():
        return None
    return _ready.get(name)


def require(name: str) -> Callable | None:
    """The compiled kernel, compiling it now if needed (tests, the bench); None when off."""
    if not wanted():
        return None
    return _ready.get(name) or _build(name)


def warm_up(background: bool = True) -> None:
    """Compile / load every kernel; in a daemon thread unless ``background`` is False."""
    global _warm_thread
    if not wanted():
        return

    def run():
        for name in _MODULES:
            _build(name)

    if not background:
        run()
        return
    with _lock:
        if _warm_thread is not None:
            return
        _warm_thread = threading.Thread(target=run, name="logatlas-kernels", daemon=True)
    _warm_thread.start()


def wait_ready() -> bool:
    """Build every kernel, or wait for the thread that is building it (bench, tests); whether
    all of them are ready."""
    if not available():
        return False
    for name in _MODULES:
        _build(name)
    return all(n in _ready for n in _MODULES)


def run_parallel(tasks: list[Callable]) -> list:
    """Run independent tasks (compiled kernels that release the GIL) in threads; results in task
    order, the first exception re-raised. A task's result never depends on the others or on the
    number of cores, so this changes only the time."""
    if len(tasks) <= 1:
        return [t() for t in tasks]
    out: list = [None] * len(tasks)
    err: list = []

    def one(i: int) -> None:
        try:
            out[i] = tasks[i]()
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller's thread
            err.append(exc)

    threads = [threading.Thread(target=one, args=(i,), name="logatlas-kernel-task", daemon=True)
               for i in range(1, len(tasks))]
    for t in threads:
        t.start()
    one(0)
    for t in threads:
        t.join()
    if err:
        raise err[0]
    return out


def status() -> dict:
    return {
        "wanted": wanted(),
        "numba": (None if _numba() is None else __import__("numba").__version__) if wanted() else None,
        "error": _numba_error if wanted() else None,
        "ready": sorted(_ready),
        "failed": dict(_failed),
        "compileSeconds": dict(_times),
        "cacheDir": os.environ.get("NUMBA_CACHE_DIR"),
    }
