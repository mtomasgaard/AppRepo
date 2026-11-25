"""Consistency of log Sw, blocked Sw and model Sw at the wells.

Three saturations per cell that a well penetrates:

``swLog``
    The log Sw upscaled to the cell, **pore-volume weighted** (sum of
    DMD x phi x Sw over sum of DMD x phi). Saturation is a fraction of pore
    volume, so this - not the plain thickness average - is the upscaling
    that preserves the hydrocarbon pore volume of the logs. Cells whose log
    samples carry no pore volume (tight rock) fall back to the thickness
    average.
``swFunction``
    The saturation-height function evaluated at every log sample (its own
    porosity, permeability, rock type and height) and upscaled the same way:
    what the function gives at the wells, free of any grid property.
``swGrid``
    The function evaluated with the grid's porosity, permeability and rock
    type in that cell - the model Sw.

``swFunction - swLog`` is the misfit of the function itself at grid scale;
``swGrid - swFunction`` is what the property model (and the grid's fluid
regions) add; ``swGrid - swLog`` is the total a logs-vs-grid QC shows. A
function is never to blame for the second part.
"""

from __future__ import annotations

import numpy as np

from ..grid.model import GridModel
from ..grid.wells import BLOCKING_METHOD, block_wells
from . import analysis as sa
from .contacts import ContactModel
from .gridapply import cell_rock_codes, rock_property, saturation_core
from .model import SaturationModel


def blocked_comparison(
    grid: GridModel,
    project,
    contacts: ContactModel,
    model: SaturationModel,
    spec: sa.FitSpec,
    flt,
    porosity: str,
    permeability: str | None = None,
    rock_property_name: str | None = None,
    integration: str = "cell",
) -> dict:
    """Per blocked cell: ``swLog``, ``swFunction``, ``swGrid`` and their statistics
    (overall and per well). Statistics are weighted by the logged length in the cell."""
    rt = model.rock_typing
    needs = model.fn.needs_perm
    curves = [c for c in dict.fromkeys([spec.sw_curve, spec.phi_curve, spec.perm_curve,
                                         rt.curve if rt.by == "curve" else None]) if c]
    b = block_wells(grid, project, curves, flt)
    cells, sc = b.cells, b.sample_cells
    n = len(cells)
    wells = list(project.wells)
    ii, jj, kk = (cells[a].to_numpy(dtype=np.int64) for a in ("I", "J", "K"))
    wcode = cells["WELL"].cat.codes.to_numpy().astype(np.int64) if n else np.zeros(0, dtype=np.int64)
    nc, nr, nl = grid.dims

    # ---- log side, at sample scale
    region_s = contacts.sample_regions(project, sc)
    col = contacts.column(sc["TVDSS"].to_numpy(dtype=float), region_s)
    phi_s = sc[spec.phi_curve].to_numpy(dtype=float)
    perm_s = sc[spec.perm_curve].to_numpy(dtype=float) if spec.perm_curve else np.full(len(sc), np.nan)
    codes_s = sa.rock_codes(project, rt, sc, perm_s)
    pred_s = model.sw(codes_s, col, phi_s, perm_s if needs else None)
    sw_s = sc[spec.sw_curve].to_numpy(dtype=float)
    key_cells = ((wcode * nc + ii) * nr + jj) * nl + kk
    key_s = ((sc["WELL"].cat.codes.to_numpy().astype(np.int64) * nc + sc["I"].to_numpy(dtype=np.int64)) * nr
             + sc["J"].to_numpy(dtype=np.int64)) * nl + sc["K"].to_numpy(dtype=np.int64)
    order = np.argsort(key_cells)
    row = order[np.searchsorted(key_cells[order], key_s)] if n else np.zeros(0, dtype=np.int64)
    dmd = sc["DMD"].to_numpy(dtype=float)
    ok = np.isfinite(sw_s) & np.isfinite(pred_s) & np.isfinite(phi_s)
    pore = np.where(ok, dmd * np.clip(phi_s, 0.0, None), 0.0)
    plain = np.where(ok, dmd, 0.0)

    def upscale(v: np.ndarray) -> np.ndarray:
        v = np.where(ok, v, 0.0)
        den, den0 = np.bincount(row, pore, n), np.bincount(row, plain, n)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(den > 0, np.bincount(row, pore * v, n) / den,
                            np.where(den0 > 0, np.bincount(row, plain * v, n) / den0, np.nan))

    sw_log = upscale(sw_s)
    sw_fn = upscale(pred_s)
    length = np.bincount(row, plain, n)
    with np.errstate(invalid="ignore", divide="ignore"):
        phi_log = np.where(length > 0, np.bincount(row, pore, n) / length, np.nan)

    # ---- grid side
    zc = grid.Z[ii, jj, kk].reshape(n, 8)
    region_c = contacts.cell_regions(grid)[ii, jj, kk]
    if n:
        contacts.require_fwl(region_c)
    full = (slice(0, nc), slice(0, nr), slice(0, nl))
    g_phi = grid.prop(porosity).values[ii, jj, kk].astype(float)
    g_perm_full = grid.prop(permeability).values if permeability else None
    g_perm = g_perm_full[ii, jj, kk].astype(float) if g_perm_full is not None else None
    g_codes = cell_rock_codes(grid, model, g_perm_full, full, rock_property(grid, model, rock_property_name))[ii, jj, kk]
    sw_grid, _ = saturation_core(contacts, model, zc, region_c, g_codes, g_phi, g_perm if needs else None, integration)

    def stats(obs: np.ndarray, pred: np.ndarray, m: np.ndarray) -> dict:
        return sa.sw_stats(obs[m], pred[m], length[m], phi_log[m], length[m])

    def triple(m: np.ndarray) -> dict:
        return {
            "function": stats(sw_log, sw_fn, m),  # function vs log, both upscaled from the samples
            "grid": stats(sw_log, sw_grid, m),  # model Sw vs blocked log Sw
            "gridVsFunction": stats(sw_fn, sw_grid, m),  # what the grid properties and regions change
        }

    # rock type of the blocked logs (the dominant one in the cell) against the grid's
    if rt.by == "curve":
        v = cells[rt.curve].to_numpy(dtype=float)
        l_codes = np.where(np.isfinite(v), np.round(v), -1).astype(np.int64)
    elif rt.by == "zone":
        l_codes = cells["LOG_ZONE"].to_numpy(dtype=np.int64)
    elif rt.by == "permClass":
        kb = cells[spec.perm_curve].to_numpy(dtype=float)
        l_codes = np.where(np.isfinite(kb), np.digitize(kb, np.asarray(rt.edges, dtype=float)), -1).astype(np.int64)
    else:
        l_codes = np.zeros(n, dtype=np.int64)
    has_log = np.isfinite(sw_log)
    same = has_log & (l_codes == g_codes)
    by_well = [{"well": wn, "nCells": int((has_log & (wcode == wi)).sum()), **triple(has_log & (wcode == wi))}
               for wi, wn in enumerate(wells) if (has_log & (wcode == wi)).any()]
    return {
        "method": {**BLOCKING_METHOD,
                   "saturation": "pore-volume weighted mean (DMD x porosity) of the samples in the cell; "
                                 "thickness weighted where the cell has no log pore volume"},
        "location": b.location,
        "nCells": n,  # cells penetrated by wells; those of wells without the Sw curve have swLog = NaN
        "nCellsWithLog": int(has_log.sum()),
        "wells": wells,
        "overall": triple(has_log),
        # the same statistics over the cells whose grid rock type equals that of the blocked logs
        "sameRockType": {"nCells": int(same.sum()), **triple(same)},
        "byWell": by_well,
        "cells": {"well": wcode, "i": ii + 1, "j": jj + 1, "k": kk + 1, "rockTypeLog": l_codes, "rockTypeGrid": g_codes,
                  "tvdss": cells["TVDSS"].to_numpy(dtype=float) if n else np.zeros(0),
                  "length": length, "swLog": sw_log, "swFunction": sw_fn, "swGrid": sw_grid,
                  "porosityLog": phi_log, "porosityGrid": g_phi},
    }
