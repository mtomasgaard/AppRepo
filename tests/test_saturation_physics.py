"""Units and constants of capillary pressure and the Leverett J-function, against hand-computed
values and the published constants of the Eclipse JFUNC keyword."""

from __future__ import annotations

import math

import numpy as np
import pytest

from logatlas.saturation import physics as ph


def test_j_constants_from_first_principles():
    # SI definition: J = Pc[Pa] * sqrt(k[m2] / phi) / (sigma cos(theta) [N/m]); 1 mD = 9.869233e-16 m2
    root_md = math.sqrt(9.869233e-16)
    assert ph.J_CONSTANT_BAR == pytest.approx(1.0e5 * root_md / 1.0e-3, rel=1e-12)
    assert ph.J_CONSTANT_BAR == pytest.approx(3.141534, rel=1e-6)
    assert ph.J_CONSTANT_PSI == pytest.approx(6894.757 * root_md / 1.0e-3, rel=1e-7)
    assert ph.J_CONSTANT_PSI == pytest.approx(0.216601, rel=1e-5)
    # the textbook 0.21645 is the same constant from rounded conversion factors (0.07 % apart)
    assert abs(ph.J_CONSTANT_PSI / 0.21645 - 1) < 1e-3


def test_constants_are_the_eclipse_jfunc_constants():
    # Eclipse / OPM JFUNC: Pc = J * ST * (PORO/PERM)^0.5 * U, U = 0.318316 (METRIC), 4.61678 (FIELD), 0.314153 (LAB)
    assert ph.JFUNC_METRIC == pytest.approx(0.318316, abs=5e-7)
    assert ph.JFUNC_FIELD == pytest.approx(4.61678, abs=5e-6)
    assert ph.JFUNC_LAB == pytest.approx(0.314153, abs=5e-7)


def test_capillary_pressure_from_buoyancy():
    # 100 m above the FWL with 300 kg/m3 contrast: 300 * 9.80665 * 100 Pa = 2.941995 bar
    assert ph.capillary_pressure(100.0, 300.0) == pytest.approx(2.941995, rel=1e-9)
    assert ph.height_from_pc(2.941995, 300.0) == pytest.approx(100.0, rel=1e-9)
    # oil-field cross-check: 0.433 psi/ft water against 0.33 psi/ft oil over 100 ft is 10.3 psi
    d_rho = ph.psi_per_ft_to_density(0.433) - ph.psi_per_ft_to_density(0.33)
    pc_psi = ph.bar_to_psi(ph.capillary_pressure(100 * ph.FT_M, d_rho))
    assert pc_psi == pytest.approx(10.3, rel=1e-9)
    # 0.433 psi/ft (fresh water): 0.433 * 6894.757 / 0.3048 / 9.80665 = 998.78 kg/m3
    assert ph.psi_per_ft_to_density(0.433) == pytest.approx(998.78, abs=0.01)
    assert ph.gradient_bar_per_m(1000.0) == pytest.approx(0.0980665)
    assert ph.density_from_gradient(0.0980665) == pytest.approx(1000.0)


def test_leverett_j_hand_computed_and_unit_independent():
    # Pc = 2 bar, k = 100 mD, phi = 0.25, sigma cos = 26 mN/m: sqrt(k/phi) = 20
    j = ph.leverett_j(2.0, 100.0, 0.25, 26.0)
    assert j == pytest.approx(3.1415335 * 2.0 * 20.0 / 26.0, rel=1e-7)
    # the same state in SI
    si = 2.0e5 * math.sqrt(100 * 9.869233e-16 / 0.25) / 26.0e-3
    assert j == pytest.approx(si, rel=1e-12)
    # and in field units with the field constant
    field = ph.J_CONSTANT_PSI * float(ph.bar_to_psi(2.0)) * 20.0 / 26.0
    assert j == pytest.approx(field, rel=1e-12)
    # inverse: the JFUNC relation gives the capillary pressure back
    assert ph.pc_from_j(j, 100.0, 0.25, 26.0) == pytest.approx(2.0, rel=1e-12)
    # no rock quality, no J
    assert np.isnan(ph.leverett_j(2.0, 0.0, 0.25, 26.0)) and np.isnan(ph.leverett_j(2.0, 10.0, 0.0, 26.0))


def test_j_scales_as_sqrt_k_over_phi():
    base = ph.leverett_j(1.0, 100.0, 0.2, 26.0)
    assert ph.leverett_j(1.0, 400.0, 0.2, 26.0) == pytest.approx(2 * base)
    assert ph.leverett_j(1.0, 100.0, 0.05, 26.0) == pytest.approx(2 * base)
    assert ph.leverett_j(1.0, 100.0, 0.2, 52.0) == pytest.approx(base / 2)


def test_lab_to_reservoir_conversion():
    # mercury injection (sigma cos = 367) to reservoir oil-water (26): Pc scales by 26/367
    assert ph.lab_to_reservoir_pc(100.0, 367.0, 26.0) == pytest.approx(100.0 * 26.0 / 367.0)
    hg = ph.LAB_SYSTEMS["air-mercury"]
    assert abs(hg["sigma"] * math.cos(math.radians(hg["thetaDeg"]))) == pytest.approx(hg["sigmaCos"], abs=1.0)
    # a J value does not care which fluid pair measured it
    j_lab = ph.leverett_j(ph.psi_to_bar(100.0), 50.0, 0.2, 367.0)
    j_res = ph.leverett_j(ph.lab_to_reservoir_pc(ph.psi_to_bar(100.0), 367.0, 26.0), 50.0, 0.2, 26.0)
    assert j_lab == pytest.approx(j_res)


def test_volume_unit_conversions():
    assert ph.STB_PER_SM3 == pytest.approx(6.28981, abs=1e-5)
    assert ph.SCF_PER_SM3 == pytest.approx(35.3147, abs=1e-4)
