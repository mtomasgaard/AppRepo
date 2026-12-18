"""P-P reflection coefficients: exact Zoeppritz (default) and linearised forms.

Medium 1 above the interface (incident side), medium 2 below; ``theta`` is the P incidence angle
in medium 1, the same at every interface (angle-gather convention, ``docs/seismic/design.md`` 2).

Exact form: Aki & Richards' explicit P-P coefficient written with vertical slownesses
``q = sqrt(1/v^2 - p^2)``, ``p = sin(theta)/alpha_1`` (no arcsin; research.md 1.1). Real
arithmetic while every q is real; where one is imaginary (beyond a critical angle) the complex
form with Aki & Richards' branch ``q = +i sqrt(p^2 - 1/v^2)`` (Im q > 0: the transmitted wave
decays downwards for their time factor ``exp(-i omega t)``). In numpy's Fourier convention a
positive frequency is then multiplied by ``conj(R)``; in time the reflected pulse is
``Re(R) w(t) + Im(R) H[w](t)`` (research.md 1.2, tested).

The real-path formula below is written once and repeated operation for operation in the Numba
kernel (``_numba.py``): only +, -, *, / and sqrt, all correctly rounded, so both give the same
bits. Identical media give exactly 0 (``a = d = 0``, ``b = c``).

Linearised forms (options; undefined beyond the critical angle, NaN there):

* ``aki-richards`` (A&R 1980): ``1/2 (1 - 4 b^2 p^2) drho/rho + 1/(2 cos^2 tb) dVp/Vp
  - 4 b^2 p^2 dVs/Vs`` with means of the two media, ``tb`` = mean of incidence and transmission
  angles, ``b^2 p^2`` = (mean Vs)^2 p^2.
* ``shuey`` (3 terms) ``A + B sin^2 tb + C (tan^2 tb - sin^2 tb)``, ``A = 1/2 (dVp/Vp +
  drho/rho)``, ``B = 1/2 dVp/Vp - 2 K^2 (drho/rho + 2 dVs/Vs)``, ``C = 1/2 dVp/Vp``,
  ``K = mean Vs / mean Vp``, at the average angle ``tb``; ``shuey2`` drops C. Equal to A&R
  when ``K^2 sin^2 tb`` is replaced by ``b^2 p^2`` (tested to 1e-14), otherwise second order
  in the contrasts apart.
* ``normal``: ``(Z2 - Z1) / (Z2 + Z1)`` at every angle.
"""

from __future__ import annotations

import math

import numpy as np

METHODS = ("zoeppritz", "aki-richards", "shuey", "shuey2", "normal")
LINEAR = ("aki-richards", "shuey", "shuey2")


# ---------------------------------------------------------------------------- exact
def zoeppritz_real(a1, b1, r1, a2, b2, r2, s):
    """Exact R_PP in real arithmetic and the mask of entries that need the complex form.

    ``s = sin(theta_1)``. Where the mask is True the returned value is meaningless (computed
    with the imaginary slownesses set to 0). The operation order is the Numba kernel's."""
    a1, b1, r1, a2, b2, r2, s = (np.asarray(v, dtype=np.float64) for v in (a1, b1, r1, a2, b2, r2, s))
    p = s / a1
    p2 = p * p
    xa1 = 1.0 / (a1 * a1) - p2
    xb1 = 1.0 / (b1 * b1) - p2
    xa2 = 1.0 / (a2 * a2) - p2
    xb2 = 1.0 / (b2 * b2) - p2
    post = (xa1 < 0.0) | (xb1 < 0.0) | (xa2 < 0.0) | (xb2 < 0.0)
    qa1 = np.sqrt(np.maximum(xa1, 0.0))
    qb1 = np.sqrt(np.maximum(xb1, 0.0))
    qa2 = np.sqrt(np.maximum(xa2, 0.0))
    qb2 = np.sqrt(np.maximum(xb2, 0.0))
    bb1 = b1 * b1 * p2
    bb2 = b2 * b2 * p2
    u1 = 1.0 - 2.0 * bb1
    u2 = 1.0 - 2.0 * bb2
    a = r2 * u2 - r1 * u1
    b = r2 * u2 + 2.0 * r1 * bb1
    c = r1 * u1 + 2.0 * r2 * bb2
    d = 2.0 * (r2 * b2 * b2 - r1 * b1 * b1)
    E = b * qa1 + c * qa2
    F = b * qb1 + c * qb2
    G = a - d * qa1 * qb2
    H = a - d * qa2 * qb1
    D = E * F + G * H * p2
    with np.errstate(invalid="ignore", divide="ignore"):
        R = ((b * qa1 - c * qa2) * F - (a + d * qa1 * qb2) * H * p2) / D
    return R, post


def _q_complex(v, p2):
    x = 1.0 / (v * v) - p2
    return np.where(x >= 0.0, np.sqrt(np.abs(x)) + 0j, 1j * np.sqrt(np.abs(x)))


def zoeppritz_complex(a1, b1, r1, a2, b2, r2, s):
    """Exact R_PP in complex arithmetic, Aki & Richards' branch (Im q >= 0)."""
    a1, b1, r1, a2, b2, r2, s = (np.asarray(v, dtype=np.float64) for v in (a1, b1, r1, a2, b2, r2, s))
    p = s / a1
    p2 = p * p
    qa1, qb1, qa2, qb2 = _q_complex(a1, p2), _q_complex(b1, p2), _q_complex(a2, p2), _q_complex(b2, p2)
    bb1 = b1 * b1 * p2
    bb2 = b2 * b2 * p2
    u1 = 1.0 - 2.0 * bb1
    u2 = 1.0 - 2.0 * bb2
    a = r2 * u2 - r1 * u1
    b = r2 * u2 + 2.0 * r1 * bb1
    c = r1 * u1 + 2.0 * r2 * bb2
    d = 2.0 * (r2 * b2 * b2 - r1 * b1 * b1)
    E = b * qa1 + c * qa2
    F = b * qb1 + c * qb2
    G = a - d * qa1 * qb2
    H = a - d * qa2 * qb1
    D = E * F + G * H * p2
    return ((b * qa1 - c * qa2) * F - (a + d * qa1 * qb2) * H * p2) / D


# ---------------------------------------------------------------------------- linearised
def _means(a1, b1, r1, a2, b2, r2):
    am, bm, rm = 0.5 * (a1 + a2), 0.5 * (b1 + b2), 0.5 * (r1 + r2)
    return am, bm, rm, (a2 - a1) / am, (b2 - b1) / bm, (r2 - r1) / rm


def _angles(a1, a2, s):
    """Incidence angle, transmission angle and their mean (NaN beyond the critical angle)."""
    s2 = s * a2 / a1
    with np.errstate(invalid="ignore"):
        t1 = np.arcsin(s)
        t2 = np.where(np.abs(s2) <= 1.0, np.arcsin(np.clip(s2, -1.0, 1.0)), np.nan)
    return t1, t2, 0.5 * (t1 + t2)


def aki_richards(a1, b1, r1, a2, b2, r2, s):
    a1, b1, r1, a2, b2, r2, s = (np.asarray(v, dtype=np.float64) for v in (a1, b1, r1, a2, b2, r2, s))
    am, bm, rm, da, db, dr = _means(a1, b1, r1, a2, b2, r2)
    p = s / a1
    k = bm * bm * p * p
    tb = _angles(a1, a2, s)[2]
    return 0.5 * (1.0 - 4.0 * k) * dr + 0.5 / np.cos(tb) ** 2 * da - 4.0 * k * db


def shuey_terms(a1, b1, r1, a2, b2, r2):
    """Shuey's A, B, C with K = mean Vs / mean Vp."""
    am, bm, rm, da, db, dr = _means(*(np.asarray(v, dtype=np.float64) for v in (a1, b1, r1, a2, b2, r2)))
    K2 = (bm / am) ** 2
    return 0.5 * (da + dr), 0.5 * da - 2.0 * K2 * (dr + 2.0 * db), 0.5 * da


def shuey_at(a1, b1, r1, a2, b2, r2, theta, terms=3):
    """Shuey evaluated at the angle ``theta`` (radians) as given - the internal form, also used to
    reproduce the research table (which evaluates at theta_1)."""
    A, B, C = shuey_terms(a1, b1, r1, a2, b2, r2)
    sn2 = np.sin(theta) ** 2
    R = A + B * sn2
    if terms == 3:
        R = R + C * (np.tan(theta) ** 2 - sn2)
    return R


def shuey(a1, b1, r1, a2, b2, r2, s, terms=3):
    a1, a2, s = (np.asarray(v, dtype=np.float64) for v in (a1, a2, s))
    tb = _angles(a1, a2, s)[2]
    return shuey_at(a1, b1, r1, a2, b2, r2, tb, terms)


def normal(a1, b1, r1, a2, b2, r2, s=None):
    z1 = np.asarray(r1, dtype=np.float64) * np.asarray(a1, dtype=np.float64)
    z2 = np.asarray(r2, dtype=np.float64) * np.asarray(a2, dtype=np.float64)
    return (z2 - z1) / (z2 + z1)


# ---------------------------------------------------------------------------- public
def rpp(vp1, vs1, rho1, vp2, vs2, rho2, theta, method: str = "zoeppritz"):
    """P-P reflection coefficient for P incidence angle ``theta`` (degrees) in medium 1.

    Arrays broadcast. ``zoeppritz`` returns float64 when every entry is pre-critical, complex128
    (Aki & Richards' convention) otherwise; linear forms are NaN beyond the critical angle."""
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    s = np.sin(np.radians(np.asarray(theta, dtype=np.float64)))
    args = np.broadcast_arrays(*(np.asarray(v, dtype=np.float64) for v in (vp1, vs1, rho1, vp2, vs2, rho2, s)))
    if method == "zoeppritz":
        shape = args[0].shape
        args = [np.atleast_1d(v) for v in args]
        R, post = zoeppritz_real(*args)
        if post.any():
            R = R.astype(np.complex128)
            R[post] = zoeppritz_complex(*(v[post] for v in args))
        return R.reshape(shape) if shape else R[0]
    if method == "aki-richards":
        return aki_richards(*args)
    if method in ("shuey", "shuey2"):
        return shuey(*args, terms=3 if method == "shuey" else 2)
    return normal(*args[:6]) + 0.0 * args[6]


NEAR_NODES = 12  # Gauss-Legendre nodes per piece of the stack range in the near-critical integration
NEAR_NODES_FAR = 8  # for a piece below both critical angles, 0.1 widths or more from the nearest
NEAR_CHUNK = 131072  # pairs per call of stack_weights_near (its work arrays: ~0.2 GB)


def near_width(n_q: int) -> float:
    """How far (in range widths) from a stack's range a critical angle still gets product integration.

    Gauss-Legendre with ``n`` points on a range has an error ~ ``rho^-2n`` from a branch point on the real
    axis at ``x = 1 + 2 d / w`` beyond the range's end (``rho = x + sqrt(x^2 - 1)``; d the distance, w the
    range width). The window is where that equals the 3-point value at three quarters of a width
    (x = 2.5): 0.75 for n_q = 3, 0.24 for 5, 2.1 for 2. Just beyond it the 3-point error is 2.4e-5 of |R|
    (case H, range wholly beyond critical; 1.5e-5 below critical; Drogon's base: 4e-6 absolute), the level
    of the wavelet tables; at half a width it is up to 8e-5, closer it grows to 23 % across the angle."""
    x = 2.5
    rho = (x + math.sqrt(x * x - 1.0)) ** (3.0 / max(int(n_q), 1))
    return 0.25 * (rho + 1.0 / rho) - 0.5


def near_sines(span, n_q: int = 3) -> tuple[float, float]:
    """``sin`` of the window's ends: the stack ``span = (lo, hi)`` (radians) widened by :func:`near_width`
    range widths on each side, clipped to [0, 90] deg."""
    lo, hi = float(span[0]), float(span[1])
    w = (hi - lo) * near_width(n_q)
    return math.sin(max(lo - w, 0.0)), math.sin(min(hi + w, 0.5 * math.pi))


def branch_near(a1, b1, a2, b2, span, n_q: int = 3) -> np.ndarray:
    """Pairs with a branch point of R(theta) (a critical angle: ``sin theta = a1 / a2`` or ``a1 / b2``)
    within :func:`near_width` range widths of the stack ``span = (lo, hi)`` (radians). There R(theta) has a
    square-root singularity that Gauss-Legendre over the range integrates badly (methods.md 7). The Numba
    kernel ``zoe_stack`` makes the same comparisons."""
    s_lo, s_hi = near_sines(span, n_q)
    return ((a2 * s_lo <= a1) & (a1 <= a2 * s_hi)) | ((b2 * s_lo <= a1) & (a1 <= b2 * s_hi))


def unique_rows(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Distinct rows of a 2-d float64 array by their bytes: ``(first, inv)`` with ``x[first][inv]`` equal to
    ``x`` element for element (``first`` the first occurrence of each, in hash order). One sort of a 64-bit
    hash of the row's bytes; rows are grouped only when every byte is equal, so a hash collision only
    splits a group (a row computed twice), never merges two."""
    b = np.ascontiguousarray(x, dtype=np.float64).view(np.uint64)
    h = b[:, 0].copy()
    for j in range(1, b.shape[1]):
        h *= np.uint64(0x9E3779B97F4A7C15)  # wraps modulo 2^64 (numpy array arithmetic does not check)
        h ^= b[:, j]
    o = np.argsort(h, kind="stable")
    bs = b[o]
    new = np.ones(o.size, dtype=np.bool_)
    new[1:] = (bs[1:] != bs[:-1]).any(axis=1)
    inv = np.empty(o.size, dtype=np.intp)
    inv[o] = np.cumsum(new) - 1
    return o[new], inv


def stack_weights_near(a1, b1, r1, a2, b2, r2, span, theta, m: int = NEAR_NODES) -> np.ndarray:
    """``W[i, q] = 1 / (hi - lo) int_lo^hi R_i(theta) L_q(theta) dtheta`` (complex, Aki & Richards'
    convention) for pairs ``i``: product integration of the exact R against the Lagrange basis ``L_q`` of
    the stack's sub-angles ``theta`` (radians). ``sum_q W[i, q] w(c_q t)`` is then the stack mean
    ``1 / (hi - lo) int R(theta) w(t cos theta) dtheta`` up to the interpolation of the stretched wavelet
    in theta (smooth), whatever R does in the range. The range is cut at the critical angles inside it
    (``sin theta = a1 / a2``, ``a1 / b2``) and each piece mapped by ``theta = l + (u - l) sin^2(pi s / 2)``,
    which turns the square-root branch point at either end into an analytic integrand (and clusters the
    nodes towards a branch point just outside); ``m`` Gauss-Legendre nodes in ``s`` per piece
    (``NEAR_NODES_FAR`` for a piece at least 0.1 widths below both critical angles: 1e-6 of 32 nodes).
    Pieces below both critical angles are evaluated in real arithmetic (R is real there)."""
    a1, b1, r1, a2, b2, r2 = (np.asarray(v, dtype=np.float64).ravel() for v in (a1, b1, r1, a2, b2, r2))
    lo, hi = float(span[0]), float(span[1])
    theta = np.atleast_1d(np.asarray(theta, dtype=np.float64))
    n = a1.size
    with np.errstate(invalid="ignore", divide="ignore"):
        cp = np.where(a2 > a1, np.arcsin(np.minimum(a1 / a2, 1.0)), np.inf)
        cs = np.where(b2 > a1, np.arcsin(np.minimum(a1 / b2, 1.0)), np.inf)
    cmin = np.minimum(cp, cs)
    c1 = np.clip(cmin, lo, hi)
    c2 = np.clip(np.maximum(cp, cs), lo, hi)
    edges = np.stack([np.full(n, lo), c1, c2, np.full(n, hi)], axis=1)  # (n, 4)
    pi_, j = np.nonzero(edges[:, 1:] > edges[:, :-1])  # pieces of non-zero length, by pair
    L, U = edges[pi_, j], edges[pi_, j + 1]
    real = U <= cmin[pi_]  # every node below both critical angles: R real
    far = real & (cmin[pi_] - U >= 0.1 * (hi - lo))  # and the branch point at least 0.1 widths away
    nq = theta.size
    out = np.zeros((n, nq), dtype=np.complex128)
    for sel, cplx, mm in ((far, False, NEAR_NODES_FAR), (real & ~far, False, m), (~real, True, m)):
        if not sel.any():
            continue
        x, gw = np.polynomial.legendre.leggauss(int(mm))
        sn = 0.5 * (x + 1.0)
        g = np.sin(0.5 * math.pi * sn) ** 2
        dg = 0.5 * math.pi * np.sin(math.pi * sn) * (0.5 * gw)  # d theta / ds times the node weight on [0, 1]
        Ls, Us, ps = L[sel], U[sel], pi_[sel]
        th = Ls[:, None] + (Us - Ls)[:, None] * g[None, :]  # (pieces, mm)
        wt = (Us - Ls)[:, None] * dg[None, :]
        med = [np.repeat(v[ps][:, None], int(mm), axis=1).ravel() for v in (a1, b1, r1, a2, b2, r2)]
        sv = np.sin(th).ravel()
        R = (zoeppritz_complex(*med, sv) if cplx else zoeppritz_real(*med, sv)[0]).reshape(th.shape) * wt
        for q in range(nq):
            Lq = np.ones(th.shape)
            for k in range(nq):
                if k != q:
                    Lq = Lq * (th - theta[k]) / (theta[q] - theta[k])
            part = (R * Lq).sum(axis=1) / (hi - lo)
            out[:, q] += np.bincount(ps, weights=part.real, minlength=n)
            if cplx:
                out[:, q] += 1j * np.bincount(ps, weights=part.imag, minlength=n)
    return out


def interface_reflectivity(vp, vs, rho, theta, weights=None, method: str = "zoeppritz",
                           average: bool = False, kernel=None, span=None, info: dict | None = None):
    """Weighted reflection coefficients of every interface of every trace, for one stack.

    ``vp, vs, rho`` (n, nk + 2): media of the layer stack (``Layers``), interface k between
    column k and k + 1. ``theta`` (nq,) radians, ``weights`` (nq,) (default 1). Returns
    ``(Rr, Ri, n_post)``: ``Rr`` (n, nq_out, nk + 1) float64 with ``weights[q] * R(theta_q)``
    (``average``: nq_out = 1 and the weighted sum over q), ``Ri`` the imaginary parts or None
    when every entry is real, ``n_post`` the number of (trace, interface) pairs with a complex
    coefficient. ``kernel``: the compiled ``zoe_stack`` or None (numpy); the results are the
    same bits (``tests/test_seismic_synth.py``).

    ``span = (lo, hi)`` (radians): the stack's angle range, ``theta`` / ``weights`` its Gauss-Legendre
    sub-angles. For exact Zoeppritz, pairs with a critical angle near it (:func:`branch_near`,
    :func:`near_width`: 0.75 range widths for 3 sub-angles) get the product-integration weights of
    :func:`stack_weights_near` instead of ``weights[q] * R(theta_q)`` (Gauss-Legendre is up to 23 % off
    there: methods.md 7); the other pairs are unchanged (``info["near"]`` counts the near ones when a dict
    is given). The linear forms raise when
    any angle of the span is beyond a critical angle.

    This is the function the PSF method reuses: per batch element and stack it gives the
    vertical reflectivity at the interface times ``Layers.t``."""
    theta = np.atleast_1d(np.asarray(theta, dtype=np.float64))
    nq = theta.size
    w = np.ones(nq) if weights is None else np.asarray(weights, dtype=np.float64)
    s = np.sin(theta)
    vp, vs, rho = (np.ascontiguousarray(v, dtype=np.float64) for v in (vp, vs, rho))
    n, ne = vp.shape
    ni = ne - 1
    nqo = 1 if average else nq
    if method not in METHODS:
        raise ValueError(f"reflectivity must be one of {METHODS}")
    if method == "zoeppritz":
        if np.any(vs <= 0):
            raise ValueError("exact Zoeppritz needs Vs > 0 in every medium (fluid layers are outside its form; "
                             "use a small Vs or a linear method)")
        Rr = np.empty((n, nqo, ni))
        flag = np.zeros((n, ni), dtype=np.bool_)
        # critical angle near the stack range: product integration (stack_weights_near)
        use_near = span is not None
        s_lo, s_hi = near_sines(span, nq) if use_near else (0.0, 0.0)
        near = np.zeros((n, ni) if use_near else (0, 0), dtype=np.bool_)
        if kernel is not None:
            kernel(vp, vs, rho, s, w, bool(average), Rr, flag, use_near, s_lo, s_hi, near)
        else:
            a1, b1, r1 = vp[:, :-1], vs[:, :-1], rho[:, :-1]
            a2, b2, r2 = vp[:, 1:], vs[:, 1:], rho[:, 1:]
            same = (a1 == a2) & (b1 == b2) & (r1 == r2)
            acc = np.zeros((n, ni))
            for q in range(nq):
                R, post = zoeppritz_real(a1, b1, r1, a2, b2, r2, s[q])
                R = np.where(same, 0.0, R)
                flag |= post & ~same
                if average:
                    acc = acc + w[q] * R
                else:
                    Rr[:, q, :] = w[q] * R
            if average:
                Rr[:, 0, :] = acc
            if use_near:
                near = branch_near(a1, b1, a2, b2, span, nq) & ~same
        if not near.any():
            near = None
        Ri = None
        fix = flag if near is None else flag & ~near
        if fix.any():
            Ri = np.zeros_like(Rr)
            tr, k = np.nonzero(fix)
            m = [v[tr, k] for v in (vp, vs, rho)] + [v[tr, k + 1] for v in (vp, vs, rho)]
            acc = np.zeros(tr.size, dtype=np.complex128)
            for q in range(nq):
                R, post = zoeppritz_real(*m, s[q])
                Rc = R.astype(np.complex128)
                if post.any():
                    Rc[post] = zoeppritz_complex(*(v[post] for v in m), s[q])
                if average:
                    acc = acc + w[q] * Rc
                else:
                    Rq = w[q] * Rc
                    Rr[tr, q, k] = Rq.real
                    Ri[tr, q, k] = Rq.imag
            if average:
                Rr[tr, 0, k] = acc.real
                Ri[tr, 0, k] = acc.imag
        if near is not None:
            tr, k = np.nonzero(near)
            m = np.stack([v[tr, k] for v in (vp, vs, rho)] + [v[tr, k + 1] for v in (vp, vs, rho)], axis=1)
            first, inv = unique_rows(m)  # a media pair met by many traces is integrated once (same bits)
            mu = m[first]
            Wu = np.empty((first.size, nq), dtype=np.complex128)
            for c0 in range(0, first.size, NEAR_CHUNK):  # bounded work arrays (pairs are independent: same bits)
                Wu[c0:c0 + NEAR_CHUNK] = stack_weights_near(*mu[c0:c0 + NEAR_CHUNK].T, span, theta)
            if average:
                Wu = Wu.sum(axis=1, keepdims=True)
            W = Wu[inv]
            cplx = (W.imag != 0.0).any(axis=1)
            if cplx.any() and Ri is None:
                Ri = np.zeros_like(Rr)
            Rr[tr, :, k] = W.real
            if Ri is not None:
                Ri[tr, :, k] = W.imag
            flag = flag & ~near
            flag[tr[cplx], k[cplx]] = True
            if info is not None:
                info["near"] = info.get("near", 0) + int(tr.size)
        n_post = int(flag.sum())
        return Rr, Ri, n_post
    a1, b1, r1 = vp[:, :-1], vs[:, :-1], rho[:, :-1]
    a2, b2, r2 = vp[:, 1:], vs[:, 1:], rho[:, 1:]
    same = (a1 == a2) & (b1 == b2) & (r1 == r2)
    Rr = np.empty((n, nqo, ni))
    acc = np.zeros((n, ni))
    bad = np.zeros((n, ni), dtype=np.bool_)
    for q in range(nq):
        if method == "aki-richards":
            R = aki_richards(a1, b1, r1, a2, b2, r2, s[q])
        elif method == "normal":
            R = normal(a1, b1, r1, a2, b2, r2)
        else:
            R = shuey(a1, b1, r1, a2, b2, r2, s[q], terms=3 if method == "shuey" else 2)
        R = np.where(same, 0.0, R)
        bad |= ~np.isfinite(R)
        if average:
            acc = acc + w[q] * R
        else:
            Rr[:, q, :] = w[q] * R
    if span is not None and method != "normal":  # the stack's upper angle: is any of the range post-critical?
        bad |= ~same & (math.sin(float(span[1])) * a2 > a1)
    if bad.any():
        raise ValueError(f"reflectivity '{method}' is undefined beyond the critical angle ({int(bad.sum())} interfaces); "
                         "use reflectivity='zoeppritz'")
    if average:
        Rr[:, 0, :] = acc
    return Rr, None, 0
