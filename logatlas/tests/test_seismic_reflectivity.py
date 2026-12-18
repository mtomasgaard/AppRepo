"""Reflection coefficients (design.md 10, items 1-4) against independent oracles.

Oracle 1: the welded-interface boundary conditions solved as a 4x4 linear system, built from scratch
(research.md Appendix A.1, copied verbatim) - independent of the explicit formula.
Oracle 2: the reference numbers of research.md 1.2 / 1.4 (computed there with oracle 1, and the
bruges unit-test value).
"""

from __future__ import annotations

import numpy as np
import pytest

from logatlas.seismic import reflection as rf
from logatlas.seismic import rpp


# ---------------------------------------------------------------- research.md Appendix A.1 (verbatim)
def q(v, p, sign=+1):            # vertical slowness, evanescent branch Im q = sign * |.|
    x = 1.0 / v**2 - p**2
    return np.sqrt(x + 0j) if x >= 0 else sign * 1j * np.sqrt(-x)


def rpp_bc(a1, b1, r1, a2, b2, r2, th1, sign=+1):
    p = np.sin(th1) / a1
    qa1, qb1, qa2, qb2 = q(a1, p, sign), q(b1, p, sign), q(a2, p, sign), q(b2, p, sign)
    l1, m1, l2, m2 = r1*(a1**2-2*b1**2), r1*b1**2, r2*(a2**2-2*b2**2), r2*b2**2

    def wave(ux, uz, qz, lam, mu):  # [u_x, u_z, s_xz, s_zz] / (i omega)
        return np.array([ux, uz, mu*(p*uz + qz*ux), lam*p*ux + (lam+2*mu)*qz*uz])
    inc = wave(a1*p,  a1*qa1,  qa1, l1, m1)
    Rp  = wave(a1*p, -a1*qa1, -qa1, l1, m1)
    Rs  = wave(b1*qb1, b1*p,  -qb1, l1, m1)
    Tp  = wave(a2*p,  a2*qa2,  qa2, l2, m2)
    Ts  = wave(b2*qb2, -b2*p,  qb2, l2, m2)
    return np.linalg.solve(np.column_stack([Rp, Rs, -Tp, -Ts]), -inc)[0]
# ----------------------------------------------------------------------------------------------------


CASE_O = (3048.0, 1244.0, 2.40, 2438.0, 1626.0, 2.14)
CASE_H = (2500.0, 1200.0, 2.3, 4000.0, 2200.0, 2.6)


def test_zoeppritz_equals_boundary_condition_solve_random_media_both_branches():
    """Item 1: 3000 random media, 0-89 deg, pre- and post-critical; the A&R branch (Im q > 0)."""
    rng = np.random.default_rng(7)
    n = 3000
    a1 = rng.uniform(1500, 5000, n)
    a2 = a1 * rng.uniform(0.5, 2.0, n)
    b1 = a1 * rng.uniform(0.3, 0.65, n)
    b2 = a2 * rng.uniform(0.3, 0.65, n)
    r1 = rng.uniform(1.8, 2.8, n)
    r2 = r1 * rng.uniform(0.8, 1.25, n)
    th = rng.uniform(0, 89, n)
    R = rpp(a1, b1, r1, a2, b2, r2, th)
    ref = np.array([rpp_bc(*m, np.radians(t)) for *m, t in zip(a1, b1, r1, a2, b2, r2, th)])
    post = np.abs(ref.imag) > 0
    assert post.sum() > 300 and (~post).sum() > 300  # both branches exercised
    err = np.abs(R - ref)
    assert err.max() < 1e-13, err.max()
    # the other branch (Im q < 0) is the complex conjugate: what numpy's positive frequencies use
    refc = np.array([rpp_bc(*m, np.radians(t), sign=-1) for *m, t in zip(a1[post][:50], b1[post][:50], r1[post][:50],
                                                                        a2[post][:50], b2[post][:50], r2[post][:50],
                                                                        th[post][:50])])
    assert np.abs(np.conj(R[post][:50]) - refc).max() < 1e-13


@pytest.mark.parametrize("theta,expected", [(0, -0.16739), (10, -0.17487), (20, -0.19723), (30, -0.23442),
                                            (35, -0.25868), (40, -0.28692), (50, -0.35685)])
def test_case_O_reference_numbers(theta, expected):
    assert abs(rpp(*CASE_O, theta) - expected) < 5e-6


@pytest.mark.parametrize("theta,expected", [(0, 0.28793), (10, 0.27465), (20, 0.24134), (30, 0.22373),
                                            (35, 0.28397), (38.68, 0.89401), (40, 0.52374 - 0.66646j),
                                            (45, -0.23938 - 0.63453j), (50, -0.48735 - 0.40752j),
                                            (60, -0.65976 - 0.15746j)])
def test_case_H_reference_numbers_pre_and_post_critical(theta, expected):
    """research.md 1.2 (post-critical, A&R convention) and 1.4; the table is rounded to 5 decimals
    per component, so each component is within half a unit of the last decimal."""
    d = rpp(*CASE_H, theta) - expected
    assert abs(np.real(d)) <= 5e-6 and abs(np.imag(d)) <= 5e-6


def test_bruges_unit_test_case_B():
    assert abs(rpp(12250.0, 6200.0, 2.66, 11600.0, 6650.0, 2.34, 40.0) - (-0.112236)) < 5e-7


AVO = {  # class: upper, lower, A, B, R(0, 10, 20, 30, 40)  (research.md 1.4)
    "I": ((3000, 1400, 2.40), (3600, 2100, 2.35), 0.0804, -0.3472, (0.08046, 0.07095, 0.04433, 0.00718, -0.02410)),
    "II": ((3000, 1400, 2.40), (3150, 1900, 2.25), -0.0079, -0.2875, (-0.00787, -0.01557, -0.03777, -0.07171, -0.11250)),
    "III": ((3000, 1400, 2.40), (2500, 1600, 2.10), -0.1576, -0.1702, (-0.15663, -0.16086, -0.17379, -0.19624, -0.23030)),
    "IV": ((3240, 1620, 2.34), (2300, 1150, 2.12), -0.2190, 0.2190, (-0.21718, -0.21074, -0.19343, -0.17131, -0.15443)),
}


@pytest.mark.parametrize("cls", list(AVO))
def test_avo_class_table(cls):
    up, lo, A, B, Rs = AVO[cls]
    R = rpp(*up, *lo, np.array([0, 10, 20, 30, 40.0]))
    assert np.abs(R - np.array(Rs)).max() < 5e-6
    a, b, _ = rf.shuey_terms(*up, *lo)
    assert abs(a - A) < 5e-5 and abs(b - B) < 5e-5


def test_zoeppritz_simple_properties():
    th = np.radians(np.linspace(0, 89, 50))
    s = np.sin(th)
    m = (3000.0, 1500.0, 2.4)
    R, post = rf.zoeppritz_real(*m, *m, s)
    assert np.all(R == 0.0) and not post.any()  # identical media: exactly 0
    assert rpp(*CASE_O, 0.0) == -rpp(*CASE_O[3:], *CASE_O[:3], 0.0)  # swap: sign flip at normal incidence
    # continuity at the P critical angle (square-root branch point)
    tc = np.degrees(np.arcsin(CASE_H[0] / CASE_H[3]))
    Rc = rpp(*CASE_H, tc)
    for d in (1e-9, 1e-11):
        assert abs(rpp(*CASE_H, tc - d) - Rc) < 1e-4 and abs(rpp(*CASE_H, tc + d) - Rc) < 1e-4
    # (R(38.68 deg) = 0.89401 is in the table above; R rises like sqrt(theta_c - theta) to the critical angle)


def test_normal_incidence_all_methods():
    """Item 2. Exact and 'normal' = (Z2 - Z1)/(Z2 + Z1). The linear forms give 1/2 (dVp/Vp + drho/rho)
    instead, which differs from the impedance ratio by the third-order term
    R_lin (r a / 4) / (1 + r a / 4), r = drho/rho, a = dVp/Vp (an identity, checked to 1e-15)."""
    rng = np.random.default_rng(3)
    for _ in range(200):
        a1, b1, r1 = rng.uniform(2000, 4000), rng.uniform(800, 2000), rng.uniform(2.0, 2.6)
        a2, b2, r2 = a1 * rng.uniform(0.7, 1.4), b1 * rng.uniform(0.7, 1.4), r1 * rng.uniform(0.85, 1.15)
        z = (r2 * a2 - r1 * a1) / (r2 * a2 + r1 * a1)
        for m in ("zoeppritz", "normal"):
            assert abs(rpp(a1, b1, r1, a2, b2, r2, 0.0, m) - z) < 1e-15
        r, a = (r2 - r1) / (0.5 * (r1 + r2)), (a2 - a1) / (0.5 * (a1 + a2))
        lin = 0.5 * (r + a)
        for m in ("aki-richards", "shuey", "shuey2"):
            v = rpp(a1, b1, r1, a2, b2, r2, 0.0, m)
            assert abs(v - lin) < 1e-15
            assert abs((v - z) - lin * (r * a / 4) / (1 + r * a / 4)) < 1e-15


def test_linear_forms_error_is_second_order_in_the_contrast():
    """Item 3: |R_lin - R_exact| ~ eps^2 for contrasts scaled by eps (log-log slope 2)."""
    a1, b1, r1 = 3000.0, 1500.0, 2.40
    eps = np.array([0.0125, 0.025, 0.05, 0.1])
    for th in (10.0, 20.0, 30.0):
        for m in ("aki-richards", "shuey"):
            err = []
            for e in eps:
                a2, b2, r2 = a1 * (1 + 0.10 * e / 0.1), b1 * (1 + 0.15 * e / 0.1), r1 * (1 - 0.05 * e / 0.1)
                err.append(abs(rpp(a1, b1, r1, a2, b2, r2, th, m) - rpp(a1, b1, r1, a2, b2, r2, th)))
            slope = np.polyfit(np.log(eps), np.log(err), 1)[0]
            assert 1.9 < slope < 2.1, (th, m, slope)
    # shuey2 drops C (tan^2 - sin^2), a first-order term: exactly that apart from shuey
    a2, b2, r2 = 3300.0, 1700.0, 2.3
    tb = rf._angles(np.float64(a1), np.float64(a2), np.sin(np.radians(30.0)))[2]
    C = 0.5 * (a2 - a1) / (0.5 * (a1 + a2))
    d = rpp(a1, b1, r1, a2, b2, r2, 30.0, "shuey") - rpp(a1, b1, r1, a2, b2, r2, 30.0, "shuey2")
    assert abs(d - C * (np.tan(tb) ** 2 - np.sin(tb) ** 2)) < 1e-15


def test_shuey_is_aki_richards_with_the_same_angle_and_means():
    """Item 4: Shuey's three terms with K^2 sin^2(tb) replaced by mean(Vs)^2 p^2 are Aki-Richards
    term by term (to 1e-14); the research table rows of A&R and of Shuey (at theta_1) are reproduced."""
    rng = np.random.default_rng(11)
    for _ in range(500):
        a1, b1, r1 = rng.uniform(2000, 4000), rng.uniform(800, 2000), rng.uniform(2.0, 2.6)
        a2, b2, r2 = a1 * rng.uniform(0.7, 1.3), b1 * rng.uniform(0.7, 1.3), r1 * rng.uniform(0.85, 1.15)
        th = np.radians(rng.uniform(1, 40))
        s = np.sin(th)
        if s * a2 / a1 >= 1:
            continue
        tb = rf._angles(a1, a2, s)[2]
        am, bm, rm, da, db, dr = rf._means(a1, b1, r1, a2, b2, r2)
        k = bm * bm * (s / a1) ** 2
        A, C = 0.5 * (da + dr), 0.5 * da
        shuey_ar = A + 0.5 * da * np.sin(tb) ** 2 - 2 * k * (dr + 2 * db) + C * (np.tan(tb) ** 2 - np.sin(tb) ** 2)
        ar = rf.aki_richards(a1, b1, r1, a2, b2, r2, s)
        assert abs(shuey_ar - ar) < 1e-14
    th = np.radians([0, 10, 20, 30, 35, 40, 50])
    s = np.sin(th)
    ar = rf.aki_richards(*CASE_O, s)
    assert np.abs(ar - [-0.16846, -0.17683, -0.20178, -0.24311, -0.27004, -0.30145, -0.38009]).max() < 5e-6
    sh = rf.shuey_at(*CASE_O, th)
    assert np.abs(sh - [-0.16846, -0.17881, -0.20995, -0.26271, -0.29823, -0.34125, -0.46061]).max() < 5e-6
    sh2 = rf.shuey_at(*CASE_O, np.radians([0, 10, 20, 30, 40]), terms=2)
    assert np.abs(sh2 - [-0.16846, -0.17871, -0.20822, -0.25344, -0.30891]).max() < 5e-6
    thh = np.radians([0, 10, 20, 30, 35])
    assert np.abs(rf.aki_richards(*CASE_H, np.sin(thh)) - [0.29199, 0.26820, 0.20929, 0.17314, 0.24367]).max() < 5e-6
    assert np.abs(rf.shuey_at(*CASE_H, thh) - [0.29199, 0.27774, 0.23942, 0.19122, 0.17129]).max() < 5e-6
    # beyond the critical angle the linear forms are undefined (NaN)
    assert np.isnan(rpp(*CASE_H, 45.0, "aki-richards")) and np.isnan(rpp(*CASE_H, 45.0, "shuey"))


def test_stack_reflectivity_average_and_postcritical_fixup():
    """interface_reflectivity: the weighted average over sub-angles equals the mean of rpp; complex
    entries carried in Ri; numpy and compiled paths give the same bits."""
    from logatlas import kernels

    vp = np.array([[2500.0, 4000.0, 3000.0, 3000.0], [3048.0, 2438.0, 2438.0, 2600.0]])
    vs = np.array([[1200.0, 2200.0, 1500.0, 1500.0], [1244.0, 1626.0, 1626.0, 1300.0]])
    rho = np.array([[2.3, 2.6, 2.4, 2.4], [2.40, 2.14, 2.14, 2.3]])
    th = np.radians([30.0, 40.0, 50.0])
    w = np.array([0.2, 0.5, 0.3])
    Rr, Ri, npost = rf.interface_reflectivity(vp, vs, rho, th, w, "zoeppritz", True)
    ref = sum(wq * rpp(vp[:, :-1], vs[:, :-1], rho[:, :-1], vp[:, 1:], vs[:, 1:], rho[:, 1:], np.degrees(t))
              for wq, t in zip(w, th))
    assert npost == 1  # only 2500 over 4000 (critical 38.7 deg) has a sub-angle beyond critical
    assert np.abs(Rr[:, 0] + 1j * Ri[:, 0] - ref).max() < 1e-15
    assert Rr[0, 0, 2] == 0.0 and Rr[1, 0, 1] == 0.0  # identical media: exactly 0
    k = kernels.require("seismic")
    if k is not None:
        for avg in (True, False):
            a = rf.interface_reflectivity(vp, vs, rho, th, w, "zoeppritz", avg)
            b = rf.interface_reflectivity(vp, vs, rho, th, w, "zoeppritz", avg, kernel=k["zoe_stack"])
            assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]) and a[2] == b[2]
    with pytest.raises(ValueError, match="critical"):
        rf.interface_reflectivity(vp, vs, rho, th, w, "aki-richards", True)


def test_cross_check_bruges_and_pylops_precritical():
    """Independent libraries agree pre-critically (research 1.1: 5 digits). Not used post-critically
    (research 1.2: bruges returns conj(R), pylops drops the imaginary part)."""
    bruges = pytest.importorskip("bruges")
    th = np.array([0.0, 10.0, 20.0, 30.0])
    ours = rpp(*CASE_O, th)
    theirs = np.real(bruges.reflection.zoeppritz_rpp(*CASE_O, th))
    assert np.abs(ours - theirs).max() < 1e-5
    ar = bruges.reflection.akirichards(*CASE_O, th)
    assert np.abs(rpp(*CASE_O, th, "aki-richards") - ar).max() < 1e-12
