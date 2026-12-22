"""Visualizations and data from the sibling apps (Python host).

DashAtlas does not run the other apps' interfaces. It reads their data and offers their
visualizations as dashboard tiles drawn by its own plot library, so they link (marking,
filters), follow the dashboard's colour theme, resize like any tile and can be edited by the
assistant:

* ``source_open`` reads a SimAtlas store or a LogAtlas project into dashboard datasets
  (field / well summary vectors and top-layer cells; well header, logs and tops);
* ``source_visuals`` opens a source (once) and lists its ready-made visuals: a plot type with
  its binding on those datasets (property map, field rates by run, log tracks ...). Adding one
  is adding a plot widget; the dashboard records the source so it reopens with it.

The same contract is how a host's sub-apps contribute (docs/INTEGRATION.md): datasets plus a
list of visual specs; nothing of a sub-app's UI is loaded.
"""

from __future__ import annotations

import importlib
import threading
from pathlib import Path

import numpy as np

from ..store import Dataset, StoreError, cat, date, num, slug
from .core import ApiError, endpoint
from .endpoints_data import SOURCE_APPS

_APPS = {m for m, *_ in SOURCE_APPS}
_LOCK = threading.Lock()


def _require_app(app: str):
    if app not in _APPS:
        raise ApiError(f"the app {app!r} is not connected here; connected: {', '.join(sorted(_APPS))}")
    try:
        return importlib.import_module(app)
    except ImportError as exc:
        raise ApiError(f"{app} is not installed in this Python environment") from exc


def ensure_source(api, app: str, sample: str | None = None, path: str | None = None) -> list[dict]:
    """Open a source once per process; later calls return the metas of its datasets."""
    _require_app(app)
    if not sample and not path:
        raise ApiError("give a sample id or a path")
    key = f"{app}|{sample or ''}|{path or ''}"
    with _LOCK:
        known = api.state.setdefault("sources", {})
        ids = known.get(key)
        if ids and all(_has(api, i) for i in ids):
            return [api.catalog.get(i).meta() for i in ids]
        try:
            made = _simatlas(sample, path) if app == "simatlas" else _logatlas(sample, path)
        except (StoreError, KeyError, OSError) as exc:
            raise ApiError(f"{app}: {exc}") from exc
        for ds in made:
            api.catalog.add(ds)
        known[key] = [ds.id for ds in made]
    api.invalidate()
    return [ds.meta() for ds in made]


def _has(api, id: str) -> bool:
    try:
        api.catalog.get(id)
        return True
    except StoreError:
        return False


@endpoint(mutates=True)
def source_open(api, app: str, sample: str | None = None, path: str | None = None):
    """Add datasets from a SimAtlas store or a LogAtlas project (a sample id or a path)."""
    return ensure_source(api, app, sample, path)


@endpoint(mutates=True)
def source_visuals(api, app: str, sample: str | None = None, path: str | None = None):
    """Open a source (once) and list its ready-made visuals as plot specs on its datasets."""
    metas = ensure_source(api, app, sample, path)
    vis = _sim_visuals(metas) if app == "simatlas" else _log_visuals(metas)
    src = {"app": app, **({"sample": sample} if sample else {}), **({"path": path} if path else {})}
    return {"source": src, "datasets": [m["id"] for m in metas], "visuals": vis}


# ----------------------------------------------------- the sub-app contract, for another host
# The C# engine starts `python -m dashatlas --stdio` and asks these three (ProcessSource.PythonApps), so
# LogAtlas and SimAtlas projects open in the Windows host like any sub-app of its own.
@endpoint
def dash_info(api, app: str):
    """{id, name, description, samples: [{id, name}]} of one app."""
    _require_app(app)
    return api.invoke("source_apps", app=app)[0]


@endpoint(mutates=True)
def dash_manifest(api, app: str, sample: str | None = None, path: str | None = None):
    """{datasets: [meta], visuals: [spec]} of a project: no values."""
    metas = ensure_source(api, app, sample, path)
    return {"datasets": metas, "visuals": source_visuals(api, app, sample, path)["visuals"]}


@endpoint
def dash_columns(api, app: str, dataset: str, columns: list, sample: str | None = None, path: str | None = None):
    """{rows, columns: {name: $nd}}. Opens the project again when this process has been restarted."""
    ensure_source(api, app, sample, path)
    return api.invoke("dataset_columns", id=dataset, columns=columns)


# ------------------------------------------------------------------ visuals
def _cols(meta: dict | None) -> dict:
    return {c["name"]: c for c in (meta or {}).get("columns", [])}


def _pick(cols: dict, *names: str) -> str | None:
    low = {n.lower(): n for n in cols}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def _V(id, name, plot, dataset, bind, opts=None, dataset2=None, bind2=None, w=8, h=10, where=None):
    v = {"id": id, "name": name, "plot": plot, "dataset": dataset, "bind": {k: x for k, x in bind.items() if x}, "w": w, "h": h}
    if opts:
        v["opts"] = opts
    if where:
        v["where"] = where
    if dataset2:
        v["dataset2"], v["bind2"] = dataset2, bind2 or {}
    return v


def _sim_visuals(metas: list[dict]) -> list[dict]:
    by = {m["id"].rsplit("_", 1)[-1]: m for m in metas}
    out = []
    cells, field, wells = by.get("cells"), by.get("field"), by.get("wells")
    if cells:
        c = _cols(cells)
        for prop, label in (("SOIL_last", "Oil saturation, last step"), ("PRESSURE_last", "Pressure, last step"),
                            ("PORO", "Porosity"), ("PERMX", "Permeability")):
            if prop in c:
                out.append(_V(f"map_{prop.lower()}", f"{label} map", "map", cells["id"], {"x": "x", "y": "y", "color": prop}, w=8, h=12))
        if "SOIL_first" in c and "SOIL_last" in c:
            out.append(_V("soil_drop", "Oil saturation first vs last", "scatter", cells["id"], {"x": "SOIL_first", "y": "SOIL_last", "color": "PORO" if "PORO" in c else None}))
        if "depth" in c:
            out.append(_V("cells_3d", "Top layer in 3D", "scatter3d", cells["id"], {"x": "x", "y": "y", "z": "depth", "color": _pick(c, "SOIL_last", "PORO") or "depth"}, w=10, h=12))
        if "PORO" in c and "PERMX" in c:
            out.append(_V("poroperm", "Porosity vs permeability", "scatter", cells["id"], {"x": "PORO", "y": "PERMX"}, {"logy": True}))
    if field:
        c = _cols(field)
        for vec, label in (("FOPR", "Field oil rate"), ("FWCT", "Field water cut"), ("FPR", "Field pressure"), ("FOPT", "Field cumulative oil"),
                           ("FGOR", "Field gas-oil ratio")):
            if vec in c:
                out.append(_V(f"field_{vec.lower()}", f"{label} by run", "line", field["id"], {"x": "date", "y": [vec], "series": "run"}, w=12, h=8))
        if "FOPT" in c:
            out.append(_V("fopt_spread", "Cumulative oil range over runs", "fan", field["id"], {"x": "date", "y": "FOPT", "realization": "run"}, w=12, h=9))
    if wells:
        c = _cols(wells)
        # per-well visuals of a multi-run store show one run (the tile's own filter); summing runs would mix them
        runs = (c.get("run") or {}).get("labels") or []
        run1 = [{"col": "run", "kind": "set", "values": [runs[0]]}] if len(runs) > 1 else []
        # oil views: producers only (injectors would take colour slots with flat zero lines)
        prod = [{"col": "type", "kind": "set", "values": ["producer"]}] if "injector" in ((c.get("type") or {}).get("labels") or []) else []
        one = {"where": run1 + prod} if run1 or prod else {}
        tag = f" · {runs[0]}" if run1 else ""
        if "WOPR" in c:
            out.append(_V("well_wopr", "Well oil rates" + tag, "line", wells["id"], {"x": "date", "y": ["WOPR"], "series": "well"}, w=12, h=9, **one))
            out.append(_V("well_decline", "Well decline" + tag, "decline", wells["id"], {"time": "date", "rate": "WOPR", "well": "well"}, {"scope": "all"}, **one))
        if "WOPT" in c and "WOPR" in c:
            out.append(_V("well_ratecum", "Rate vs cumulative" + tag, "ratecum", wells["id"], {"cum": "WOPT", "rate": "WOPR", "series": "well"}, **one))
        if "WOPT" in c and "WWCT" in c:
            out.append(_V("well_wctcum", "Water cut vs cumulative" + tag, "wctcum", wells["id"], {"x": "WOPT", "y": ["WWCT"], "series": "well"}, **one))
        if "WBHP" in c:
            out.append(_V("well_bhp", "Bottom-hole pressure" + tag, "line", wells["id"], {"x": "date", "y": ["WBHP"], "series": "well"}, w=12, h=8,
                          **({"where": run1} if run1 else {})))
    return out


def _log_visuals(metas: list[dict]) -> list[dict]:
    by = {m["id"].rsplit("_", 1)[-1]: m for m in metas}
    out = []
    wells, logs, tops = by.get("wells"), by.get("logs"), by.get("tops")
    if wells:
        out.append(_V("well_map", "Well map", "map", wells["id"], {"x": "x", "y": "y", "label": "well"}, w=8, h=12))
    if logs:
        c = _cols(logs)
        gr = _pick(c, "GR", "GR_EDTC", "SGR")
        rhob = _pick(c, "RHOB", "RHOZ", "DEN")
        nphi = _pick(c, "NPHI", "TNPH", "PHIN")
        rt = _pick(c, "RT", "RDEP", "RD", "ILD", "RLLD")
        phi = _pick(c, "PHIE", "PHIT", "PHIF", "PORO")
        sw = _pick(c, "SW", "SWE", "SWT")
        perm = _pick(c, "PERM", "KLOGH", "KLOG", "PERMX")
        vsh = _pick(c, "VSH", "VCL", "VSHALE")
        cont = [n for n, m in c.items() if m.get("kind") == "num" and n not in ("md", "tvdss")]
        tracks = [x for x in (gr, rhob, nphi, rt, phi, sw, perm, vsh) if x][:6] or cont[:6]
        t2 = {"well": "well", "name": "surface", "depth": "md"}
        out.append(_V("log_tracks", "Log tracks", "logtrack", logs["id"], {"depth": "md", "tracks": tracks, "well": "well"},
                      dataset2=tops["id"] if tops else None, bind2=t2 if tops else None, w=8, h=18))
        if gr or tracks:
            out.append(_V("correlation", "Well correlation", "correlation", logs["id"], {"well": "well", "depth": "tvdss", "curve": gr or tracks[0]}, {"max": 5},
                          dataset2=tops["id"] if tops else None, bind2={"well": "well", "name": "surface", "depth": "tvdss"} if tops else None, w=16, h=14))
        if nphi and rhob:
            out.append(_V("ndx", "Neutron-density", "ndx", logs["id"], {"nphi": nphi, "rhob": rhob, "color": "zone"}))
        if rt and phi:
            out.append(_V("pickett", "Pickett", "pickett", logs["id"], {"rt": rt, "phi": phi, "color": sw or "zone"}))
        if phi and perm:
            out.append(_V("poroperm", "Porosity-permeability", "poroperm", logs["id"], {"phi": phi, "perm": perm, "color": "zone"}))
        if phi:
            out.append(_V("phi_hist", f"{phi} by zone", "histogram", logs["id"], {"value": phi, "color": "zone"}))
            out.append(_V("phi_box", f"{phi} per well", "box", logs["id"], {"value": phi, "category": "well"}))
        if phi and sw:
            out.append(_V("buckles", "Buckles", "buckles", logs["id"], {"phi": phi, "sw": sw, "color": "zone"}))
    return out


_UNITS = {"SM3/DAY": "Sm3/d", "SM3": "Sm3", "RM3/DAY": "Rm3/d", "RM3": "Rm3", "SM3/SM3": "Sm3/Sm3", "BARSA": "bar", "BARS": "bar",
          "STB/DAY": "stb/d", "STB": "stb", "RB/DAY": "rb/d", "MSCF/DAY": "Mscf/d", "MSCF": "Mscf", "MSCF/STB": "Mscf/stb",
          "STB/STB": "stb/stb", "PSIA": "psi", "SM3/DAY/BARS": "Sm3/d/bar"}


def _unit(u: str | None) -> str | None:
    """a simulator's unit the way people write it (SM3/DAY -> Sm3/d)"""
    return _UNITS.get((u or "").strip().upper(), u) or None


def _simatlas(sample: str | None, path: str | None) -> list[Dataset]:
    from simatlas import samples, store
    from simatlas.analysis.summary import label as vector_label

    def title(kw: str) -> str | None:
        t = vector_label(kw)
        return None if t == kw else t.replace("Cum. ", "Cumulative ")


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
        for k, u in r.units.items():  # per-well vectors: WOPR:P001 gives WOPR its unit
            units.setdefault(k.split(":", 1)[0], u)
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
                cols.append(num(n, v, _unit(units.get(n)), title=title(n)))
        out.append(Dataset(f"{tag}_field", f"{label}: field vectors", cols, f"Field summary vectors of every run in {p}",
                           source="simatlas", case="run"))
    if wells["date"]:
        nrow = sum(len(a) for a in wells["date"])
        cols = [cat("run", wells["run"], run_ids), cat("well", wells["well"]), date("date", np.concatenate(wells["date"]))]
        full = {}
        for k, parts in wvec.items():
            v = np.concatenate(parts)
            if v.size == nrow:
                cols.append(num(k, v, _unit(units.get(k)), title=title(k)))
                full[k] = v
        # producer / injector per well (over every run): oil-rate views leave the injectors out
        names = np.asarray(wells["well"])
        kind = {}
        for w in dict.fromkeys(wells["well"]):
            m = names == w
            prod = any(np.nanmax(full[k][m], initial=0) > 0 for k in ("WOPR", "WGPR", "WLPR", "WWPR") if k in full)
            inj = any(np.nanmax(full[k][m], initial=0) > 0 for k in ("WWIR", "WGIR") if k in full)
            kind[w] = "producer" if prod or not inj else "injector"
        cols.insert(2, cat("type", [kind[w] for w in wells["well"]], ["producer", "injector"]))
        out.append(Dataset(f"{tag}_wells", f"{label}: well vectors", cols, f"Well summary vectors of every run in {p}",
                           source="simatlas", case="run"))
    g = pr.grid
    i, j, k = g.ijk()
    top = k == k.min()
    xyz = np.asarray(g.centres)[top]
    cols = [num("i", i[top] + 1), num("j", j[top] + 1), num("x", xyz[:, 0], "m", precise=True),
            num("y", xyz[:, 1], "m", precise=True), num("depth", xyz[:, 2], "m")]
    for s, t in (("PORO", "Porosity"), ("PERMX", "Permeability X"), ("NTG", "N/G")):
        if s in pr.static_names():
            cols.append(num(s, np.asarray(pr.static(s))[top], title=t))
    base = pr.run()
    for d, t in (("PRESSURE", "Pressure"), ("SOIL", "Oil saturation"), ("SWAT", "Water saturation")):
        if d in base.dynamic_names():
            cols.append(num(f"{d}_first", np.asarray(base.dynamic(d, 0))[top], title=f"{t}, first step"))
            cols.append(num(f"{d}_last", np.asarray(base.dynamic(d, -1))[top], title=f"{t}, last step"))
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
