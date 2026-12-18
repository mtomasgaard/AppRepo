"""Applying a saturation-height model to a corner-point grid.

Height above the free-water level varies inside a cell, and Sw is a strongly
non-linear function of it close to the contact. Two evaluation rules are
offered:

``"centre"``
    Sw at the cell-centre depth. Exact only where the cell is thin compared
    with the transition zone; a cell whose centre is just below the FWL is
    fully water although part of it holds hydrocarbon (and the reverse just
    above), so hydrocarbon volume near the contact depends on where cell
    centres happen to fall.

``"cell"`` (default)
    The pore-volume-weighted mean Sw of the cell. Sw is integrated along
    vertical lines through the cell - a 2 x 2 Gauss pattern in the cell's
    plane, 4 x 4 in cells cut by a contact - whose top and bottom depths are
    interpolated bilinearly from the corners, and the lines are averaged by
    their thickness. Sampling across the cell matters as much as sampling
    its thickness: in a dipping layer the height above the FWL changes more
    from one side of a cell to the other than from its top to its base. The
    part of a line below the contact contributes Sw = 1 exactly; the gas and
    the oil interval above it are each integrated by Gauss-Legendre
    quadrature (``n_points`` nodes per interval), so the kinks at FWL / OWC
    and at the GOC never fall inside a quadrature interval. Two kinks are not
    split at: the entry height (where ``min(1, ...)`` starts to bite) and
    Thomeer's Pd; the error there is small (at most about 0.001 s.u. for a
    cell straddling the entry height, review c2_kink.py). Porosity and
    permeability are constant within a cell, so this volume average is the
    pore-volume average.

The cell-average Sw is what makes ``bulk volume x porosity x (1 - Sw)`` the
hydrocarbon pore volume of the cell without any separate contact rule.

Rock type on the grid: by grid zone, by a discrete property (facies), by
permeability class of the permeability property, or one function everywhere -
the same codes the function was fitted with on logs.
"""

from __future__ import annotations

import math

import numpy as np

from ..grid.model import GridError, GridModel, GridProp
from .contacts import GAS, ContactModel
from .errors import SaturationError
from .model import NO_ROCK_TYPE, SaturationModel

INTEGRATION = ("cell", "centre")


def rock_property(grid: GridModel, model: SaturationModel, rock_property_name: str | None = None) -> GridProp | None:
    """The discrete grid property that carries the rock type for a 'curve' rock typing."""
    rt = model.rock_typing
    if rt.by != "curve":
        return None
    name = rock_property_name or rt.property
    if name:
        prop = grid.prop(name)
    else:
        prop = grid.prop_for_curve(rt.curve) if rt.curve else None
        if prop is None:
            raise GridError(
                f"The saturation functions are per {rt.curve}; choose the discrete grid property that holds "
                "the same codes (rockTypeProperty)."
            )
    if not prop.discrete:
        raise GridError(f"Grid property {prop.name} is not discrete; a rock-type property needs integer codes.")
    return prop


def cell_rock_codes(grid: GridModel, model: SaturationModel, perm: np.ndarray | None, sel, rock_prop: GridProp | None) -> np.ndarray:
    """Rock type code of the cells in ``sel`` (a tuple of three slices)."""
    rt = model.rock_typing
    shape = grid.active[sel].shape
    if rt.by == "all":
        return np.zeros(shape, dtype=np.int64)
    if rt.by == "zone":
        lut = np.array([z.code if z.code is not None else NO_ROCK_TYPE for z in grid.zones] + [NO_ROCK_TYPE])
        layer_codes = lut[grid.layer_zone][sel[2]]
        return np.broadcast_to(layer_codes[None, None, :], shape).astype(np.int64)
    if rt.by == "curve":
        v = rock_prop.values[sel]
        return np.where(np.isfinite(v), np.round(v), NO_ROCK_TYPE).astype(np.int64)
    if perm is None:
        raise GridError("Permeability-class rock typing needs a permeability property.")
    codes = np.digitize(perm, np.asarray(rt.edges, dtype=float)).astype(np.int64)
    codes[~np.isfinite(perm)] = NO_ROCK_TYPE
    return codes


def _gauss(n: int) -> tuple[np.ndarray, np.ndarray]:
    """Gauss-Legendre nodes and weights on [0, 1]."""
    x, w = np.polynomial.legendre.leggauss(int(n))
    return 0.5 * (x + 1.0), 0.5 * w


def _line_pattern(n: int) -> tuple[np.ndarray, np.ndarray]:
    """Bilinear corner weights ``(n*n, 4)`` and quadrature weights ``(n*n,)`` of an n x n Gauss
    pattern of vertical lines through a cell (corner order (i,j), (i+1,j), (i,j+1), (i+1,j+1))."""
    nodes, weights = _gauss(n)
    shapes, wts = [], []
    for u, wu in zip(nodes, weights):
        for v, wv in zip(nodes, weights):
            shapes.append([(1 - u) * (1 - v), u * (1 - v), (1 - u) * v, u * v])
            wts.append(wu * wv)
    return np.array(shapes), np.array(wts)


def saturation_core(
    contacts: ContactModel,
    model: SaturationModel,
    zc: np.ndarray,
    region: np.ndarray,
    codes: np.ndarray,
    phi: np.ndarray,
    perm: np.ndarray | None,
    integration: str = "cell",
    n_points: int = 3,
) -> tuple[np.ndarray, np.ndarray]:
    """Cell-average water and gas saturation for cells given as flat arrays.

    ``zc`` (n, 8) corner depths (xtgeo corner order: 0..3 top, 4..7 bottom),
    ``region`` contact-region index, ``codes`` rock type, ``phi`` / ``perm``
    cell properties. Returns ``(sw, sg)``; ``sg`` is the gas saturation of the
    cell (hydrocarbon above the GOC), so the oil saturation is ``1 - sw - sg``.
    """
    if integration not in INTEGRATION:
        raise SaturationError(f"integration must be one of {', '.join(INTEGRATION)}.")
    n = phi.shape[0]
    needs_perm = model.fn.needs_perm
    centre = zc.mean(axis=1)
    col_c = contacts.column(centre, region)
    sw = model.sw(codes, col_c, phi, perm if needs_perm else None)
    sg = np.where(col_c.phase == GAS, 1.0 - sw, 0.0)
    if integration == "centre" or n == 0:
        return sw, sg

    regs = contacts.resolved()
    water_top = np.array([math.nan if r.water_top is None else r.water_top for r in regs])[region]
    gas_top = np.array([r.gas_top for r in regs])[region]
    zt_all = zc[:, :4].astype(float)
    zb_all = zc[:, 4:].astype(float)
    shallowest, deepest = zt_all.min(axis=1), zb_all.max(axis=1)
    # only cells that can hold hydrocarbon need the integral; the rest keep the centre value (1 or NaN)
    with np.errstate(invalid="ignore"):
        work = np.isfinite(sw) & (deepest - shallowest > 1e-6) & (shallowest < water_top) & (phi > 0)
        if needs_perm:
            work &= perm > 0
        cut = work & (((water_top > shallowest) & (water_top < deepest)) | ((gas_top > shallowest) & (gas_top < deepest)))
    nodes, weights = _gauss(n_points)
    for subset, n_lines in ((work & ~cut, 2), (cut, 4)):
        wi = np.flatnonzero(subset)
        if wi.size == 0:
            continue
        shapes, line_w = _line_pattern(n_lines)
        n_l = line_w.size
        zt = zt_all[wi] @ shapes.T  # (cells, lines)
        zb = zb_all[wi] @ shapes.T
        total = (np.clip(zb - zt, 0.0, None) * line_w).sum(axis=1)
        wt, gt = water_top[wi][:, None], gas_top[wi][:, None]
        reg_l = np.repeat(region[wi], n_l)
        code_l = np.repeat(codes[wi], n_l)
        phi_l = np.repeat(phi[wi], n_l)
        perm_l = np.repeat(perm[wi], n_l) if needs_perm else None
        hc = np.zeros(wi.size)
        hc_gas = np.zeros(wi.size)
        # the gas interval and the oil interval of every line, both above the Sw = 1 depth
        gas_end = np.minimum(np.minimum(zb, gt), wt)
        oil_start = np.maximum(zt, gt)
        oil_end = np.minimum(zb, wt)
        for start, stop, is_gas in ((zt, gas_end, True), (oil_start, oil_end, False)):
            length = np.clip(stop - start, 0.0, None)
            if not (length > 0).any():
                continue
            acc = np.zeros(length.shape)
            for xi, om in zip(nodes, weights):
                col = contacts.column((start + xi * length).ravel(), reg_l)
                acc += om * (1.0 - model.sw(code_l, col, phi_l, perm_l).reshape(length.shape))
            part = (acc * length * line_w).sum(axis=1)
            hc += part
            if is_gas:
                hc_gas += part
        ok = total > 1e-9
        sw[wi[ok]] = 1.0 - hc[ok] / total[ok]
        sg[wi[ok]] = hc_gas[ok] / total[ok]
    return sw, sg


def _full_slices(grid: GridModel, sel) -> tuple[slice, slice, slice]:
    return sel if sel is not None else (slice(0, grid.dims[0]), slice(0, grid.dims[1]), slice(0, grid.dims[2]))


def apply_to_grid(
    grid: GridModel,
    contacts: ContactModel,
    model: SaturationModel,
    porosity: str,
    permeability: str | None = None,
    rock_property_name: str | None = None,
    sel: tuple[slice, slice, slice] | None = None,
    integration: str = "cell",
    n_points: int = 3,
    swl_height: float | None = None,
) -> dict:
    """Water saturation of the cells in ``sel`` (default: the whole grid).

    Returns arrays of the selection's shape (NaN in inactive cells):
    ``sw``, ``sg`` (gas saturation), ``height`` (cell centre above the FWL, m;
    negative below), ``pc`` (capillary pressure at the cell centre, bar),
    ``region`` (contact-region index) and, with ``swl_height``, ``swl`` - the
    function evaluated that many metres above the FWL in the oil leg (and never
    above the cell's own Sw), a practical connate saturation for end-point
    scaling (SWL) when the function has no irreducible saturation of its own.
    """
    fn = model.fn
    if fn.needs_perm and not permeability:
        raise GridError(f"{fn.label} needs a permeability property.")
    if not model.groups and model.fallback is None:
        raise GridError("The saturation model has no fitted or entered functions yet.")
    sel = _full_slices(grid, sel)
    act = grid.active[sel]
    shape = act.shape
    phi_full = grid.prop(porosity).values[sel]
    perm_full = grid.prop(permeability).values[sel] if permeability else None
    rprop = rock_property(grid, model, rock_property_name)
    codes_full = cell_rock_codes(grid, model, perm_full, sel, rprop)
    region_full = contacts.cell_regions(grid)[sel]
    contacts.require_fwl(region_full[act])
    idx = np.flatnonzero(act.ravel())
    zc = grid.Z[sel].reshape(-1, 8)[idx]
    region = region_full.ravel()[idx]
    codes = codes_full.ravel()[idx]
    phi = phi_full.ravel()[idx].astype(float)
    perm = perm_full.ravel()[idx].astype(float) if perm_full is not None else None
    sw, sg = saturation_core(contacts, model, zc, region, codes, phi, perm, integration, n_points)
    col = contacts.column(zc.mean(axis=1), region)

    def full(values: np.ndarray, dtype=np.float32) -> np.ndarray:
        out = np.full(act.size, np.nan, dtype=dtype)
        out[idx] = values
        return out.reshape(shape)

    out = {
        "sw": full(sw), "sg": full(sg), "height": full(col.height), "pc": full(np.maximum(col.pc, 0.0)),
        "region": region_full, "active": act,
    }
    if swl_height is not None:
        regs = contacts.resolved()
        fwl = np.array([math.nan if r.fwl is None else r.fwl for r in regs])[region]
        # evaluated with the oil-water system of the region, whatever the gas cap does at that height
        plain = ContactModel(
            contacts.region_by, contacts.property, {**contacts.default, "goc": None, "owc": None},
            [{**r, "goc": None, "owc": None} for r in contacts.regions], contacts.gas_cap_sw,
        )
        col_swl = plain.column(fwl - float(swl_height), region)
        swl = model.sw(codes, col_swl, phi, perm if fn.needs_perm else None)
        # never above the cell's own Sw: a cell higher than swl_height already sits below that value
        out["swl"] = full(np.fmin(swl, sw))
    return out


def summarise(result: dict, grid: GridModel, sel=None) -> dict:
    """Cell-count statistics of an applied saturation (for the preview / apply responses)."""
    sw = result["sw"]
    act = result["active"]
    v = sw[act]
    defined = np.isfinite(v)
    h = result["height"][act]
    above = h > 0
    return {
        "nCells": int(act.sum()),
        "nDefined": int(defined.sum()),
        "nUndefined": int((~defined).sum()),
        "nAboveFwl": int(above.sum()),
        "nHydrocarbon": int((v[defined] < 0.999).sum()),
        "swMean": float(v[defined].mean()) if defined.any() else None,
        "swMeanAboveFwl": float(v[defined & above].mean()) if (defined & above).any() else None,
        "swMin": float(v[defined].min()) if defined.any() else None,
    }


def section(grid: GridModel, values: np.ndarray, axis: str, index: int) -> dict:
    """Cells of one I- or J-slice as quads in (distance along the slice, depth).

    The outline of each cell is drawn on its mid-plane (the average of the two
    faces bounding it in the slicing direction). ``index`` is 0-based.
    ``values`` has the grid's shape.
    """
    nc, nr, nl = grid.dims
    if axis == "I":
        if not 0 <= index < nc:
            raise GridError(f"I = {index + 1} is outside the grid (1-{nc}).")
        take = (index, slice(None))
        pairs = ((0, 1), (2, 3), (4, 5), (6, 7))  # average across I: south and north edges, top then bottom
    elif axis == "J":
        if not 0 <= index < nr:
            raise GridError(f"J = {index + 1} is outside the grid (1-{nr}).")
        take = (slice(None), index)
        pairs = ((0, 2), (1, 3), (4, 6), (5, 7))  # average across J: west and east edges
    else:
        raise GridError("Section axis must be 'I' or 'J'.")
    X, Y, Z = (a[take].astype(float) for a in (grid.X, grid.Y, grid.Z))  # (n_along, nl, 8)
    act = grid.active[take]
    val = values[take]

    def mid(a, pair):
        return 0.5 * (a[..., pair[0]] + a[..., pair[1]])

    x0, y0 = mid(X, pairs[0])[:, 0], mid(Y, pairs[0])[:, 0]  # near edge of each column (top layer)
    x1, y1 = mid(X, pairs[1])[:, 0], mid(Y, pairs[1])[:, 0]  # far edge
    width = np.hypot(x1 - x0, y1 - y0)
    start = np.concatenate([[0.0], np.cumsum(width)[:-1]])
    d0 = np.broadcast_to(start[:, None], act.shape)
    d1 = np.broadcast_to((start + width)[:, None], act.shape)
    quads = np.stack(
        [
            np.stack([d0, mid(Z, pairs[0])], axis=-1),  # top near
            np.stack([d1, mid(Z, pairs[1])], axis=-1),  # top far
            np.stack([d1, mid(Z, pairs[3])], axis=-1),  # bottom far
            np.stack([d0, mid(Z, pairs[2])], axis=-1),  # bottom near
        ],
        axis=-2,
    )
    keep = act & np.isfinite(val)
    along, k = np.nonzero(keep)
    return {
        "axis": axis, "index": index + 1,
        "quads": quads[keep].astype(np.float32),
        "values": val[keep].astype(np.float32),
        "along": (along + 1).astype(np.int32),  # the J (for an I-slice) or I (for a J-slice) of each quad, 1-based
        "k": (k + 1).astype(np.int32),
        "length": float(width.sum()),
    }
