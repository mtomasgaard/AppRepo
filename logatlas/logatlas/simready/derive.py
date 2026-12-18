"""A small, safe property calculator for the steps between a populated geogrid
and a simulation property set.

There is no expression language and nothing is evaluated: each operation is a
named, documented recipe with validated parameters.

``linear``     ``out = clip(scale * source + offset, min, max)`` - copy, rescale, clip.
``poroperm``   ``log10 K = a + b * porosity`` with coefficients per rock type
               (all cells, grid zone, or the codes of a discrete property);
               K = 0 where porosity <= 0. A deterministic transform: it carries
               no scatter, so it understates permeability heterogeneity compared
               with a modelled (simulated) permeability.
``kvkh``       ``PERMZ = Kv/Kh x horizontal permeability`` with one ratio, or a
               ratio per zone / per code of a discrete property (facies).
``lookup``     a value per zone or per code of a discrete property (N/G by
               facies, a rock-type number by facies...).
``cutoff``     1 where every condition ``min <= property <= max`` holds, else 0:
               a net flag, or with ``minPoreVolume`` an ACTNUM-style mask that
               also drops cells whose pore volume is below the limit (MINPV).
``regions``    an integer region array from grid zones, the fluid-contact
               regions (EQLNUM), the saturation model's rock types (SATNUM), K
               ranges / IJK boxes, map polygons, or the cross of two discrete
               properties (zone x segment for FIPNUM).

Every result is returned with a ``meta`` record of the recipe so the property
can be reproduced.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from ..grid.model import GridError, GridModel
from .geometry import bulk_volumes, column_centres, points_in_polygon

OPERATIONS = ("linear", "poroperm", "kvkh", "lookup", "cutoff", "regions")
GROUPINGS = ("all", "zone", "property")


def _num(v: Any, what: str, default: float | None = None) -> float | None:
    if v is None or v == "":
        return default
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise GridError(f"{what} must be a number.") from None
    if not np.isfinite(f):
        raise GridError(f"{what} must be finite.")
    return f


def _continuous(grid: GridModel, name: Any, what: str) -> np.ndarray:
    if not name:
        raise GridError(f"Choose the {what} property.")
    p = grid.prop(str(name))
    if p.discrete:
        raise GridError(f"{p.name} is a discrete property; the {what} must be continuous.")
    return p.values


def group_index(grid: GridModel, by: str, prop_name: str | None) -> tuple[np.ndarray, dict[Any, int], dict[int, str]]:
    """Group number per cell (-1 = none) for a per-zone / per-code table.

    Returns ``(index, key_to_group, labels)`` where the keys are zone names
    (``by = "zone"``) or integer codes (``by = "property"``).
    """
    if by not in GROUPINGS:
        raise GridError(f"'by' must be one of {', '.join(GROUPINGS)}.")
    if by == "all":
        return np.zeros(grid.dims, dtype=np.int32), {}, {0: "All"}
    if by == "zone":
        if not grid.zones:
            raise GridError("The grid has no zone mapping; use by = 'all' or a discrete property.")
        idx = np.broadcast_to(grid.layer_zone[None, None, :], grid.dims).astype(np.int32)
        return idx, {z.name: i for i, z in enumerate(grid.zones)}, {i: z.name for i, z in enumerate(grid.zones)}
    if not prop_name:
        raise GridError("Choose the discrete property that defines the groups.")
    p = grid.prop(prop_name)
    if not p.discrete:
        raise GridError(f"{p.name} is not a discrete property.")
    v = p.values
    present = np.unique(v[np.isfinite(v)]).astype(np.int64)
    idx = np.full(grid.dims, -1, dtype=np.int32)
    for gi, code in enumerate(present):
        idx[v == code] = gi
    return idx, {int(c): gi for gi, c in enumerate(present)}, {gi: p.codes.get(int(c)) or str(int(c)) for gi, c in enumerate(present)}


def _table(grid: GridModel, params: dict, fields: tuple[str, ...], what: str) -> tuple[np.ndarray, list[np.ndarray], dict]:
    """Per-cell values of ``fields`` from ``{by, property, table: [{key, <fields>}], default: {<fields>}}``.

    Cells whose group has no row use ``default``; without a default they are NaN.
    """
    by = params.get("by") or "all"
    idx, key_to_group, labels = group_index(grid, by, params.get("property"))
    n_groups = max(labels) + 1 if labels else 0
    default = params.get("default") or {}
    luts = []
    for f in fields:
        d = _num(default.get(f) if isinstance(default, dict) else default, f"{what} default {f}")
        luts.append(np.full(n_groups + 1, np.nan if d is None else d))  # last entry: cells without a group
    rows = params.get("table") or []
    if by == "all":
        if rows:
            for fi, f in enumerate(fields):
                luts[fi][0] = _num(rows[0].get(f), f"{what} {f}")
    else:
        for row in rows:
            key = row.get("key")
            if by == "property":
                try:
                    key = int(key)
                except (TypeError, ValueError):
                    raise GridError(f"{what}: table keys must be integer codes.") from None
            if key not in key_to_group:
                continue  # a code / zone that does not occur in this grid
            for fi, f in enumerate(fields):
                v = _num(row.get(f), f"{what} {f} for {key}")
                if v is not None:
                    luts[fi][key_to_group[key]] = v
    out = [lut[idx] for lut in luts]  # idx -1 picks the trailing "no group" entry
    return idx, out, {"by": by, "property": params.get("property"), "table": rows, "default": default}


def _clip(values: np.ndarray, params: dict) -> np.ndarray:
    lo, hi = _num(params.get("min"), "min"), _num(params.get("max"), "max")
    if lo is not None or hi is not None:
        values = np.clip(values, lo, hi)
    return values


# --------------------------------------------------------------- operations
def op_linear(grid: GridModel, params: dict) -> dict:
    src = _continuous(grid, params.get("source"), "source")
    scale = _num(params.get("scale"), "scale", 1.0)
    offset = _num(params.get("offset"), "offset", 0.0)
    return {"values": _clip(scale * src + offset, params), "discrete": False, "codes": {},
            "meta": {"source": params.get("source"), "scale": scale, "offset": offset,
                     "min": params.get("min"), "max": params.get("max")}}


def op_poroperm(grid: GridModel, params: dict) -> dict:
    phi = _continuous(grid, params.get("porosity"), "porosity").astype(np.float64)
    _, (a, b), meta = _table(grid, params, ("a", "b"), "poroperm")
    with np.errstate(over="ignore", invalid="ignore"):
        k = np.power(10.0, a + b * phi)
    k = np.where(phi > 0, k, 0.0)
    k = np.where(np.isfinite(phi), k, np.nan)
    return {"values": _clip(k, params), "discrete": False, "codes": {},
            "meta": {"porosity": params.get("porosity"), "equation": "log10(K[mD]) = a + b * porosity", **meta,
                     "min": params.get("min"), "max": params.get("max")}}


def op_kvkh(grid: GridModel, params: dict) -> dict:
    kh = _continuous(grid, params.get("permeability"), "horizontal permeability").astype(np.float64)
    if params.get("ratio") is not None and not params.get("table"):
        params = {**params, "by": "all", "table": [{"ratio": params["ratio"]}]}
    _, (ratio,), meta = _table(grid, params, ("ratio",), "kvkh")
    if np.nanmin(ratio, initial=0.0) < 0:
        raise GridError("Kv/Kh cannot be negative.")
    return {"values": kh * ratio, "discrete": False, "codes": {},
            "meta": {"permeability": params.get("permeability"), "equation": "PERMZ = (Kv/Kh) * PERMX", **meta}}


def op_lookup(grid: GridModel, params: dict) -> dict:
    if (params.get("by") or "all") == "all" and params.get("value") is not None:
        params = {**params, "table": [{"value": params["value"]}]}
    _, (value,), meta = _table(grid, params, ("value",), "lookup")
    discrete = bool(params.get("discrete"))
    if discrete:
        value = np.where(np.isfinite(value), np.round(value), np.nan)
    return {"values": _clip(value, params), "discrete": discrete, "codes": {}, "meta": meta}


def op_cutoff(grid: GridModel, params: dict) -> dict:
    keep = np.ones(grid.dims, dtype=bool)
    conditions = []
    for c in params.get("conditions") or []:
        v = grid.prop(str(c.get("property") or "")).values
        lo, hi = _num(c.get("min"), "condition min"), _num(c.get("max"), "condition max")
        ok = np.isfinite(v)
        if lo is not None:
            ok &= v >= lo
        if hi is not None:
            ok &= v <= hi
        keep &= ok
        conditions.append({"property": c.get("property"), "min": lo, "max": hi})
    minpv = _num(params.get("minPoreVolume"), "minPoreVolume")
    meta: dict = {"conditions": conditions, "minPoreVolume": minpv}
    if minpv is not None:
        phi = _continuous(grid, params.get("porosity"), "porosity")
        ntg = params.get("ntg")
        net = 1.0 if ntg is None else (_continuous(grid, ntg, "N/G") if isinstance(ntg, str) else _num(ntg, "ntg"))
        pv = bulk_volumes(grid) * net * phi
        keep &= np.isfinite(pv) & (pv >= minpv)
        meta.update(porosity=params.get("porosity"), ntg=ntg)
    if not conditions and minpv is None:
        raise GridError("A cutoff needs at least one condition or a minimum pore volume.")
    names = params.get("names") or ["Out", "In"]
    return {"values": keep.astype(np.float32), "discrete": True, "codes": {0: str(names[0]), 1: str(names[1])}, "meta": meta}


def _k_slice(grid: GridModel, rng: Any, axis: int) -> slice:
    lo, hi = (grid.k_range(k_range=rng) if axis == 2 else grid.index_range(axis, rng)) if rng is not None else (0, grid.dims[axis])
    return slice(lo, hi)


def op_regions(grid: GridModel, params: dict, contacts=None, saturation_model=None) -> dict:
    source = params.get("source") or "zones"
    default = int(_num(params.get("default"), "default", 1.0))
    values = np.full(grid.dims, default, dtype=np.int32)
    codes: dict[int, str] = {}
    meta: dict = {"source": source}
    if source == "zones":
        if not grid.zones:
            raise GridError("The grid has no zone mapping to make regions from.")
        values[:] = 0
        for i, z in enumerate(grid.zones, start=1):
            values[:, :, z.k0 : z.k1] = i
            codes[i] = z.name
        if (values == 0).any():
            extra = len(grid.zones) + 1
            values[values == 0] = extra
            codes[extra] = "Unzoned"
    elif source == "contactRegions":
        if contacts is None:
            raise GridError("No fluid contacts are defined.")
        values = contacts.cell_regions(grid).astype(np.int32) + 1
        codes = {i + 1: r.name for i, r in enumerate(contacts.resolved())}
    elif source == "rockTypes":
        if saturation_model is None:
            raise GridError("No saturation-height model is saved; fit and save one first.")
        from ..saturation.gridapply import cell_rock_codes, rock_property

        perm = grid.prop(params["permeability"]).values if params.get("permeability") else None
        full = (slice(0, grid.dims[0]), slice(0, grid.dims[1]), slice(0, grid.dims[2]))
        rock = cell_rock_codes(grid, saturation_model, perm, full, rock_property(grid, saturation_model, params.get("property")))
        labels: dict[int, str] = {}
        for g in saturation_model.groups:
            labels.setdefault(g.code, g.label.split(" (")[0] if saturation_model.split_by_fluid else g.label)
        order = sorted(labels)
        values = np.full(grid.dims, len(order) + 1, dtype=np.int32)
        for i, code in enumerate(order, start=1):
            values[rock == code] = i
            codes[i] = labels[code]
        if ((values == len(order) + 1) & grid.active).any():
            codes[len(order) + 1] = "No function"
        meta["rockType"] = saturation_model.rock_typing.to_dict()
    elif source == "boxes":
        for b in params.get("boxes") or []:
            code = int(_num(b.get("code"), "box code"))
            si, sj, sk = _k_slice(grid, b.get("i"), 0), _k_slice(grid, b.get("j"), 1), _k_slice(grid, b.get("k"), 2)
            values[si, sj, sk] = code
            codes[code] = str(b.get("name") or code)
        meta["boxes"] = params.get("boxes")
    elif source == "polygons":
        cx, cy = column_centres(grid)
        for p in params.get("polygons") or []:
            code = int(_num(p.get("code"), "polygon code"))
            try:
                inside = points_in_polygon(cx, cy, np.asarray(p.get("polygon"), dtype=float))
            except ValueError as exc:
                raise GridError(str(exc)) from exc
            sk = _k_slice(grid, p.get("k"), 2)
            layer = np.zeros(grid.dims[2], dtype=bool)
            layer[sk] = True
            values[inside[:, :, None] & layer[None, None, :]] = code
            codes[code] = str(p.get("name") or code)
        meta["polygons"] = params.get("polygons")
    elif source == "cross":
        a, b = grid.prop(str(params.get("a") or "")), grid.prop(str(params.get("b") or ""))
        if not (a.discrete and b.discrete):
            raise GridError("Crossing needs two discrete properties.")
        va, vb = a.values, b.values
        ok = np.isfinite(va) & np.isfinite(vb)
        pairs = np.unique(np.stack([va[ok], vb[ok]], axis=1).astype(np.int64), axis=0)
        values = np.zeros(grid.dims, dtype=np.int32)
        for i, (ca, cb) in enumerate(pairs, start=1):
            values[(va == ca) & (vb == cb)] = i
            codes[i] = f"{a.codes.get(int(ca)) or int(ca)} / {b.codes.get(int(cb)) or int(cb)}"
        meta.update(a=a.name, b=b.name)
    else:
        raise GridError("regions source must be one of zones, contactRegions, rockTypes, boxes, polygons, cross.")
    if source in ("boxes", "polygons"):
        codes.setdefault(default, str(params.get("defaultName") or default))
    return {"values": values.astype(np.float32), "discrete": True, "codes": codes, "meta": meta}


def derive(grid: GridModel, op: str, params: dict | None, contacts=None, saturation_model=None) -> dict:
    """Run one calculator operation. Returns ``{values, discrete, codes, meta}``."""
    params = dict(params or {})
    if op not in OPERATIONS:
        raise GridError(f"Unknown operation {op!r}; use one of {', '.join(OPERATIONS)}.")
    if op == "regions":
        res = op_regions(grid, params, contacts, saturation_model)
    else:
        res = {"linear": op_linear, "poroperm": op_poroperm, "kvkh": op_kvkh, "lookup": op_lookup, "cutoff": op_cutoff}[op](grid, params)
    res["meta"] = {"method": "derived", "operation": op, **res["meta"]}
    return res


# -------------------------------------------------------- log-based helpers
POROPERM_MIN_R2 = 0.3  # below this r2 a per-group transform is not used (pooled fit instead)


def poroperm_from_logs(project, porosity_curve: str, perm_curve: str, flt, by: str = "all", curve: str | None = None,
                       method: str = "linear", min_samples: int = 10, min_r2: float = POROPERM_MIN_R2) -> dict:
    """Porosity-permeability transforms ``log10 K = a + b phi`` from the logs, one per group.

    ``by``: ``"all"``, ``"zone"`` (keys are zone names) or ``"curve"`` (keys are
    the codes of the discrete log ``curve``, e.g. facies).

    ``method``:

    * ``"linear"`` (default) - ordinary least squares of log10 K on porosity.
      The transform is used to *predict* permeability from a modelled
      porosity, and OLS is the unbiased estimate of E[log K | phi]. Its slope
      is ``r sy / sx``: with a weak correlation it flattens toward the mean
      log K, which is the right prediction when porosity says little.
    * ``"rma"`` - reduced major axis, slope ``sign(r) sy / sx`` whatever |r|
      is. It reproduces the spread of log K, but it is not a predictor: with
      a weak correlation its magnitude is arbitrary and its sign is decided by
      noise.

    Guard against meaningless correlations (threshold ``min_r2``, default 0.3):

    * an OLS fit with ``r2 < min_r2`` and a positive slope is kept, with a
      note: it predicts close to the group's mean log K, which is what the
      data support (borrowing the steeper pooled slope would invent a
      within-group trend the group does not show);
    * an RMA fit with ``r2 < min_r2`` is not used (its slope is arbitrary
      there): the group's own OLS fit replaces it (``fallback = "ols"``) when
      that has a positive slope;
    * a fit whose slope is not positive (permeability falling with porosity)
      is never used: the group carries the pooled fit over all samples
      instead (``fallback = "pooled"``).

    The group's own coefficients stay visible as ``fitA`` / ``fitB``. When
    the pooled fit fails the guard too, ``default`` is None, those rows have
    no coefficients (``fallback = "none"``) and ``warnings`` asks for
    coefficients to be entered.
    Samples are weighted by the filter's weighting.
    """
    from ..analysis.stats import fit_line

    curves = [porosity_curve, perm_curve] + ([curve] if by == "curve" and curve else [])
    s = project.samples(curves, flt, dropna="any")
    phi = s[porosity_curve].to_numpy(dtype=float)
    k = s[perm_curve].to_numpy(dtype=float)
    ok = (phi > 0) & (k > 0)
    w = s["W"].to_numpy(dtype=float)
    if by == "zone":
        key = s["ZONE"].to_numpy()
        names = project.zone_names()
    elif by == "curve":
        key = np.round(s[curve].to_numpy(dtype=float)).astype(np.int64)
        names = {int(c): str(n) for c, n in project.curves[curve].codes.items()}
    else:
        key = np.zeros(len(s), dtype=np.int64)
        names = {0: "All"}
    mode = "rma" if method == "rma" else "linear"

    def meaningful(f) -> tuple[bool, str]:
        """(usable, note). An OLS fit with a weak correlation is usable with a note; see the docstring."""
        if f is None or not np.isfinite(f["slope"]):
            return False, "too few samples or no spread"
        if f["slope"] <= 0:
            return False, f"permeability does not increase with porosity (slope {f['slope']:.3g})"
        if f["r2"] < min_r2:
            weak = f"weak correlation (r2 = {f['r2']:.2f} < {min_r2:g})"
            if mode == "rma":
                return False, weak + ", where the RMA slope is arbitrary"
            return True, weak + ": the transform stays close to the mean log K of the group"
        return True, ""

    f_all = fit_line(phi[ok], np.log10(k[ok]), w[ok], mode) if ok.sum() >= 3 else None
    pooled_ok, pooled_why = meaningful(f_all)
    warnings = []
    if pooled_ok and pooled_why:
        warnings.append(f"Pooled transform: {pooled_why}.")
    if not pooled_ok:
        warnings.append(f"The pooled transform over all samples is not meaningful ({pooled_why}); enter the "
                        "coefficients by hand, or use a modelled permeability instead of a transform.")
    rows = []
    for code in sorted(set(int(c) for c in np.unique(key[ok]))):
        m = ok & (key == code)
        if by == "zone" and code < 0:
            continue
        f = fit_line(phi[m], np.log10(k[m]), w[m], mode) if m.sum() >= min_samples else None
        good, why = meaningful(f)
        if f is None:
            why = f"fewer than {min_samples} samples"
        row = {
            "key": names.get(code, str(code)) if by == "zone" else code,
            "label": names.get(code, str(code)),
            "n": int(m.sum()),
            "a": f["intercept"] if good else None,
            "b": f["slope"] if good else None,
            "r2": f["r2"] if f is not None and np.isfinite(f["r2"]) else None,
            "fitA": f["intercept"] if f is not None and np.isfinite(f["slope"]) else None,
            "fitB": f["slope"] if f is not None and np.isfinite(f["slope"]) else None,
            "fallback": None,
            "note": why if good else "",
        }
        if not good and mode == "rma" and f is not None and np.isfinite(f["slope"]) and f["slope"] > 0:
            ols = fit_line(phi[m], np.log10(k[m]), w[m], "linear")
            row.update(a=ols["intercept"], b=ols["slope"], fallback="ols",
                       note=f"{why}: the group's least-squares (OLS) transform is used")
        elif not good:
            if pooled_ok:
                row.update(a=f_all["intercept"], b=f_all["slope"], fallback="pooled",
                           note=f"{why}: the pooled transform is used")
            else:
                row.update(fallback="none", note=f"{why}: no usable transform, enter coefficients")
        rows.append(row)
    return {
        "porosityCurve": porosity_curve, "permeabilityCurve": perm_curve, "by": by, "curve": curve, "method": mode,
        "minR2": float(min_r2),
        "n": int(ok.sum()),
        "table": rows,
        "default": {"a": f_all["intercept"], "b": f_all["slope"], "r2": f_all["r2"]} if pooled_ok else None,
        "pooled": ({"a": f_all["intercept"], "b": f_all["slope"], "r2": f_all["r2"]}
                   if f_all is not None and np.isfinite(f_all["slope"]) else None),
        "warnings": warnings,
    }
