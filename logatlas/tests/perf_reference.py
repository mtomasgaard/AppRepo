"""Reference implementations of code replaced for speed (docs/performance.md): the old
versions, kept verbatim, so tests can show the new code gives the same results."""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd

from logatlas.analysis.zones import _STATUS_PRIORITY, GEOMETRY_COLUMNS
from logatlas.marking import Rows

try:  # grid support is optional
    from logatlas.grid.model import GridModel
    from logatlas.grid.wells import Blocked, _aggregate, _grid_zone_codes, _zone_agreement, averaging_methods, locate
except ImportError:  # pragma: no cover
    pass
from logatlas.model import MAX_THICKNESS_INCLINATION, RESERVED_COLUMNS, Filter, Project, path_geometry, sample_thickness


def reference_samples(project: Project, curves=None, flt: Filter | None = None, dropna=None) -> pd.DataFrame:
    """``Project.samples`` as it was before the columnar store (one DataFrame per well, concatenated)."""
    flt = flt or Filter()
    curves = list(dict.fromkeys(curves if curves is not None else project.curves))
    needed = list(dict.fromkeys(curves + flt.extra_columns))
    well_names = [w for w in project.wells if flt.wells is None or w in flt.wells]
    zone_codes = project.zone_codes(flt.zones)
    zone_lookup = {z.name: z.code for z in project.zones}
    frames = []
    for wn in well_names:
        df = project.wells[wn].data
        if df.empty:
            continue
        out = pd.DataFrame({c: df[c].to_numpy() for c in RESERVED_COLUMNS})
        dmd = sample_thickness(out["MD"].to_numpy())
        out["DMD"] = dmd
        if flt.weighting == "tvd":
            incl = df["INCL"].to_numpy(dtype=float) if "INCL" in df.columns else path_geometry(
                out["MD"], out["X"], out["Y"], out["TVDSS"])[0]
            out["W"] = dmd * np.abs(np.cos(np.radians(incl)))
        elif flt.weighting == "equal":
            out["W"] = 1.0
        else:
            out["W"] = dmd
        for c in needed:
            out[c] = df[c].to_numpy(dtype=float, copy=True) if c in df.columns else np.nan
        mask = np.ones(len(out), dtype=bool)
        if flt.apply_exclusions and project.exclusions:
            m = out["MD"].to_numpy()
            for ex in project.exclusions:
                if ex.well != wn:
                    continue
                inside = (m >= ex.md_min) & (m <= ex.md_max)
                if not ex.curves:
                    mask &= ~inside
                else:
                    for c in ex.curves:
                        if c in out.columns and c not in RESERVED_COLUMNS:
                            out.loc[inside, c] = np.nan
        if zone_codes is not None:
            mask &= np.isin(out["ZONE"].to_numpy(), zone_codes)
        if flt.selections:
            rows = Rows(len(out), lambda c, _o=out: _o[c].to_numpy(dtype=float), wn, zone_lookup)
            for sel in flt.selections:
                mask &= sel.passes(rows)
        for cut in flt.cutoffs:
            v = out[cut.curve].to_numpy()
            ok = ~np.isnan(v)
            if cut.min is not None:
                ok &= v >= cut.min
            if cut.max is not None:
                ok &= v <= cut.max
            mask &= ok
        for cname, codes in flt.discrete.items():
            mask &= np.isin(out[cname].to_numpy(), codes)
        if flt.tvdss_range is not None:
            z = out["TVDSS"].to_numpy()
            mask &= (z >= flt.tvdss_range[0]) & (z <= flt.tvdss_range[1])
        if flt.md_range is not None:
            m = out["MD"].to_numpy()
            mask &= (m >= flt.md_range[0]) & (m <= flt.md_range[1])
        out = out.loc[mask]
        if out.empty:
            continue
        out.insert(0, "WELL", wn)
        frames.append(out)
    if not frames:
        columns = ["WELL", *RESERVED_COLUMNS, "DMD", "W", *needed]
        res = pd.DataFrame({c: pd.Series(dtype=float) for c in columns})
        res["WELL"] = pd.Categorical([], categories=list(project.wells))
        return res[["WELL", *RESERVED_COLUMNS, "DMD", "W", *curves]]
    res = pd.concat(frames, ignore_index=True)
    res["WELL"] = pd.Categorical(res["WELL"], categories=list(project.wells))
    res = res[["WELL", *RESERVED_COLUMNS, "DMD", "W", *curves]]
    if dropna and curves:
        res = res.dropna(subset=curves, how=dropna).reset_index(drop=True)
    return res


def _ref_first_crossing(g: pd.DataFrame, boundary: str) -> tuple[float, float, float, float]:
    """(md, tvdss, x, y) of the first crossing of the zone's ``boundary`` ("top"/"base") in MD order."""
    best = None
    for r in g.itertuples():
        for side, md, z, x, y in (
            (r.entry_side, r.top_md, r.entry_tvdss, r.entry_x, r.entry_y),
            (r.exit_side, r.base_md, r.exit_tvdss, r.exit_x, r.exit_y),
        ):
            if side == boundary and (best is None or md < best[0]):
                best = (float(md), float(z), float(x), float(y))
    return best or (np.nan, np.nan, np.nan, np.nan)


def reference_zone_geometry(project: Project, flt: Filter, max_inclination: float = MAX_THICKNESS_INCLINATION) -> pd.DataFrame:
    """Aggregate zone runs to one geometry row per (well, zone)."""
    runs = project._zone_intervals(wells=flt.wells, max_inclination=max_inclination)
    codes = project.zone_codes(flt.zones)
    if codes is not None:
        runs = runs[runs["zone_code"].isin(codes)]
    if runs.empty:
        return pd.DataFrame(columns=GEOMETRY_COLUMNS)
    rows = []
    for (well, code), g in runs.groupby(["well", "zone_code"], sort=False):
        w = g["md_thickness"].to_numpy()
        wsum = w.sum()
        weights = w / wsum if wsum > 0 else np.full(len(g), 1 / len(g))
        first, last = g.iloc[0], g.iloc[-1]
        valid = g[g["thickness_status"] == "ok"]
        full = g[g["crossing"] != "partial"]
        if len(valid) == 1:
            status, rep = "ok", valid.iloc[0]
        elif len(valid) > 1:
            status, rep = "multiple_crossings", valid.iloc[0]
        elif len(full):
            status, rep = "high_angle", full.iloc[0]
        else:
            status = next(s for s in _STATUS_PRIORITY if (g["thickness_status"] == s).any())
            rep = g[g["thickness_status"] == status].sort_values("md_thickness").iloc[-1]
        ok = status == "ok"
        t_md, t_z, t_x, t_y = _ref_first_crossing(g, "top")
        b_md, b_z, b_x, b_y = _ref_first_crossing(g, "base")
        rows.append(
            {
                "well": well,
                "zone": first["zone"],
                "zone_code": int(code),
                # thickness-weighted midpoint of the runs: where this well "sees" the zone
                "x": float(np.dot(weights, g["x"])),
                "y": float(np.dot(weights, g["y"])),
                "top_md": t_md, "top_tvdss": t_z, "top_x": t_x, "top_y": t_y,
                "base_md": b_md, "base_tvdss": b_z, "base_x": b_x, "base_y": b_y,
                "entry_md": float(first["top_md"]),
                "exit_md": float(last["base_md"]),
                "md_thickness": float(wsum),
                "tvd_thickness": float(rep["tvd_thickness"]) if ok else np.nan,
                "n_runs": int(len(g)),
                # the well's data starts inside the zone / ends inside the zone
                "open_top": bool(first["open_top"]),
                "open_base": bool(last["open_base"]),
                "complete": ok,
                "thickness_status": status,
                "offset": float(rep["offset"]),
                "apparent_incl": float(rep["apparent_incl"]),
                "thickness_x": float(rep["x"]) if ok else np.nan,
                "thickness_y": float(rep["y"]) if ok else np.nan,
            }
        )
    return pd.DataFrame(rows, columns=GEOMETRY_COLUMNS)


def reference_filter_intervals(api, filter: dict | None = None, wells: list | None = None, curve: str | None = None):
    """The ``filter_intervals`` endpoint as it was (built on a samples() table)."""
    from logatlas.api.endpoints_quality import _runs

    project = api.require_project()
    flt = Filter.from_dict(filter)
    names = [w for w in project.wells if wells is None or w in wells]
    s = project.samples([curve] if curve else [], flt)
    if curve:
        s = s[s[curve].notna().to_numpy()]
    passing = {name: g["MD"].to_numpy(dtype=float) for name, g in s.groupby("WELL", observed=True)}
    out = []
    n_pass_total = n_total = 0
    for name in names:
        md = project.wells[name].data["MD"].to_numpy(dtype=float) if not project.wells[name].data.empty else np.zeros(0)
        kept = np.isin(md, passing.get(name, np.zeros(0)))
        n_pass_total += int(kept.sum())
        n_total += int(md.size)
        out.append({"name": name, "pass": _runs(md, kept), "nPass": int(kept.sum()), "nTotal": int(md.size),
                    "excluded": [ex.to_dict() for ex in project.exclusions if ex.well == name] if flt.apply_exclusions else []})
    return {"wells": out, "nPass": n_pass_total, "nTotal": n_total}


def reference_unzoned_stretches(project: Project, wells=None) -> list[dict]:
    """``analysis.zones.unzoned_stretches`` as it was (computed per call)."""
    from logatlas.analysis.zones import _unzoned_stretches

    return [d for d in _unzoned_stretches(project) if wells is None or d["well"] in wells]


def reference_locate_rows(model, project, rows):
    """Located per request, as before the per-row memo."""
    from logatlas.grid.wells import locate

    store = project.sample_store()
    return locate(model, store.column("X")[rows], store.column("Y")[rows], store.column("TVDSS")[rows])


def reference_simplify_path(x, y, z, tolerance, keep=None):
    """``io.trajectory.simplify_path`` as it was (RDP run for one tolerance)."""
    n = len(x)
    if n <= 2:
        return np.arange(n)
    pts = np.column_stack([x, y, z]).astype(float)
    mask = np.zeros(n, dtype=bool)
    mask[0] = mask[-1] = True
    if keep is not None:
        mask |= keep
    anchors = np.flatnonzero(mask)
    stack = list(zip(anchors[:-1], anchors[1:]))
    while stack:
        i0, i1 = stack.pop()
        if i1 - i0 < 2:
            continue
        seg = pts[i1] - pts[i0]
        seg_len = np.linalg.norm(seg)
        rel = pts[i0 + 1 : i1] - pts[i0]
        if seg_len == 0:
            d = np.linalg.norm(rel, axis=1)
        else:
            d = np.linalg.norm(np.cross(rel, seg / seg_len), axis=1)
        d = np.nan_to_num(d, nan=0.0)
        j = int(np.argmax(d))
        if d[j] > tolerance:
            k = i0 + 1 + j
            mask[k] = True
            stack.append((i0, k))
            stack.append((k, i1))
    return np.flatnonzero(mask)


def reference_trajectories(api, maxPointsPerWell=None):
    """The ``trajectories`` endpoint as it was (RDP re-run for every tolerance tried)."""
    from logatlas.api.endpoints_project import DEFAULT_MAX_TRAJ_POINTS, _well_path
    from logatlas.encoding import nd

    if maxPointsPerWell is None:
        maxPointsPerWell = DEFAULT_MAX_TRAJ_POINTS
    project = api.require_project()
    out = []
    for w in project.wells.values():
        md, x, y, z, zone = _well_path(project, w)
        if md.size == 0:
            continue
        ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
        md, x, y, z, zone = md[ok], x[ok], y[ok], z[ok], zone[ok]
        change = np.r_[False, zone[1:] != zone[:-1]]
        keep = change | np.r_[change[1:], False]
        tol = 0.5
        idx = reference_simplify_path(x, y, z, tol, keep)
        while maxPointsPerWell and idx.size > maxPointsPerWell and tol < 1e4:
            tol *= 2
            idx = reference_simplify_path(x, y, z, tol, keep)
        if maxPointsPerWell and idx.size > maxPointsPerWell:
            idx = idx[np.unique(np.linspace(0, idx.size - 1, maxPointsPerWell).round().astype(int))]
        out.append({"name": w.name, "md": nd(md[idx], "f4"), "x": nd(x[idx], "f8"), "y": nd(y[idx], "f8"),
                    "tvdss": nd(z[idx], "f4"), "zone": nd(zone[idx], "i2")})
    return {"wells": out}


def reference_locate_all(model, project) -> pd.DataFrame:
    """(Old) Cell of every log sample of every well: ``WELL, MD, I, J, K`` (0-based; -1 outside).

    Location depends only on the well paths and the grid, so it is computed
    once and joined to whatever samples a filter lets through.
    """
    from logatlas.grid.wells import locate

    s = project.samples([], Filter(apply_exclusions=False))
    ijk = reference_locate(model, s["X"].to_numpy(), s["Y"].to_numpy(), s["TVDSS"].to_numpy())
    out = pd.DataFrame({"WELL": s["WELL"].astype(str).to_numpy(), "MD": s["MD"].to_numpy(), "I": ijk[:, 0], "J": ijk[:, 1], "K": ijk[:, 2]})
    return out.drop_duplicates(["WELL", "MD"])


def reference_located_samples(model, project, curves: list[str], flt: Filter, location: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Samples passing ``flt`` (its zone criterion aside) that fall in active cells.

    The filter's zone selection is dropped on purpose: the interval being
    modelled is chosen by grid layers, and the zone log is used by the
    ``zoneMatch`` rule of the scale-up instead. Returns the samples with
    ``I, J, K`` columns and the location statistics.
    """
    s = project.samples(curves, dataclasses.replace(flt, zones=None))
    s["WELL"] = s["WELL"].astype(str)
    s = s.merge(location, on=["WELL", "MD"], how="left")
    s["WELL"] = pd.Categorical(s["WELL"], categories=list(project.wells))
    ijk = s[["I", "J", "K"]].to_numpy(dtype=float)
    inside = np.isfinite(ijk).all(axis=1) & (ijk >= 0).all(axis=1)
    idx = np.where(inside[:, None], ijk, 0).astype(np.int64)
    active = inside & model.active[idx[:, 0], idx[:, 1], idx[:, 2]]
    no_xyz = ~np.isfinite(s[["X", "Y", "TVDSS"]].to_numpy(dtype=float)).all(axis=1)
    stats = {
        "nSamples": int(len(s)),
        "nActive": int(active.sum()),
        "nInactive": int((inside & ~active).sum()),
        "nOutside": int((~inside & ~no_xyz).sum()),
        "nNoCoordinates": int(no_xyz.sum()),
    }
    s = s.loc[active].reset_index(drop=True)
    for c in ("I", "J", "K"):
        s[c] = s[c].astype(np.int64)
    return s, stats


def reference_blocks(project, curve, flt, zone, transform, n_layers, horizontal_step):
    """Pseudo-blocks computed per call, as before they were remembered."""
    from logatlas.analysis.spatial import _compute_blocks

    return _compute_blocks(project, curve, flt, zone, transform, n_layers, horizontal_step)


def reference_block_wells(
    model: GridModel, project: Project, curves: list[str], flt: Filter | None = None,
    methods: dict[str, str] | None = None,
) -> Blocked:
    """(Old) Upscale log ``curves`` into the grid cells the wells penetrate.

    Samples passing ``flt`` are located in the grid; samples in active cells are
    grouped per (well, cell) and averaged (see :data:`BLOCKING_METHOD`), with
    the per-curve averaging of :func:`averaging_methods` (``methods`` maps a
    curve to "arithmetic" | "geometric" | "harmonic"; ``Blocked.methods``
    reports what was used). A well that leaves and re-enters a cell
    contributes one blocked value for that cell.
    """
    curves = [c for c in dict.fromkeys(curves) if c in project.curves]
    used = averaging_methods(project, curves, methods)
    s = project.samples(curves, flt or Filter())
    n_total = len(s)
    ijk = reference_locate(model, s["X"].to_numpy(), s["Y"].to_numpy(), s["TVDSS"].to_numpy())
    no_xyz = ~np.isfinite(s[["X", "Y", "TVDSS"]].to_numpy(dtype=float)).all(axis=1)
    inside = ijk[:, 0] >= 0
    active = np.zeros(n_total, dtype=bool)
    active[inside] = model.active[ijk[inside, 0], ijk[inside, 1], ijk[inside, 2]]
    # counted in the filter bar's units (UX-17 / B-05): samples with a value of a blocked curve,
    # not every row of the well paths (rows without any log value were counted before)
    has = s[curves].notna().any(axis=1).to_numpy() if curves else np.ones(n_total, dtype=bool)
    location = {
        "nSamples": int(has.sum()),
        "nActive": int((active & has).sum()),
        "nInactive": int((inside & ~active & has).sum()),
        "nOutside": int((~inside & ~no_xyz & has).sum()),
        "nNoCoordinates": int((no_xyz & has).sum()),
    }
    sc = s.loc[active].reset_index(drop=True)
    sc["I"], sc["J"], sc["K"] = (ijk[active, a] for a in range(3))
    sc["GRID_ZONE"] = _grid_zone_codes(model, sc["K"].to_numpy())
    agreement = _zone_agreement(model, project, sc)

    cells = _aggregate(project, sc, curves, model.dims, used)
    return Blocked(cells, location, agreement, sc, used)


from logatlas.api.endpoints_project import DOMINANCE_WARNING, HIGH_ANGLE_DEG, NO_ZONE, _zone_curves  # noqa: E402


def reference_filter_summary(api, filter: dict | None = None):
    """How much log data passes ``filter``: logged samples (rows with at least one valid
    log value), wells and zones they fall in, and their along-hole length (sum of DMD, m).

    It also says who carries the statistical weight of those samples under the filter's
    ``weighting`` (the ``W`` column every statistic uses): ``highAngleShare`` = share from
    hole steeper than ``HIGH_ANGLE_DEG`` (60) degrees, ``topWell`` = the single heaviest
    well and its share. With the default along-hole weighting one lateral can carry most
    of the weight of a pooled statistic; the UI warns above ``DOMINANCE_WARNING`` (50 %)."""
    project = api.require_project()
    hidden = set(_zone_curves(project))
    # derived geometry curves exist in every well, so they do not make a sample "logged"
    curves = [c for c, m in project.curves.items() if c not in hidden and m.family != "geometry"]
    flt = Filter.from_dict(filter)
    extra = ["INCL"] if "INCL" in project.curves and "INCL" not in curves else []
    s = project.samples(curves + extra, flt)
    if curves:
        s = s[s[curves].notna().any(axis=1).to_numpy()]
    else:
        s = s.iloc[:0]
    zones = set(np.unique(s["ZONE"].to_numpy()).tolist()) - {NO_ZONE}
    w = s["W"].to_numpy(dtype=float)
    total = float(w.sum())
    high = top = None
    if total > 0:
        if "INCL" in s.columns:
            high = float(w[s["INCL"].to_numpy(dtype=float) > HIGH_ANGLE_DEG].sum() / total)
        by_well = s.groupby("WELL", observed=True)["W"].sum()
        top = {"well": str(by_well.idxmax()), "share": float(by_well.max() / total)}
    return {
        "nSamples": int(len(s)),
        "nWells": int(s["WELL"].nunique()),
        "nZones": len(zones),
        "loggedMetres": float(s["DMD"].sum()),
        "weighting": flt.weighting,
        "highAngleShare": high,
        "topWell": top,
        "highAngleDeg": HIGH_ANGLE_DEG,
        "dominanceWarning": DOMINANCE_WARNING,
    }


# ------------------------------------------------------------------ compute kernels (section 17)
def reference_locate(model, x, y, z):
    """``grid/wells.py: locate`` before the compiled locator: xtgeo, in chunks (verbatim)."""
    import pandas as pd

    from logatlas.grid.model import XTGEO_LOCK, require_xtgeo
    from logatlas.grid.wells import LOCATE_CHUNK

    xtgeo = require_xtgeo()
    x, y, z = (np.asarray(a, dtype=np.float64) for a in (x, y, z))
    out = np.full((x.size, 3), -1, dtype=np.int64)
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
    if not ok.any():
        return out
    sel = np.flatnonzero(ok)
    for a in range(0, sel.size, LOCATE_CHUNK):
        part = sel[a : a + LOCATE_CHUNK]
        with XTGEO_LOCK:
            pts = xtgeo.Points(pd.DataFrame({"X_UTME": x[part], "Y_UTMN": y[part], "Z_TVDSS": z[part]}))
            res = model.xgrid.get_ijk_from_points(
                pts, activeonly=False, zerobased=True, dataframe=True, includepoints=False, method="spatial"
            )
        ijk = np.array(res[["IX", "JY", "KZ"]].to_numpy(), dtype=np.int64)
        ijk[(ijk < 0).any(axis=1)] = -1
        out[part] = ijk
    return out


class ReferenceChain:
    """``modeling/facies.py: _Chain`` before the compiled sweeps (verbatim)."""

    def __init__(self, chol, lo, hi, rng):
        from logatlas.modeling.facies import _truncated_normal

        self.L, self.lo, self.hi, self.rng = chol, lo, hi, rng
        n = len(lo)
        self.w = np.zeros(n)
        u = rng.random(n)
        for i in range(n):
            m = float(chol[i, :i] @ self.w[:i])
            d = chol[i, i]
            self.w[i] = _truncated_normal((lo[i] - m) / d, (hi[i] - m) / d, u[i])
        self.y = chol @ self.w
        self.trace = []

    def sweep(self) -> None:
        from logatlas.modeling.facies import _truncated_normal

        chol, lo, hi, w, y = self.L, self.lo, self.hi, self.w, self.y
        u = self.rng.random(len(lo))
        for j in range(len(lo)):
            col = chol[j:, j]
            base = y[j:] - col * w[j]
            with np.errstate(divide="ignore", invalid="ignore"):
                a = (lo[j:] - base) / col
                b = (hi[j:] - base) / col
            pos, neg = col > 0, col < 0
            lower = max(float(a[pos].max(initial=-np.inf)), float(b[neg].max(initial=-np.inf)))
            upper = min(float(b[pos].min(initial=np.inf)), float(a[neg].min(initial=np.inf)))
            w[j] = _truncated_normal(min(lower, w[j]), max(upper, w[j]), u[j])
            y[j:] = base + col * w[j]
        self.trace.append(y.copy())


def reference_sample_truncated(chol, lo, hi, rng, sweeps=20, diagnostics=None):
    """``modeling/facies.py: sample_truncated`` before the compiled sweeps (verbatim)."""
    from logatlas.modeling.facies import MAX_SWEEPS, MIN_SWEEPS, RHAT_LIMIT, potential_scale_reduction

    sweeps = max(int(sweeps), MIN_SWEEPS)
    chains = [ReferenceChain(chol, lo, hi, rng), ReferenceChain(chol, lo, hi, np.random.default_rng(rng.integers(2**63)))]
    run, target = 0, sweeps
    while True:
        while run < target:
            for c in chains:
                c.sweep()
            run += 1
        half = run // 2
        r = potential_scale_reduction(np.array(chains[0].trace[half:]), np.array(chains[1].trace[half:]))
        rmax = float(np.max(r)) if r.size else 1.0
        if rmax <= RHAT_LIMIT or target >= MAX_SWEEPS:
            break
        target = min(2 * target, MAX_SWEEPS)
    if diagnostics is not None:
        diagnostics.update({
            "sweeps": sweeps, "sweepsRun": run, "rhatMax": rmax,
            "rhatMedian": float(np.median(r)) if r.size else 1.0, "converged": bool(rmax <= RHAT_LIMIT),
        })
    return np.clip(chains[0].y, lo, hi)


def reference_facies_fields(session, prep, p, realization):
    """``modeling/engine.py: _facies_fields`` before the levels were drawn at once (verbatim)."""
    from logatlas.modeling import engine
    from logatlas.modeling import facies as fc

    f, box = prep.facies, prep.box
    fields, infos = [], []
    bk = f.idx[:, 2]
    for level, vario in enumerate(f.variograms):
        lo, hi, use = fc.data_bounds(f.index, bk, f.t, p.facies.rule, level)
        fld = session.field(box, vario)
        kr = session.kriger(fld, f.idx[use])
        seed = engine._stream(p, realization, 1000 + level)
        key = (fld.key, level, seed, f.idx[use].tobytes(), lo[use].tobytes(), hi[use].tobytes(), p.facies.sweeps)

        def draw(kr=kr, lo=lo[use], hi=hi[use], seed=seed):
            if not kr.n:
                return np.zeros(0), None
            rng = np.random.default_rng([s % 2**32 for s in seed] + [3])
            diag: dict = {}
            return fc.sample_truncated(kr.L, lo, hi, rng, p.facies.sweeps, diag), diag

        yd, gibbs = session._truncated.get(key, draw)
        fields.append(kr.condition(session.unconditional(fld, seed), yd))
        infos.append({"facies": f.codes[level] if p.facies.rule == "hierarchical" else None, **fld.info(), "nData": int(kr.n),
                      "jitter": kr.jitter, "gibbs": gibbs})
    return fields, infos


def REPLACED():
    """(module or class, attribute, old implementation) for everything replaced for speed."""
    from logatlas import model
    from logatlas.analysis import zones
    import logatlas.api.endpoints_stats as es

    from logatlas.grid import wells as grid_wells
    from logatlas.modeling import engine as modeling_engine

    from logatlas.analysis import spatial

    import logatlas.saturation.gridwells as sat_gridwells

    from logatlas.modeling import facies as modeling_facies

    return [
        (modeling_facies, "sample_truncated", reference_sample_truncated),
        (modeling_engine, "_facies_fields", reference_facies_fields),
        (grid_wells, "locate", reference_locate),
        (grid_wells, "block_wells", reference_block_wells),
        (sat_gridwells, "block_wells", reference_block_wells),
        (spatial, "_blocks", reference_blocks),
        (modeling_engine, "locate_all", reference_locate_all),
        (modeling_engine, "located_samples", reference_located_samples),
        (grid_wells, "locate_rows", reference_locate_rows),
        (model.Project, "samples", reference_samples),
        (model.Project, "zone_intervals", model.Project._zone_intervals),
        (zones, "_zone_geometry", reference_zone_geometry),
        (zones, "unzoned_stretches", reference_unzoned_stretches),
        (es, "unzoned_stretches", reference_unzoned_stretches),
    ]


def REPLACED_ENDPOINTS():
    """API method -> old endpoint function."""
    return {"filter_intervals": reference_filter_intervals, "trajectories": reference_trajectories,
            "filter_summary": reference_filter_summary}
