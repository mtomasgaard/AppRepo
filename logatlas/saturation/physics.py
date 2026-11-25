"""Capillary pressure, buoyancy and the Leverett J-function: constants and unit handling.

Everything in LogAtlas is metric: depths and heights in metres, densities in
kg/m3 (reservoir conditions), capillary pressure in **bar**, permeability in
**mD**, porosity as a fraction and interfacial tension x cos(contact angle) in
**mN/m** (numerically equal to dyne/cm). The helpers at the bottom convert to
and from oil-field units for people who think in psi and ft.

Capillary pressure from buoyancy
--------------------------------
At a height ``h`` above the free-water level (FWL, where Pc = 0) the pressure
difference between the hydrocarbon and the water phase is::

    Pc = (rho_w - rho_hc) * g * h            [Pa, with kg/m3, m/s2, m]

The Leverett J-function
-----------------------
Leverett (1941) made capillary pressure dimensionless with the interfacial
tension and a pore-radius proxy sqrt(k/phi)::

    J = Pc * sqrt(k / phi) / (sigma * cos(theta))        [SI: Pa, m2, N/m]

In practical units a constant appears. With Pc in bar, k in mD and
sigma cos(theta) in mN/m::

    J = 3.141534 * Pc * sqrt(k / phi) / (sigma cos(theta))

because 1 bar * sqrt(1 mD) / (1 mN/m) = 1e5 * sqrt(9.869233e-16) / 1e-3. Its
inverse, 0.318316, is the unit constant of Eclipse's ``JFUNC`` keyword in
METRIC units; in FIELD units (psi, mD, dyne/cm) the same derivation gives
J = 0.216601 * Pc * sqrt(k/phi) / (sigma cos(theta)), inverse 4.61678 (the
JFUNC FIELD constant). Many textbooks print 0.21645, a rounding from older
conversion factors that differs by 0.07 %; LogAtlas uses the exact value so
that J tables exported for a simulator mean the same thing there.
"""

from __future__ import annotations

import math

import numpy as np

G = 9.80665  # standard gravity, m/s2
MILLIDARCY_M2 = 9.869233e-16  # 1 mD in m2
BAR_PA = 1.0e5
PSI_PA = 6894.757293168
ATM_PA = 101325.0
FT_M = 0.3048

# J = J_CONSTANT * Pc * sqrt(k[mD] / phi) / (sigma cos(theta) [mN/m])
J_CONSTANT_BAR = BAR_PA * math.sqrt(MILLIDARCY_M2) / 1.0e-3  # 3.141534...  (Pc in bar)
J_CONSTANT_PSI = PSI_PA * math.sqrt(MILLIDARCY_M2) / 1.0e-3  # 0.216601...  (Pc in psi)
J_CONSTANT_ATM = ATM_PA * math.sqrt(MILLIDARCY_M2) / 1.0e-3  # 3.183162...  (Pc in atm)

# The constants of the Eclipse / OPM JFUNC keyword, Pc = J * sigma * sqrt(phi / k) * U:
JFUNC_METRIC = 1.0 / J_CONSTANT_BAR  # 0.318316 (bar)
JFUNC_FIELD = 1.0 / J_CONSTANT_PSI  # 4.61678  (psi)
JFUNC_LAB = 1.0 / J_CONSTANT_ATM  # 0.314153 (atm)

# Volume reporting conversions (exact definitions: 1 bbl = 0.158987294928 m3, 1 ft = 0.3048 m)
STB_PER_SM3 = 1.0 / 0.158987294928  # 6.28981 stb per Sm3
SCF_PER_SM3 = 1.0 / FT_M**3  # 35.3147 scf per Sm3 (volume only; standard conditions differ slightly)

# Typical interfacial tension x cos(contact angle), mN/m, for converting laboratory
# capillary pressure to reservoir conditions (Core Laboratories' widely used table).
LAB_SYSTEMS = {
    "air-mercury": {"sigma": 480.0, "thetaDeg": 140.0, "sigmaCos": 367.0},
    "air-brine": {"sigma": 72.0, "thetaDeg": 0.0, "sigmaCos": 72.0},
    "oil-brine (laboratory)": {"sigma": 48.0, "thetaDeg": 30.0, "sigmaCos": 42.0},
    "oil-water (reservoir)": {"sigma": 30.0, "thetaDeg": 30.0, "sigmaCos": 26.0},
    "gas-water (reservoir)": {"sigma": 50.0, "thetaDeg": 0.0, "sigmaCos": 50.0},
}


def capillary_pressure(height, delta_rho):
    """Pc in bar at ``height`` (m) above the FWL for a density contrast ``delta_rho`` (kg/m3)."""
    return np.asarray(delta_rho, dtype=float) * G * np.asarray(height, dtype=float) / BAR_PA


def height_from_pc(pc_bar, delta_rho):
    """Height above the FWL (m) at which the buoyancy pressure equals ``pc_bar``."""
    return np.asarray(pc_bar, dtype=float) * BAR_PA / (np.asarray(delta_rho, dtype=float) * G)


def leverett_j(pc_bar, perm_md, porosity, sigma_cos):
    """Dimensionless Leverett J from Pc (bar), k (mD), porosity (fraction) and
    sigma cos(theta) (mN/m). NaN where k or porosity is not positive."""
    pc = np.asarray(pc_bar, dtype=float)
    k = np.asarray(perm_md, dtype=float)
    phi = np.asarray(porosity, dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        rq = np.where((k > 0) & (phi > 0), np.sqrt(k / phi), np.nan)
    return J_CONSTANT_BAR * pc * rq / np.asarray(sigma_cos, dtype=float)


def pc_from_j(j, perm_md, porosity, sigma_cos):
    """Capillary pressure (bar) for a J value: the JFUNC relation with the METRIC constant."""
    k = np.asarray(perm_md, dtype=float)
    phi = np.asarray(porosity, dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.asarray(j, dtype=float) * np.asarray(sigma_cos, dtype=float) * np.sqrt(phi / k) * JFUNC_METRIC


def lab_to_reservoir_pc(pc_lab, sigma_cos_lab, sigma_cos_res):
    """Convert laboratory capillary pressure to the reservoir fluid system.

    ``Pc_res = Pc_lab * (sigma cos theta)_res / (sigma cos theta)_lab``. The
    pore geometry is assumed unchanged between laboratory and reservoir stress
    (no stress correction is applied here).
    """
    return np.asarray(pc_lab, dtype=float) * float(sigma_cos_res) / float(sigma_cos_lab)


def gradient_bar_per_m(density):
    """Static pressure gradient (bar/m) of a fluid of ``density`` kg/m3."""
    return np.asarray(density, dtype=float) * G / BAR_PA


def density_from_gradient(gradient_bar_per_m_):
    """Fluid density (kg/m3) from a pressure gradient in bar/m (e.g. from formation-pressure tests)."""
    return np.asarray(gradient_bar_per_m_, dtype=float) * BAR_PA / G


def psi_per_ft_to_density(gradient_psi_per_ft):
    """Fluid density (kg/m3) from a gradient in psi/ft: 0.433 psi/ft is fresh water (999 kg/m3)."""
    return np.asarray(gradient_psi_per_ft, dtype=float) * PSI_PA / FT_M / G


def bar_to_psi(p):
    return np.asarray(p, dtype=float) * BAR_PA / PSI_PA


def psi_to_bar(p):
    return np.asarray(p, dtype=float) * PSI_PA / BAR_PA
