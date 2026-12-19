"""Reuse of the sibling apps (Python host only).

Two ways:

* **Data**: ``source_open`` reads a SimAtlas store or a LogAtlas project and adds dashboard
  datasets (summary vectors, well rates, top-layer cells; well header, logs, tops), so every
  plot in the library can show them.
* **Views**: an *app* widget runs the real LogAtlas / SimAtlas UI inside a dashboard tile. Its
  bundle comes from ``embed_bundle``. Its calls go through ``embed_call`` to a private engine
  instance of that app, living in this process. The embedded app answers exactly as it does
  on its own, with no port, because this endpoint passes its response envelopes through
  untouched (``raw``).
"""

from __future__ import annotations

import importlib
import json
import threading
from pathlib import Path

import numpy as np

from ..store import Dataset, StoreError, cat, date, num, slug
from .core import ApiError, endpoint
from .endpoints_data import EMBEDDABLE

_APPS = {m for m, *_ in EMBEDDABLE}
_EMBED_LOCK = threading.Lock()


def _require_app(app: str):
    if app not in _APPS:
        raise ApiError(f"unknown app {app!r}")
    try:
        return importlib.import_module(app)
    except ImportError as exc:
        raise ApiError(f"{app} is not installed in this Python environment") from exc


# ----------------------------------------------------------------- embedding
@endpoint(cache=True)
def embed_bundle(api, app: str):
    """The app's single-file UI (``web/index.html``) as text, for an iframe ``srcdoc``."""
    mod = _require_app(app)
    index = Path(mod.__file__).resolve().parent / "web" / "index.html"
    if not index.exists():
        raise ApiError(f"{app}: UI bundle not built ({index})")
    return {"app": app, "html": index.read_text(encoding="utf-8")}


def _instance(api, app: str, instance: str):
    with _EMBED_LOCK:
        pool = api.state.setdefault("embeds", {})
        inst = pool.get(instance)
        if inst is None or inst[0] != app:
            mod = importlib.import_module(f"{app}.api")
            inst = (app, mod.Api())
            pool[instance] = inst
        return inst[1]


@endpoint(raw=True, lock=False)
def embed_call(api, app: str, instance: str, method: str, params: str | dict | None = None):
    """Forward one call of an embedded app to its own engine; returns that engine's envelope."""
    _require_app(app)
    inner = _instance(api, app, str(instance))
    return inner.call(method, params if isinstance(params, str) else json.dumps(params or {}))


@endpoint
def embed_close(api, instance: str):
    with _EMBED_LOCK:
        api.state.get("embeds", {}).pop(str(instance), None)
    return {"instance": instance}


# --------------------------------------------------------------------- data
@endpoint(mutates=True)
def source_open(api, app: str, sample: str | None = None, path: str | None = None):
    """Add datasets from a SimAtlas store or a LogAtlas project (a sample id or a path)."""
    _require_app(app)
    if not sample and not path:
        raise ApiError("give a sample id or a path")
    try:
        made = _simatlas(sample, path) if app == "simatlas" else _logatlas(sample, path)
    except (StoreError, KeyError, OSError) as exc:
        raise ApiError(f"{app}: {exc}") from exc
    for ds in made:
        api.catalog.add(ds)
    api.invalidate()
    return [ds.meta() for ds in made]


def _simatlas(sample: str | None, path: str | None) -> list[Dataset]:
    from simatlas import samples, store

    p = Path(path) if path else samples.sample_path(sample)
    pr = store.open_project(p)
    tag = slug(f"sim_{sample or pr.name}")
    label = f"{pr.name} (SimAtlas)"
    field = {k: [] for k in ("run", "date")}
    fvec: dict[str, list] = {}
    wells = {k: [] for k in ("run", "well", "date")}
    wvec: dict[str, list] = {}
    units: dict[str, str] = {}
    run_ids = list(pr.runs)
    for rid in run_ids:
        r = pr.runs[rid]
        t = r.summary
        if t is None:
            continue
        units.update(r.units)
        d = t.column("DATE").to_numpy().astype("datetime64[ms]")
        names = r.vector_names()
        fields = [n for n in names if ":" not in n and n.startswith("F")]
        field["run"] += [rid] * d.size
        field["date"].append(d)
        for n in fields:
            fvec.setdefault(n, [])
        for n in fvec:
            fvec[n].append(r.vector(n) if r.has_vector(n) else np.full(d.size, np.nan))
        per = {}
        for n in names:
            if ":" in n and n.startswith("W"):
                kw, w = n.split(":", 1)
                per.setdefault(w, []).append(kw)
        kws = sorted({k for v in per.values() for k in v})
        for k in kws:
            wvec.setdefault(k, [])
        for w in per:
            wells["run"] += [rid] * d.size
            wells["well"] += [w] * d.size
            wells["date"].append(d)
            for k in wvec:
                wvec[k].append(r.vector(f"{k}:{w}") if r.has_vector(f"{k}:{w}") else np.full(d.size, np.nan))
    # pad vectors that appeared only in later runs
    out = []
    if field["date"]:
        nrow = sum(len(a) for a in field["date"])
        cols = [cat("run", field["run"], run_ids), date("date", np.concatenate(field["date"]))]
        for n, parts in fvec.items():
            v = np.concatenate(parts)
            if v.size == nrow:
                cols.append(num(n, v, units.get(n)))
        out.append(Dataset(f"{tag}_field", f"{label}: field vectors", cols, f"Field summary vectors of every run in {p}",
                           source="simatlas"))
    if wells["date"]:
        nrow = sum(len(a) for a in wells["date"])
        cols = [cat("run", wells["run"], run_ids), cat("well", wells["well"]), date("date", np.concatenate(wells["date"]))]
        for k, parts in wvec.items():
            v = np.concatenate(parts)
            if v.size == nrow:
                cols.append(num(k, v, units.get(k)))
        out.append(Dataset(f"{tag}_wells", f"{label}: well vectors", cols, f"Well summary vectors of every run in {p}",
                           source="simatlas"))
    g = pr.grid
    i, j, k = g.ijk()
    top = k == k.min()
    xyz = np.asarray(g.centres)[top]
    cols = [num("i", i[top] + 1), num("j", j[top] + 1), num("x", xyz[:, 0], "m", precise=True),
            num("y", xyz[:, 1], "m", precise=True), num("depth", xyz[:, 2], "m")]
    for s in ("PORO", "PERMX", "NTG"):
        if s in pr.static_names():
            cols.append(num(s, np.asarray(pr.static(s))[top]))
    base = pr.run()
    for d in ("PRESSURE", "SOIL", "SWAT"):
        if d in base.dynamic_names():
            cols.append(num(f"{d}_first", np.asarray(base.dynamic(d, 0))[top]))
            cols.append(num(f"{d}_last", np.asarray(base.dynamic(d, -1))[top]))
    out.append(Dataset(f"{tag}_cells", f"{label}: top-layer cells", cols,
                       f"Cell centres of the top layer with static and first/last dynamic values (run {base.id})",
                       source="simatlas"))
    return out


def _logatlas(sample: str | None, path: str | None) -> list[Dataset]:
    from logatlas.api import Api as LogApi

    la = LogApi()
    if sample:
        la.invoke("open_sample", id=sample)
    else:
        la.invoke("open_project", path=path)
    s = la.invoke("project_summary")
    tag = slug(f"log_{sample or s['name']}")
    label = f"{s['name']} (LogAtlas)"
    names = [w["name"] for w in s["wells"]]
    hdr = [cat("well", names, names)]
    for key, col, unit in (("x", "x", "m"), ("y", "y", "m"), ("kb", "kb", "m"), ("mdMin", "md_min", "m"),
                           ("mdMax", "md_max", "m"), ("nSamples", "samples", None)):
        hdr.append(num(col, [w.get(key) if w.get(key) is not None else np.nan for w in s["wells"]], unit,
                       precise=key in ("x", "y")))
    curves = [c["name"] for c in s["curves"] if c.get("kind") == "continuous"][:24]
    cunits = {c["name"]: c.get("unit") for c in s["curves"]}
    zones = [z["name"] if isinstance(z, dict) else str(z) for z in (s.get("zones") or [])]
    L = {k: [] for k in ("well", "md", "tvdss", "zone", *curves)}
    T = {k: [] for k in ("well", "surface", "md", "tvdss")}
    for w in names:
        wl = la.invoke("well_logs", well=w, curves=curves, maxSamples=None)
        md = np.asarray(wl["md"].array, dtype=float)
        L["well"] += [w] * md.size
        L["md"].append(md)
        L["tvdss"].append(np.asarray(wl["tvdss"].array, dtype=float))
        zc = np.asarray(wl["zone"].array) if wl.get("zone") is not None else np.full(md.size, -1)
        L["zone"] += [zones[int(c)] if 0 <= c < len(zones) else "" for c in zc]
        for c in curves:
            v = wl["curves"].get(c)
            L[c].append(np.asarray(v.array, dtype=float) if v is not None else np.full(md.size, np.nan))
        for t in wl.get("tops") or []:
            T["well"].append(w)
            T["surface"].append(t["name"])
            T["md"].append(t.get("md", np.nan))
            T["tvdss"].append(t.get("tvdss", np.nan) if t.get("tvdss") is not None else np.nan)
    logs = [cat("well", L["well"], names), num("md", np.concatenate(L["md"]), "m"),
            num("tvdss", np.concatenate(L["tvdss"]), "m"), cat("zone", L["zone"], zones)]
    logs += [num(c, np.concatenate(L[c]), cunits.get(c)) for c in curves]
    out = [Dataset(f"{tag}_wells", f"{label}: wells", hdr, f"Well header of {s.get('path')}", source="logatlas"),
           Dataset(f"{tag}_logs", f"{label}: logs", logs, f"All samples of {len(curves)} curves", source="logatlas")]
    if T["well"]:
        out.append(Dataset(f"{tag}_tops", f"{label}: tops", [
            cat("well", T["well"], names), cat("surface", T["surface"]), num("md", T["md"], "m"), num("tvdss", T["tvdss"], "m"),
        ], "Formation tops", source="logatlas"))
    return out
