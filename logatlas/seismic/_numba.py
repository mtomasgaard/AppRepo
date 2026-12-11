"""Compiled kernels of the seismic engine (Numba), built on demand through ``logatlas.kernels``.

Registered as the on-demand kernel ``"seismic"`` (``logatlas.kernels._ON_DEMAND``): compiled the
first time a synthesis asks for it (``kernels.require``), never by the app's background warm-up,
so users who never model seismic pay nothing. Same rules as the other kernels: no fastmath, IEEE
arithmetic in the written order, ``prange`` kernels behind ``one_at_a_time``, ``LOGATLAS_NUMBA=0``
turns them off and the numpy code (``reflection.py``, ``conv1d.py``) runs instead.

Every kernel repeats the numpy reference operation for operation (only +, -, *, /, sqrt, floor),
and accumulates every output sample in the same order (interface k ascending, sub-angle q
ascending, the real part before the imaginary part), so the results are the same bits
(``tests/test_seismic_synth.py::test_numba_equals_numpy``).
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit, prange


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def zoe_stack(vp, vs, rho, s, w, average, Rr, flag, use_near, s_lo, s_hi, near):
    """``reflection.interface_reflectivity`` (zoeppritz, real path) for all traces; with ``use_near`` also
    ``reflection.branch_near`` (the same comparisons) into ``near``."""
    n, ne = vp.shape
    ni = ne - 1
    nq = s.shape[0]
    for tr in prange(n):
        for k in range(ni):
            a1 = vp[tr, k]
            b1 = vs[tr, k]
            r1 = rho[tr, k]
            a2 = vp[tr, k + 1]
            b2 = vs[tr, k + 1]
            r2 = rho[tr, k + 1]
            same = a1 == a2 and b1 == b2 and r1 == r2
            if use_near and not same:
                near[tr, k] = (a2 * s_lo <= a1 and a1 <= a2 * s_hi) or (b2 * s_lo <= a1 and a1 <= b2 * s_hi)
            # the angle-independent terms once per interface (the same values as inside the q loop)
            ia1 = 1.0 / (a1 * a1)
            ib1 = 1.0 / (b1 * b1)
            ia2 = 1.0 / (a2 * a2)
            ib2 = 1.0 / (b2 * b2)
            sb1 = b1 * b1
            sb2 = b2 * b2
            d = 2.0 * (r2 * b2 * b2 - r1 * b1 * b1)
            acc = 0.0
            for q in range(nq):
                if same:
                    R = 0.0
                else:
                    p = s[q] / a1
                    p2 = p * p
                    xa1 = ia1 - p2
                    xb1 = ib1 - p2
                    xa2 = ia2 - p2
                    xb2 = ib2 - p2
                    if xa1 < 0.0 or xb1 < 0.0 or xa2 < 0.0 or xb2 < 0.0:
                        flag[tr, k] = True
                    qa1 = math.sqrt(max(xa1, 0.0))
                    qb1 = math.sqrt(max(xb1, 0.0))
                    qa2 = math.sqrt(max(xa2, 0.0))
                    qb2 = math.sqrt(max(xb2, 0.0))
                    bb1 = sb1 * p2
                    bb2 = sb2 * p2
                    u1 = 1.0 - 2.0 * bb1
                    u2 = 1.0 - 2.0 * bb2
                    a = r2 * u2 - r1 * u1
                    b = r2 * u2 + 2.0 * r1 * bb1
                    c = r1 * u1 + 2.0 * r2 * bb2
                    E = b * qa1 + c * qa2
                    F = b * qb1 + c * qb2
                    G = a - d * qa1 * qb2
                    H = a - d * qa2 * qb1
                    D = E * F + G * H * p2
                    R = ((b * qa1 - c * qa2) * F - (a + d * qa1 * qb2) * H * p2) / D
                if average:
                    acc = acc + w[q] * R
                else:
                    Rr[tr, q, k] = w[q] * R
            if average:
                Rr[tr, 0, k] = acc


@njit(cache=True, nogil=True, inline="always")
def _add(acc, r, t, c, ts, dt, nt, vd, t0, ntab, inv):
    """acc[n] += r * table(u_n), u_n = base + n step = table index of (ts + n dt - t) c, for the n
    inside the table.

    u is monotone in n, so the taps inside the table form one range: a superset [n0, n1] is trimmed
    with the same arithmetic (the decisions are those of the numpy path's per-tap test) and the loop
    over the taps has no branch."""
    step = dt * c * inv
    base = ((ts - t) * c - t0) * inv
    n0 = max(int(math.floor((t + t0 / c - ts) / dt)) - 1, 0)
    n1 = min(int(math.ceil((t + (t0 + ntab / inv) / c - ts) / dt)) + 1, nt - 1)
    while n0 <= n1:
        if base + n0 * step >= 0.0:
            break
        n0 += 1
    while n1 >= n0:
        if base + n1 * step < ntab:
            break
        n1 -= 1
    for n in range(n0, n1 + 1):
        u = base + n * step
        i = int(u)
        f = u - i
        acc[n] += r * (vd[i, 0] + f * vd[i, 1])


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def conv_uniform(tk, Rr, Ri, has_imag, cq, wvd, w_t0, w_n, hvd, h_t0, h_n, inv, t_start, dt, nt, polarity, out):
    """Exact-placement 1D synthesis on the uniform axis ``t_start + n dt`` (see conv1d.py)."""
    ntr, nq, nint = Rr.shape
    for tr in prange(ntr):
        acc = np.zeros(nt)
        for k in range(nint):
            t = tk[tr, k]
            for q in range(nq):
                c = cq[q]
                r = Rr[tr, q, k]
                if r != 0.0:
                    _add(acc, r, t, c, t_start, dt, nt, wvd, w_t0, w_n, inv)
                if has_imag:
                    ri = Ri[tr, q, k]
                    if ri != 0.0:
                        _add(acc, ri, t, c, t_start, dt, nt, hvd, h_t0, h_n, inv)
        for n in range(nt):
            out[tr, n] = acc[n] * polarity


@njit(cache=True, nogil=True, inline="always")
def _range(tz, lo, hi):
    """A superset [n0, n1] of the indices with lo <= tz[n] <= hi (tz ascending)."""
    m = tz.shape[0]
    a, b = 0, m
    while a < b:  # first index with tz >= lo
        h = (a + b) // 2
        if tz[h] < lo:
            a = h + 1
        else:
            b = h
    n0 = max(a - 1, 0)
    a2, b2 = a, m
    while a2 < b2:  # first index with tz > hi
        h = (a2 + b2) // 2
        if tz[h] <= hi:
            a2 = h + 1
        else:
            b2 = h
    n1 = min(a2, m - 1)
    return n0, n1


@njit(cache=True, nogil=True, inline="always")
def _add_at(acc, r, t, c, tz, vd, t0, ntab, inv):
    n0, n1 = _range(tz, t + t0 / c, t + (t0 + ntab / inv) / c)
    while n0 <= n1:  # trim to the taps inside the table (u monotone in n, as tz ascends)
        if ((tz[n0] - t) * c - t0) * inv >= 0.0:
            break
        n0 += 1
    while n1 >= n0:
        if ((tz[n1] - t) * c - t0) * inv < ntab:
            break
        n1 -= 1
    for n in range(n0, n1 + 1):
        u = ((tz[n] - t) * c - t0) * inv
        i = int(u)
        f = u - i
        acc[n] += r * (vd[i, 0] + f * vd[i, 1])


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def conv_at(tk, Rr, Ri, has_imag, cq, wvd, w_t0, w_n, hvd, h_t0, h_n, inv, tz, polarity, out):
    """The same synthesis evaluated at per-trace output times ``tz`` (ascending; depth output)."""
    ntr, nq, nint = Rr.shape
    nz = tz.shape[1]
    for tr in prange(ntr):
        acc = np.zeros(nz)
        row = tz[tr]
        for k in range(nint):
            t = tk[tr, k]
            for q in range(nq):
                c = cq[q]
                r = Rr[tr, q, k]
                if r != 0.0:
                    _add_at(acc, r, t, c, row, wvd, w_t0, w_n, inv)
                if has_imag:
                    ri = Ri[tr, q, k]
                    if ri != 0.0:
                        _add_at(acc, ri, t, c, row, hvd, h_t0, h_n, inv)
        for n in range(nz):
            out[tr, n] = acc[n] * polarity


# ---------------------------------------------------------------------------------------------- layers
LAYER_BLOCK = 256  # rows per parallel task (scratch arrays allocated once per block)


@njit(cache=True, nogil=True, inline="always")
def _cell_of(cm, has_cm, ci, cj, tt, k, nj, nlay):
    """(i, j, layer, none) of segment k of trace tt: the cell map's cell (cell 0 for -1, flagged), else
    layer k of the trace's column."""
    if has_cm:
        c = cm[tt, k]
        none = c < 0
        if none:
            c = 0
        i = c // (nj * nlay)
        r = c - i * (nj * nlay)
        j = r // nlay
        return i, j, r - j * nlay, none
    return ci[tt], cj[tt], k, False


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def layers_build(rows, zi, cm, has_cm, ci, cj, nj, nlay, vp, vs, rho, act, has_act, fill_mode, fvp, fvs, frho,
                 above, has_above, below, has_below, outside, has_out, vob, twt, use_vob, z_datum, t_datum, h_min,
                 t, z, ev, es, er, v_above, valid, cnt):
    """``Earth.layers`` (earth.py, the numpy reference) for the traces ``rows``, row by row with the same
    operations: gather (cell map or column), missing / bad / thin flags, fill (0 none: only thin cells can
    be missing, 1 copy, 2 background), empty traces, half-spaces, thin-cell merge, times (a running sum in
    the order of ``np.cumsum``). ``cnt[r]`` = (bad cells, missing cells needing a fill, thin cells, outside)."""
    n = rows.shape[0]
    nk = z.shape[1] - 1
    nblk = (n + LAYER_BLOCK - 1) // LAYER_BLOCK
    for blk in prange(nblk):
        ok = np.empty(nk, dtype=np.bool_)
        thin = np.empty(nk, dtype=np.bool_)
        for r in range(blk * LAYER_BLOCK, min(n, (blk + 1) * LAYER_BLOCK)):
            tt = rows[r]
            vr = True
            for k in range(nk + 1):
                zz = float(zi[tt, k])
                z[r, k] = zz
                if not np.isfinite(zz):
                    vr = False
            nbad = 0
            nneed = 0
            anymiss = False
            for k in range(nk):
                i, j, kc, none = _cell_of(cm, has_cm, ci, cj, tt, k, nj, nlay)
                a = float(vp[i, j, kc])
                b = float(vs[i, j, kc])
                d = float(rho[i, j, kc])
                m = not (np.isfinite(a) and np.isfinite(b) and np.isfinite(d))
                if none:
                    m = True
                if has_act and not act[i, j, kc]:
                    m = True
                ok[k] = not m
                if m:
                    anymiss = True
                elif a <= 0.0 or b < 0.0 or d <= 0.0:
                    nbad += 1
                ev[r, k + 1] = a
                es[r, k + 1] = b
                er[r, k + 1] = d
                th = (z[r, k + 1] - z[r, k] < h_min) and vr
                thin[k] = th
                if m and not th and vr:
                    nneed += 1
            if anymiss:
                if fill_mode <= 1:  # nearest valid cell above, else below; none: the spare half-space
                    first = -1
                    for k in range(nk):
                        if ok[k]:
                            first = k
                            break
                    if first < 0:
                        if has_above or has_below:
                            for k in range(nk):
                                if has_above:
                                    ev[r, k + 1] = above[0, tt]
                                    es[r, k + 1] = above[1, tt]
                                    er[r, k + 1] = above[2, tt]
                                else:
                                    ev[r, k + 1] = below[0, tt]
                                    es[r, k + 1] = below[1, tt]
                                    er[r, k + 1] = below[2, tt]
                        else:
                            vr = False
                    else:
                        last = first
                        for k in range(nk):
                            if ok[k]:
                                last = k
                            else:
                                src = last if last <= k else first
                                ev[r, k + 1] = ev[r, src + 1]
                                es[r, k + 1] = es[r, src + 1]
                                er[r, k + 1] = er[r, src + 1]
                else:  # background medium
                    for k in range(nk):
                        if not ok[k]:
                            i, j, kc, none = _cell_of(cm, has_cm, ci, cj, tt, k, nj, nlay)
                            ev[r, k + 1] = float(fvp[i, j, kc])
                            es[r, k + 1] = float(fvs[i, j, kc])
                            er[r, k + 1] = float(frho[i, j, kc])
            nthin = 0
            if not vr:
                if has_out and outside[tt]:
                    cnt[r, 3] = 1
                for k in range(nk + 1):
                    z[r, k] = 0.0
                for k in range(nk):
                    thin[k] = False
            else:
                for k in range(nk):
                    if thin[k]:
                        nthin += 1
            cnt[r, 0] = nbad
            cnt[r, 1] = nneed
            cnt[r, 2] = nthin
            # half-spaces
            if has_above:
                ev[r, 0] = above[0, tt]
                es[r, 0] = above[1, tt]
                er[r, 0] = above[2, tt]
            if has_below:
                ev[r, nk + 1] = below[0, tt]
                es[r, nk + 1] = below[1, tt]
                er[r, nk + 1] = below[2, tt]
            if not has_above:  # the first thick cell continues upwards
                src = -1
                for k in range(nk):
                    if not thin[k]:
                        src = k + 1
                        break
                if src < 0:
                    src = nk + 1 if has_below else nk
                ev[r, 0] = ev[r, src]
                es[r, 0] = es[r, src]
                er[r, 0] = er[r, src]
            if nthin:  # thin cells take the medium of the nearest thicker one above
                for k in range(nk):
                    if thin[k]:
                        ev[r, k + 1] = ev[r, k]
                        es[r, k + 1] = es[r, k]
                        er[r, k + 1] = er[r, k]
            if not has_below:
                ev[r, nk + 1] = ev[r, nk]
                es[r, nk + 1] = es[r, nk]
                er[r, nk + 1] = er[r, nk]
            if not vr:
                for k in range(nk + 2):
                    ev[r, k] = 1.0
                    es[r, k] = 1.0
                    er[r, k] = 1.0
            # times
            if use_vob:
                vb = vob[tt]
                tc = t_datum + 2.0 * (z[r, 0] - z_datum) / vb
                v_above[r] = vb
            else:
                tc = twt[tt]
                v_above[r] = 2.0 * (z[r, 0] - z_datum) / (tc - t_datum)
            t[r, 0] = tc
            for k in range(nk):
                tc = tc + 2.0 * (z[r, k + 1] - z[r, k]) / ev[r, k + 1]
                t[r, k + 1] = tc
            if not vr:
                for k in range(nk + 1):
                    t[r, k] = 0.0
            valid[r] = vr


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def shift_build(t_base, t_own, t_datum, t_start, dt, nt, out):
    """``earth.shift_on_axis`` (the numpy reference) row by row with the same operations: the segment of
    every output sample from ``ceil((t_base - t_start) / dt)`` counts, then the same interpolation."""
    n, K = t_base.shape
    for r in prange(n):
        cnt = np.zeros(nt + 1, dtype=np.int64)
        for k in range(K):
            f = np.ceil((t_base[r, k] - t_start) / dt)
            if np.isnan(f):
                fi = nt
            elif f < 0.0:
                fi = 0
            elif f > nt:
                fi = nt
            else:
                fi = int(f)
            cnt[fi] += 1
        seg = -1
        top = t_own[r, 0] - t_base[r, 0]
        tb0 = t_base[r, 0]
        last = t_own[r, K - 1] - t_base[r, K - 1]
        for i in range(nt):
            seg += cnt[i]
            tq = t_start + float(i) * dt
            if seg < 0:
                if tq > t_datum:
                    if tb0 > t_datum:
                        out[r, i] = top * (tq - t_datum) / (tb0 - t_datum)
                    else:
                        out[r, i] = top
                else:
                    out[r, i] = 0.0
            elif seg >= K - 1:
                out[r, i] = last
            else:
                t0 = t_base[r, seg]
                t1 = t_base[r, seg + 1]
                d0 = t_own[r, seg] - t0
                if t1 > t0:
                    d1 = t_own[r, seg + 1] - t1
                    out[r, i] = d0 + (d1 - d0) * (tq - t0) / (t1 - t0)
                else:
                    out[r, i] = d0


# ---------------------------------------------------------------------------------------------- grid lines
@njit(cache=True, nogil=True, inline="always")
def _after(p, q, zz, kk, cc, depth_first):
    """Whether crossing p sorts after crossing q: by (depth, interface, column) or (interface, depth, column)."""
    if depth_first:
        if zz[p] != zz[q]:
            return zz[p] > zz[q]
        if kk[p] != kk[q]:
            return kk[p] > kk[q]
    else:
        if kk[p] != kk[q]:
            return kk[p] > kk[q]
        if zz[p] != zz[q]:
            return zz[p] > zz[q]
    return cc[p] > cc[q]


@njit(cache=True, nogil=True, parallel=True)
def line_sort(o, start, cnt, zz, kk, cc, depth_first):
    """Sort the crossings of every line (``o[start[s]:start[s] + cnt[s]]``, indices into zz, kk, cc) in place,
    stable insertion sort (the lines' crossings arrive nearly ordered): the order of ``np.lexsort`` with the
    line as the primary key (gridmap.vertical_lines)."""
    for s in prange(start.shape[0]):
        a = start[s]
        for i in range(a + 1, a + cnt[s]):
            v = o[i]
            j = i - 1
            while j >= a and _after(o[j], v, zz, kk, cc, depth_first):
                o[j + 1] = o[j]
                j -= 1
            o[j + 1] = v


# ---------------------------------------------------------------------------------------------- psf
RESEED = 64  # = psf.RESEED


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def psf_dtft(tk, Rr, Ri, has_imag, t_o, df, s_lo, s_hi, J1, rows, out):
    """``out[q, j, rows[i]] = sum_k conj(R[i, q, k]) exp(-i 2 pi j df (tk[i, k] - t_o))`` over the
    interfaces with ``s_lo <= tk <= s_hi`` and a nonzero coefficient (psf.dtft_numpy). The exponentials
    by recurrence over j, re-seeded with cos / sin every RESEED steps; the zero-frequency bin keeps only
    the real parts (the Hilbert part has no zero-frequency content)."""
    n, ns, ni = Rr.shape
    for i in prange(n):
        act = np.empty(ni, dtype=np.int64)
        na = 0
        for k in range(ni):
            t = tk[i, k]
            if t < s_lo or t > s_hi:
                continue
            nz = False
            for q in range(ns):
                if Rr[i, q, k] != 0.0 or (has_imag and Ri[i, q, k] != 0.0):
                    nz = True
            if nz:
                act[na] = k
                na += 1
        tau = np.empty(na)
        er = np.empty(na)
        ei = np.empty(na)
        sr = np.empty(na)
        si = np.empty(na)
        rr = np.empty((na, ns))
        rim = np.empty((na, ns))
        for a in range(na):
            k = act[a]
            tau[a] = tk[i, k] - t_o
            w = -2.0 * math.pi * df * tau[a]
            sr[a] = math.cos(w)
            si[a] = math.sin(w)
            er[a] = 1.0
            ei[a] = 0.0
            for q in range(ns):
                rr[a, q] = Rr[i, q, k]
                rim[a, q] = Ri[i, q, k] if has_imag else 0.0
        accr = np.empty(ns)
        acci = np.empty(ns)
        row = rows[i]
        for j in range(J1):
            if j > 0:
                if j % RESEED == 0:
                    fj = j * df
                    for a in range(na):
                        w = -2.0 * math.pi * fj * tau[a]
                        er[a] = math.cos(w)
                        ei[a] = math.sin(w)
                else:
                    for a in range(na):
                        x = er[a] * sr[a] - ei[a] * si[a]
                        ei[a] = er[a] * si[a] + ei[a] * sr[a]
                        er[a] = x
            for q in range(ns):
                accr[q] = 0.0
                acci[q] = 0.0
            for a in range(na):
                e1 = er[a]
                e2 = ei[a]
                for q in range(ns):
                    r = rr[a, q]
                    accr[q] += r * e1
                    acci[q] += r * e2
                if has_imag:
                    for q in range(ns):
                        r = rim[a, q]
                        accr[q] += r * e2
                        acci[q] -= r * e1
            for q in range(ns):
                out[q, j, row] = complex(accr[q], 0.0 if j == 0 else acci[q])


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def psf_filter(F, kh, fj, cq, v, wtab, inv_dfw, dipcorr, tan_lo, tan_hi, phi0, inv_tap, A, use_A, out):
    """``out[b] = sum_q H_q(k, f_b) F[q, b]`` with ``H = W(f / (c_q cos phi)) / (c_q cos phi) A(phi)``
    (times cos phi without the dip correction), ``tan phi = v k_h / (4 pi f)``; ``W`` read from ``wtab``
    by 4-point cubic Lagrange (psf.filter_numpy, the same arithmetic)."""
    nq, nb, npx, npy = F.shape
    nW = wtab.shape[0]
    for r in prange(nb * npx):
        b = r // npx
        ix = r - b * npx
        f = fj[b]
        for iy in range(npy):
            k = kh[ix, iy]
            if f > 0.0:
                t = (v * k) / (4.0 * math.pi * f)
            elif k == 0.0:
                t = 0.0
            else:
                out[b, ix, iy] = 0.0
                continue
            if use_A:
                a = A[b, ix, iy]
            elif t <= tan_lo[ix, iy]:
                a = 1.0
            elif t >= tan_hi[ix, iy]:
                a = 0.0
            else:
                a = 0.5 * (1.0 + math.cos((math.atan(t) - phi0[ix, iy]) * inv_tap[ix, iy]))
            if a == 0.0:
                out[b, ix, iy] = 0.0
                continue
            cphi = 1.0 / math.sqrt(1.0 + t * t)
            accr = 0.0
            acci = 0.0
            for q in range(nq):
                c = cq[q] * cphi
                x = f / c * inv_dfw + 1.0
                m = int(math.floor(x))
                if m < 1 or m + 2 >= nW:
                    continue
                u = x - m
                um1 = u - 1.0
                up1 = u + 1.0
                um2 = u - 2.0
                c0 = -u * um1 * um2 * (1.0 / 6.0)
                c1 = up1 * um1 * um2 * 0.5
                c2 = -up1 * u * um2 * 0.5
                c3 = up1 * u * um1 * (1.0 / 6.0)
                W = c0 * wtab[m - 1] + c1 * wtab[m] + c2 * wtab[m + 1] + c3 * wtab[m + 2]
                h = a / c
                if not dipcorr:
                    h = h * cphi
                z = F[q, b, ix, iy]
                hr = W.real * h
                hi = W.imag * h
                accr += hr * z.real - hi * z.imag
                acci += hr * z.imag + hi * z.real
            out[b, ix, iy] = complex(accr, acci)


def build():
    from logatlas.kernels import one_at_a_time

    zoe, cu, ca = one_at_a_time(zoe_stack), one_at_a_time(conv_uniform), one_at_a_time(conv_at)
    # one tiny call each: compiles (or loads from the disk cache) and checks the result
    vp = np.array([[2500.0, 4000.0]])
    vs = np.array([[1200.0, 2200.0]])
    rho = np.array([[2.3, 2.6]])
    Rr = np.empty((1, 1, 1))
    flag = np.zeros((1, 1), dtype=np.bool_)
    near = np.zeros((1, 1), dtype=np.bool_)
    zoe(vp, vs, rho, np.array([0.0]), np.array([1.0]), True, Rr, flag, True, 0.5, 0.7, near)
    assert abs(Rr[0, 0, 0] - (4000 * 2.6 - 2500 * 2.3) / (4000 * 2.6 + 2500 * 2.3)) < 1e-12
    assert near[0, 0]  # critical angle 38.7 deg: sin = 0.625
    tab = np.array([[0.0, 1.0], [1.0, -1.0], [0.0, 0.0], [0.0, 0.0]])  # (value, difference)
    out = np.empty((1, 4), dtype=np.float32)
    tk = np.array([[0.002]])
    one = np.ones((1, 1, 1))
    cu(tk, one, one, False, np.array([1.0]), tab, -0.001, 3, tab, -0.001, 3, 1000.0, 0.0, 0.001, 4, 1.0, out)
    assert out[0, 2] == 1.0 and out[0, 1] == 0.0
    ca(tk, one, one, False, np.array([1.0]), tab, -0.001, 3, tab, -0.001, 3, 1000.0,
       np.array([[0.0, 0.001, 0.002, 0.003]]), 1.0, out)
    assert out[0, 2] == 1.0
    pd, pf = one_at_a_time(psf_dtft), one_at_a_time(psf_filter)
    D = np.zeros((1, 3, 1), dtype=np.complex128)
    pd(np.array([[0.25]]), np.array([[[0.5]]]), np.array([[[0.0]]]), False, 0.0, 1.0, 0.0, 1.0, 3,
       np.array([0]), D)
    assert abs(D[0, 1, 0] - 0.5 * np.exp(-0.5j * np.pi)) < 1e-15 and D[0, 0, 0] == 0.5
    one = np.ones((1, 1))
    o = np.zeros((1, 1, 1), dtype=np.complex128)
    tab = np.array([1.0, 1.0, 1.0, 1.0, 1.0, 1.0], dtype=np.complex128)
    pf(np.ones((1, 1, 1, 1), dtype=np.complex128), np.zeros((1, 1)), np.array([1.0]), np.array([1.0]), 3000.0,
       tab, 1.0, True, one, one * 2, one * 0.5, one, np.zeros((1, 1, 1)), False, o)
    assert abs(o[0, 0, 0] - 1.0) < 1e-15
    lb = one_at_a_time(layers_build)
    i1 = np.zeros(1, dtype=np.int64)
    f3 = np.full((1, 1, 2), 2000.0)
    b3 = np.ones((1, 1, 1), dtype=np.bool_)
    h3 = np.ones((3, 1))
    t2, z2 = np.empty((1, 3)), np.empty((1, 3))
    e2 = [np.empty((1, 4)) for _ in range(3)]
    va, vd, cn = np.empty(1), np.empty(1, dtype=np.bool_), np.zeros((1, 4), dtype=np.int64)
    lb(i1, np.array([[0.0, 10.0, 30.0]]), np.zeros((1, 2), dtype=np.int64), False, i1, i1, 1, 2, f3, f3, f3, b3,
       False, 1, f3, f3, f3, h3, True, h3, True, np.zeros(1, dtype=np.bool_), False, np.full(1, 2000.0), np.zeros(1),
       True, 0.0, 0.0, 0.01, t2, z2, e2[0], e2[1], e2[2], va, vd, cn)
    assert abs(t2[0, 2] - 0.03) < 1e-15 and vd[0]
    sb = one_at_a_time(shift_build)
    o = np.empty((1, 3))
    sb(np.array([[1.0, 1.1]]), np.array([[1.0, 1.2]]), 0.0, 0.95, 0.1, 3, o)
    assert o[0, 0] == 0.0 and abs(o[0, 1] - 0.05) < 1e-12 and abs(o[0, 2] - 0.1) < 1e-12
    ls = one_at_a_time(line_sort)
    o = np.array([2, 0, 1], dtype=np.int64)
    ls(o, np.array([0]), np.array([3]), np.array([5.0, 3.0, 4.0]), np.array([0, 1, 2], dtype=np.int32),
       np.zeros(3, dtype=np.int64), True)
    assert list(o) == [1, 2, 0]
    return {"zoe_stack": zoe, "conv_uniform": cu, "conv_at": ca, "psf_dtft": pd, "psf_filter": pf,
            "layers_build": lb, "shift_build": sb, "line_sort": ls}
