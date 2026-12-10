"""Seismic forward modelling: from Vp, Vs, rho on a reservoir grid to angle-stack traces.

Engine only (arrays in, arrays out); imports numpy, scipy and, optionally, Numba through
``logatlas.kernels``. Design: ``docs/seismic/design.md``; methods, accuracy and limits:
``docs/seismic/methods.md``.

::

    import logatlas.seismic as seis

    geom = seis.TraceGeometry.from_zcorn(coords, zcorn, refine=(2, 2))
    earth = seis.Earth(geom, vp, vs, rho,                       # (..., ni, nj, nk)
                       above=(2600, 1200, 2.35), below=(2700, 1300, 2.40),
                       fill="copy", v_overburden=2000.0, step_axis=1)
    out = seis.synthesize(earth, seis.Wavelet.ricker(30), stacks=[(5, 15), (15, 25), (25, 35)],
                          dt=0.004)
    out.data      # (..., n_stack, nx, ny, nt) float32;  out.t, out.x, out.y, out.report

Method ``"psf"`` (the simulated prestack-depth-migrated image: the reflectivity filtered by a
resolution function with a dip-limited aperture, in vertical two-way time)::

    out = seis.synthesize(earth, seis.Wavelet.ricker(30), method="psf",
                          psf=seis.Illumination(max_dip=45, taper=5), stacks=[(5, 15), (15, 25)])

Building blocks shared by the methods: ``Earth.layers`` (layer stack and interface times of one
batch element) and ``reflection.interface_reflectivity`` (R_k of every interface for one stack).
"""

from .earth import Earth, Layers
from .geometry import Lattice, SeismicWarning, TraceGeometry
from .psf import Illumination
from .reflection import METHODS, interface_reflectivity, rpp
from .output import load_npz
from .synth import Synthetic, angle_plan, reflectivity, synthesize
from .wavelets import Wavelet, from_samples, ormsby, ricker

__all__ = ["Illumination", "Earth", "Layers", "TraceGeometry", "Lattice", "Wavelet", "ricker", "ormsby", "from_samples", "rpp", "METHODS",
           "synthesize", "reflectivity", "Synthetic", "load_npz", "SeismicWarning", "angle_plan", "interface_reflectivity"]
