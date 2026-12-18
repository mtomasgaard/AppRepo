"""``synthesize``: from an :class:`~logatlas.seismic.earth.Earth` and a wavelet to angle stacks.

Per batch element (realisation, time step, ...), in chunks of traces::

    Earth.layers           -> media per trace (fill, half-spaces, thin-cell merge), interface times
    interface_reflectivity -> R_k per stack (exact Zoeppritz default; averaged over the
                              Gauss-Legendre sub-angles of the stack when one unstretched wavelet
                              serves them, kept per sub-angle when the wavelet is stretched)
    conv1d.synth           -> s(t_n) = sum_k Re R_k w_theta(t_n - t_k) + Im R_k H[w_theta](t_n - t_k)

All batch elements share one output axis. Along ``Earth.step_axis`` a trace whose column did not
change from the previous step is copied (exact: its inputs are bit-identical). Everything that was
assumed, filled, clamped or warned is in ``Synthetic.report``.
"""

from __future__ import annotations

import math
import time
import warnings
from dataclasses import dataclass, field

import numpy as np

from . import conv1d
from . import psf as psfmod
from .psf import Illumination
from .earth import Earth, Layers, shift_on_axis, times_at_depths
from .geometry import SeismicWarning
from .reflection import METHODS, interface_reflectivity
from .wavelets import Wavelet


@dataclass
class StackPlan:
    """One output stack: sub-angles (rad), quadrature weights (sum 1), whether R is averaged
    before the synthesis (one unstretched wavelet) and the stretch factor of each synthesis."""

    label: str
    theta: np.ndarray
    weights: np.ndarray
    average: bool
    cq: np.ndarray
    span: tuple | None = None  # (lo, hi) radians for a stack: near a critical angle R is integrated over it exactly

    @property
    def theta_max(self) -> float:
        """Largest angle (rad) the stack's coefficients depend on: the range's upper end for a stack."""
        return float(self.span[1]) if self.span is not None else float(np.max(self.theta))


def angle_plan(stacks=None, angles=None, n_q: int = 3, angle_stretch: bool = True) -> list[StackPlan]:
    """Stacks ``(theta_a, theta_b)`` (degrees) as the mean over ``n_q`` Gauss-Legendre angles, or
    single ``angles``. With ``angle_stretch`` every sub-angle is synthesised with its own stretched
    wavelet ``w(t cos theta_q)`` (the average is over traces); without, R is averaged first and
    the stack costs one synthesis (exact by linearity)."""
    if (stacks is None) == (angles is None):
        if stacks is None and angles is None:
            angles = [0.0]
        else:
            raise ValueError("give stacks=[(a, b), ...] or angles=[...], not both")
    plans = []
    if stacks is not None:
        x, w = np.polynomial.legendre.leggauss(int(n_q))
        for a, b in stacks:
            a, b = float(a), float(b)
            if not 0.0 <= a < b < 90.0:
                raise ValueError(f"stack ({a}, {b}): need 0 <= a < b < 90 degrees")
            th = np.radians(0.5 * (a + b) + 0.5 * (b - a) * x)
            plans.append(StackPlan(f"{a:g}-{b:g}", th, 0.5 * w, not angle_stretch,
                                   np.cos(th) if angle_stretch else np.ones(1), (math.radians(a), math.radians(b))))
    else:
        for a in angles:
            a = float(a)
            if not 0.0 <= a < 90.0:
                raise ValueError(f"angle {a}: need 0 <= angle < 90 degrees")
            th = np.radians([a])
            plans.append(StackPlan(f"{a:g}", th, np.ones(1), not angle_stretch,
                                   np.cos(th) if angle_stretch else np.ones(1)))
    return plans


@dataclass
class Synthetic:
    """Result of :func:`synthesize`.

    ``data`` ``(*batch, n_stack, nx, ny, n)`` (None when streamed through ``batch_callback``),
    ``axis`` the sample times (s) or depths (m), ``x, y`` ``(nx, ny)`` trace positions;
    ``timeshift`` ``(*batch, nx, ny, nt)`` and ``timeshift_base`` ``(*batch, nx, ny)`` when asked."""

    data: np.ndarray | None
    axis: np.ndarray
    domain: str
    x: np.ndarray
    y: np.ndarray
    stacks: list[str]
    report: dict
    batch_shape: tuple = ()
    timeshift: np.ndarray | None = None
    timeshift_base: np.ndarray | None = None
    lattice: object | None = None  # the geometry's Lattice (SEG-Y inline / crossline numbering)

    @property
    def t(self) -> np.ndarray | None:
        return self.axis if self.domain == "time" else None

    @property
    def z(self) -> np.ndarray | None:
        return self.axis if self.domain == "depth" else None

    def to_npz(self, path, *, compress: bool = False):
        """Everything (data, axes, positions, time shifts, report, lattice) in one ``.npz``; read it back with
        :meth:`load_npz`. Returns the path written."""
        from .output import to_npz

        return to_npz(self, path, compress=compress)

    @classmethod
    def load_npz(cls, path) -> "Synthetic":
        from .output import load_npz

        return load_npz(path)

    def to_segy(self, stem, *, elements=None, stacks=None, timeshift: bool = False):
        """One SEG-Y file per batch element and stack (``<stem>[_e<i>-<j>]_s<stack>.sgy``; layout and headers in
        ``logatlas/seismic/output.py``); needs segyio (``pip install logatlas[seismic]``). Returns the paths."""
        from .output import to_segy

        return to_segy(self, stem, elements=elements, stacks=stacks, timeshift=timeshift)


def _kernels():
    from logatlas import kernels

    return kernels.require("seismic")


def element_order(earth: Earth) -> list[tuple[tuple, tuple | None, tuple]]:
    """(index, previous step or None, base) for every batch element; along ``step_axis`` the steps
    of one realisation are consecutive, base = its step 0 (no step axis: base = element 0)."""
    shape = earth.batch_shape
    if not shape:
        return [((), None, ())]
    ax = earth.step_axis
    if ax is None:
        zero = tuple(0 for _ in shape)
        return [(tuple(int(v) for v in i), None, zero) for i in np.ndindex(*shape)]
    other = shape[:ax] + shape[ax + 1:]
    out = []
    for o in np.ndindex(*other) if other else [()]:
        base = tuple(o[:ax]) + (0,) + tuple(o[ax:])
        for s in range(shape[ax]):
            idx = tuple(int(v) for v in o[:ax]) + (s,) + tuple(int(v) for v in o[ax:])
            prev = None if s == 0 else tuple(o[:ax]) + (s - 1,) + tuple(o[ax:])
            out.append((idx, prev, base))
    return out


def _chunks(idx: np.ndarray, size: int):
    """Pieces of ``idx`` of at most ``size``; a contiguous run comes out as a slice (views, no gathers)."""
    for s in range(0, idx.size, size):
        part = idx[s:s + size]
        if part.size and part[-1] - part[0] == part.size - 1:
            yield slice(int(part[0]), int(part[-1]) + 1)
        else:
            yield part


def _nyquist_ratio(w: Wavelet, f_nyq: float) -> float:
    """max |W(f)| for f >= f_nyq relative to max |W(f)| below: spectrum of the table function
    (zero-padded FFT of the table, times sinc^2 of the linear interpolation), resolution <= 1/4 of
    1 / support."""
    v = w.w.values[:-1]
    nfft = 1 << int(np.ceil(np.log2(max(4 * v.size, 1024))))
    a = np.abs(np.fft.rfft(v, nfft)) * np.sinc(np.fft.rfftfreq(nfft, w.w.dt) * w.w.dt) ** 2
    f = np.fft.rfftfreq(nfft, w.w.dt)
    if f_nyq >= f[-1]:
        return 0.0
    below = a[f < f_nyq].max()
    return float(a[f >= f_nyq].max() / below) if below > 0 else 0.0


def synthesize(earth: Earth, wavelet, *, method: str = "1d", stacks=None, angles=None, n_q: int = 3,
               reflectivity: str = "zoeppritz", angle_stretch: bool = True, psf=None,
               domain: str = "time", dt: float = 0.002, window=None, dz: float | None = None,
               td_reference: str = "own", time_reference: str = "own", timeshift: bool = False,
               polarity: int = 1, dtype="float32", batch_callback=None, skip_unchanged: bool = True,
               chunk: int = 16384) -> Synthetic:
    """Seismic traces (angle stacks) for every batch element of ``earth``.

    ``method``: ``"1d"`` (exact-placement convolution, each trace its own column) or ``"psf"`` (the
    simulated PSDM image: lateral resolution and dip-limited aperture; settings in ``psf``, an
    :class:`Illumination`, default ``Illumination()``: max dip 45 deg, taper 5 deg; needs ``dx, dy``).
    ``stacks=[(a, b), ...]`` (degrees; mean over ``n_q`` Gauss-Legendre angles) or ``angles=[...]``
    (default ``angles=[0]``). ``wavelet``: one :class:`Wavelet` or one per stack.
    ``reflectivity`` in ``METHODS``. ``angle_stretch``: ``w(t cos theta)`` (set False for wavelets
    extracted from the corresponding real angle stacks).
    ``domain="time"`` (``dt``, ``window=(t_start, t_end)`` or automatic) or ``"depth"`` (``dz``
    required, ``window=(z_start, z_end)`` or automatic; ``td_reference`` "own" / "base").
    ``time_reference="base"`` places each element's R at the base element's interface times;
    ``timeshift=True`` adds the exact time-shift volume on the output axis (time domain).
    ``batch_callback(index, cube)`` (``cube`` ``(n_stack, nx, ny, n)``; with ``timeshift`` also
    ``shift, shift_base``) receives each element instead of keeping it; elements arrive with the
    step axis innermost. ``skip_unchanged``: copy traces whose column did not change from the
    previous step (exact)."""
    if method not in ("1d", "psf"):
        raise ValueError("method: '1d' or 'psf'")
    if method == "psf":
        psf = Illumination() if psf is None else psf
        if not isinstance(psf, Illumination):
            raise ValueError("psf: an Illumination(...)")
    if reflectivity not in METHODS:
        raise ValueError(f"reflectivity must be one of {METHODS}")
    if domain not in ("time", "depth"):
        raise ValueError("domain: 'time' or 'depth'")
    if td_reference not in ("own", "base") or time_reference not in ("own", "base"):
        raise ValueError("td_reference / time_reference: 'own' or 'base'")
    if polarity not in (1, -1):
        raise ValueError("polarity: +1 or -1")
    if domain == "depth":
        if dz is None or not dz > 0:
            raise ValueError("domain='depth' needs dz (m)")
        if timeshift:
            raise ValueError("timeshift is a time-domain output")
    dtype = np.dtype(dtype)
    plans = angle_plan(stacks, angles, n_q, angle_stretch)
    wavs = list(wavelet) if isinstance(wavelet, (list, tuple)) else [wavelet] * len(plans)
    if len(wavs) != len(plans) or not all(isinstance(w, Wavelet) for w in wavs):
        raise ValueError("wavelet: a Wavelet or a list with one per stack")
    rep: dict = {"method": method, "assumed": [], "warnings": [], "counts": {}, "wavelets": [], "timings": {}}

    def warn(msg, depth=0):
        rep["warnings"].append(msg)
        warnings.warn(msg, SeismicWarning, stacklevel=3 + depth)

    # ---------------------------------------------------------------- what is assumed
    A = rep["assumed"]
    A.append(f"reflectivity: {reflectivity}; P incidence angle the same at every interface (angle gather)")
    A.append("primaries only: no transmission loss, multiples, mode conversion, attenuation or noise")
    if earth.v_overburden is not None:
        v = earth.v_overburden
        A.append(f"overburden: average velocity {v.min():g}-{v.max():g} m/s from datum z={earth.z_datum:g} m, "
                 f"t={earth.t_datum:g} s; the same for every batch element")
    else:
        A.append("overburden: two-way time of the grid top given (twt_top); the same for every batch element")
    A.append("above the grid: " + ("given half-space" if earth.above is not None else
                                   "the first cell continues (no top reflection)"))
    A.append("below the grid: " + ("given half-space" if earth.below is not None else
                                   "the last cell continues (no base reflection)"))
    A.append(f"missing cells: fill={earth.fill if not isinstance(earth.fill, tuple) else 'background (vp, vs, rho)'}")
    A.append(f"cells thinner than {earth.h_min:g} m merged into the medium above")
    A.append("angle stretch w(t cos theta): " + ("on" if angle_stretch else "off"))
    if isinstance(wavelet, (list, tuple)) and angle_stretch:
        warn("per-stack wavelets with angle_stretch=True: wavelets extracted from real angle stacks already contain "
             "the stretch; set angle_stretch=False for those")
    for w in {id(w): w for w in wavs}.values():
        if w.name not in [x["name"] for x in rep["wavelets"]]:
            rep["wavelets"].append({"name": w.name, "support_s": w.support, "hilbert_support_s": w.hilbert_support,
                                    "notes": list(w.notes)})

    kern = _kernels()
    rep["kernels"] = "numba" if kern is not None else "numpy"
    zoe = kern["zoe_stack"] if kern is not None else None

    # ---------------------------------------------------------------- output axis
    lo_eff = min(float(np.min(w.w.lo / p.cq)) for w, p in zip(wavs, plans))
    hi_eff = max(float(np.max(w.w.hi / p.cq)) for w, p in zip(wavs, plans))
    order = element_order(earth)
    t0 = time.perf_counter()
    pre = None
    if window is None or method == "psf":
        # one pass over every element's layer stacks: the automatic window; for psf also the time range of
        # the reflectors, the reference velocity (first element) and whether any coefficient can be complex
        lo_v, hi_v = np.inf, -np.inf
        tmin, tmax, vz, vt, post = np.inf, -np.inf, 0.0, 0.0, False
        smax = [math.sin(p.theta_max) for p in plans]
        for e, (idx, _, _) in enumerate(order):
            for tr in _chunks(np.arange(earth.ntr), chunk):
                lay = earth.layers(idx, tr)
                ok = lay.valid
                if not ok.any():
                    continue
                if window is None and domain == "time":
                    lo_v = min(lo_v, float(lay.t[ok, 0].min() + lo_eff))
                    hi_v = max(hi_v, float(lay.t[ok, -1].max() + hi_eff))
                elif window is None:
                    lo_v = min(lo_v, float((lay.z[ok, 0] + 0.5 * lo_eff * lay.v_above[ok]).min()))
                    hi_v = max(hi_v, float((lay.z[ok, -1] + 0.5 * hi_eff * lay.vp[ok, -1]).max()))
                if method == "psf":
                    tmin = min(tmin, float(lay.t[ok, 0].min()))
                    tmax = max(tmax, float(lay.t[ok, -1].max()))
                    if idx == tuple(0 for _ in earth.batch_shape):
                        vz += float((lay.z[ok, -1] - lay.z[ok, 0]).sum())
                        vt += float((lay.t[ok, -1] - lay.t[ok, 0]).sum())
                    if reflectivity == "zoeppritz" and not post:
                        a1, a2 = lay.vp[ok, :-1], lay.vp[ok, 1:]
                        top = np.maximum(a2, lay.vs[ok, 1:])
                        post = bool((max(smax) * top > a1).any())
        if not np.isfinite(lo_v if window is None else tmin):
            raise ValueError("no valid trace: nothing to model")
        if method == "psf":
            pre = psfmod.Prepass(tmin, tmax, 2.0 * vz / vt if vt > 0 else None, post)
    if window is None:
        step = dt if domain == "time" else dz
        n0 = math.floor(lo_v / step)
        n1 = math.ceil(hi_v / step)
        start, ns = n0 * step, n1 - n0 + 1
        rep["timings"]["window_pass_s"] = round(time.perf_counter() - t0, 3)
    else:
        step = dt if domain == "time" else dz
        start = float(window[0])
        ns = int(math.floor((float(window[1]) - start) / step + 1e-9)) + 1
    axis = start + np.arange(ns) * step
    rep["window"] = {"domain": domain, "start": start, "step": step, "n": ns,
                     "automatic": window is None}
    # sampling check
    for w in {id(w): w for w in wavs}.values():
        if domain == "time":
            r = _nyquist_ratio(w, 0.5 / dt)
            rep.setdefault("sampling", []).append({"wavelet": w.name, "spectrum_above_nyquist_rel": r})
            if r > 2e-3:  # research 2.1: 4 ms is fine to f_p ~ 40 Hz (1.5e-3), not at 50 Hz (3.3e-2)
                warn(f"{w.name}: amplitude spectrum above the output Nyquist {0.5 / dt:g} Hz reaches {r:.1e} of its "
                     "peak - the samples are exact values of the continuous trace but under-sample it; use a smaller dt")

    # ---------------------------------------------------------------- run
    need_base = time_reference == "base" or timeshift or (domain == "depth" and td_reference == "base")
    if method == "psf":
        data, tsh, tsb = psfmod.run(
            earth, plans, wavs, psf, pre, reflectivity=reflectivity, zoe=zoe, kern=kern, domain=domain, start=start,
            step=step, ns=ns, td_reference=td_reference, time_reference=time_reference, timeshift=timeshift,
            polarity=float(polarity), dtype=dtype, batch_callback=batch_callback, skip_unchanged=skip_unchanged,
            chunk=chunk, order=order, rep=rep, warn=warn, need_base=need_base)
        counts = rep["counts"]
    else:
        data, tsh, tsb = _run_1d(earth, plans, wavs, reflectivity=reflectivity, zoe=zoe, kern=kern, domain=domain,
                                 start=start, step=step, ns=ns, dt=dt, dz=dz, td_reference=td_reference,
                                 time_reference=time_reference, timeshift=timeshift, polarity=polarity, dtype=dtype,
                                 batch_callback=batch_callback, skip_unchanged=skip_unchanged, chunk=chunk,
                                 order=order, rep=rep, need_base=need_base)
        counts = rep["counts"]
    if any(counts["postcritical_pairs"]):
        A.append("post-critical coefficients are complex (Aki & Richards' convention); their pulse is "
                 "Re(R) w + Im(R) H[w]")
    near = counts.get("near_critical_pairs", [0] * len(plans))
    if any(near):
        A.append(f"{sum(near)} interface-elements have a critical angle in or near their stack's range "
                 "(reflection.near_width: within 0.75 range widths for n_q=3): their stack coefficients are integrated "
                 "over the range exactly (product integration against the sub-angles; Gauss-Legendre is up to 23 % "
                 "off there)")
        if any(n and not p.average and len(p.theta) < 5 for n, p in zip(near, plans)):
            A.append("near-critical stacks with the angle stretch: the stretched wavelet is interpolated between the n_q "
                     "sub-angles, 4e-4 of the peak at n_q=3 across a critical angle, 2e-6 at n_q=5 (methods.md 7)")
    n_out = counts.get("outside_traces", 0)
    if n_out:
        A.append(f"{n_out} trace-elements lie outside the grid's footprint: no reflectivity (zero in method 1d); "
                 "geometry.outside marks them")
    if counts["empty_traces"] > n_out:
        warn(f"{counts['empty_traces'] - n_out} trace-elements are empty (NaN depths, or no valid cell and no "
             "half-space to copy from): zero output")
    if counts["filled_cells"]:
        A.append(f"{counts['filled_cells']} cell-elements were missing and filled ({earth.fill if isinstance(earth.fill, str) else 'background'})")
    rep["geometry"] = dict(earth.geom.report)
    if earth.geom.report.get("negative_thickness_cells"):
        warn(f"{earth.geom.report['negative_thickness_cells']} cells with negative thickness clamped to 0")
    return Synthetic(data, axis, domain, earth.geom.x, earth.geom.y, [p.label for p in plans], rep,
                     earth.batch_shape, tsh, tsb, earth.geom.lattice)


def _run_1d(earth, plans, wavs, *, reflectivity, zoe, kern, domain, start, step, ns, dt, dz, td_reference,
            time_reference, timeshift, polarity, dtype, batch_callback, skip_unchanged, chunk, order, rep, need_base):
    """Method "1d" over every batch element (see ``synthesize``); returns ``(data, timeshift, timeshift_base)``."""
    nx, ny = earth.geom.shape
    ntr, nst = earth.ntr, len(plans)
    data = None
    if batch_callback is None:
        data = np.zeros(earth.batch_shape + (nst, nx, ny, ns), dtype=dtype)
    tsh = tsb = None
    if timeshift and batch_callback is None:
        tsh = np.zeros(earth.batch_shape + (nx, ny, ns), dtype=dtype)
        tsb = np.zeros(earth.batch_shape + (nx, ny), dtype=np.float64)
    counts = rep["counts"]
    counts.update({"filled_cells": 0, "thin_cells_merged": 0, "empty_traces": 0, "outside_traces": 0,
                   "traces_computed": 0, "traces_copied": 0, "postcritical_pairs": [0] * nst,
                   "near_critical_pairs": [0] * nst})
    tim = {"layers_s": 0.0, "reflectivity_s": 0.0, "synthesis_s": 0.0}
    base_idx = None
    base: dict = {}
    prev_cube = prev_shift = prev_shift_base = None
    all_tr = np.arange(ntr)
    for idx, prev, bidx in order:
        if need_base and bidx != base_idx:
            base_idx, base = bidx, {}
        if prev is not None and skip_unchanged and prev_cube is not None:
            changed = earth.changed_traces(idx, prev)
        else:
            changed = np.ones(ntr, dtype=bool)
        # write straight into the result when it is kept (a view), else into a fresh cube per element
        cube = data[idx].reshape(nst, ntr, ns) if data is not None else np.empty((nst, ntr, ns), dtype=dtype)
        shift = tsh[idx].reshape(ntr, ns) if tsh is not None else (np.empty((ntr, ns), dtype=dtype) if timeshift else None)
        shift_base = tsb[idx].reshape(ntr) if tsb is not None else (np.empty(ntr) if timeshift else None)
        if not changed.all():
            keep = ~changed
            cube[:, keep] = prev_cube[:, keep]
            if timeshift:
                shift[keep] = prev_shift[keep]
                shift_base[keep] = prev_shift_base[keep]
        todo = all_tr[changed]
        counts["traces_computed"] += int(todo.size)
        counts["traces_copied"] += int(ntr - todo.size)
        is_base = need_base and idx == bidx
        if is_base:
            base = {"t": np.zeros((ntr, earth.nk + 1)), "z": np.zeros((ntr, earth.nk + 1)),
                    "vp": np.ones((ntr, earth.nk + 2)), "v_above": np.ones(ntr), "valid": np.zeros(ntr, bool)}
        for tr in _chunks(todo, chunk):
            a = time.perf_counter()
            lay = earth.layers(idx, tr)
            counts["filled_cells"] += lay.filled
            counts["thin_cells_merged"] += lay.thin
            counts["empty_traces"] += int((~lay.valid).sum())
            counts["outside_traces"] += lay.outside
            if is_base:
                for key in base:
                    base[key][tr] = getattr(lay, key)
            if need_base and not base:
                raise RuntimeError("base element not computed first")
            tk = lay.t if time_reference == "own" else base["t"][tr]
            tz = None
            if domain == "depth":
                rel = lay if td_reference == "own" else Layers(base["t"][tr], base["z"][tr], base["vp"][tr],
                                                               base["vp"][tr], base["vp"][tr], base["v_above"][tr],
                                                               base["valid"][tr], 0, 0)
                tz = times_at_depths(rel, start, dz, ns)
            if timeshift:
                shift[tr] = shift_on_axis(base["t"][tr], lay.t, earth.t_datum, start, dt, ns)
                shift_base[tr] = lay.t[:, -1] - base["t"][tr, -1]
            tim["layers_s"] += time.perf_counter() - a
            sl = isinstance(tr, slice)
            buf = None if sl else np.empty((lay.n, ns), dtype=dtype)
            for s, (p, w) in enumerate(zip(plans, wavs)):
                a = time.perf_counter()
                info = {}
                Rr, Ri, npost = interface_reflectivity(lay.vp, lay.vs, lay.rho, p.theta, p.weights, reflectivity,
                                                       p.average, kernel=zoe, span=p.span, info=info)
                counts["postcritical_pairs"][s] += npost
                counts["near_critical_pairs"][s] += info.get("near", 0)
                b = time.perf_counter()
                target = cube[s, tr] if sl else buf  # contiguous rows: the kernel writes in place
                conv1d.synth(tk, Rr, Ri, p.cq, w, start, step, ns, float(polarity), target, tz=tz, kernels=kern)
                if not sl:
                    cube[s, tr] = buf
                tim["reflectivity_s"] += b - a
                tim["synthesis_s"] += time.perf_counter() - b
        out = cube.reshape(nst, nx, ny, ns)
        if batch_callback is not None:
            if timeshift:
                batch_callback(idx, out, shift.reshape(nx, ny, ns), shift_base.reshape(nx, ny))
            else:
                batch_callback(idx, out)
        prev_cube, prev_shift, prev_shift_base = cube, shift, shift_base
    rep["timings"].update({k: round(v, 3) for k, v in tim.items()})
    return data, tsh, tsb


def reflectivity(earth: Earth, theta, method: str = "zoeppritz", index=None):
    """Reflection coefficients and interface times for QC: ``(R, t)`` with ``R``
    ``(*batch, n_theta, nx, ny, nk + 1)`` (complex when any is post-critical) and ``t``
    ``(*batch, nx, ny, nk + 1)``; ``index`` limits it to one batch element (no batch dims)."""
    th = np.radians(np.atleast_1d(np.asarray(theta, dtype=np.float64)))
    nx, ny = earth.geom.shape
    idxs = [earth.index(index)] if index is not None else [i for i, _, _ in element_order(earth)]
    shape = () if index is not None else earth.batch_shape
    R = None
    T = np.zeros(shape + (nx, ny, earth.nk + 1))
    out = {}
    for idx in idxs:
        lay = earth.layers(idx)
        Rr, Ri, _ = interface_reflectivity(lay.vp, lay.vs, lay.rho, th, None, method, False, kernel=None)
        r = Rr if Ri is None else Rr + 1j * Ri
        out[idx] = np.moveaxis(r, 1, 0).reshape(th.size, nx, ny, -1)
        T[idx if index is None else ()] = lay.t.reshape(nx, ny, -1)
    cplx = any(np.iscomplexobj(v) for v in out.values())
    R = np.zeros(shape + (th.size, nx, ny, earth.nk + 1), dtype=np.complex128 if cplx else np.float64)
    for idx, v in out.items():
        R[idx if index is None else ()] = v
    return R, T
