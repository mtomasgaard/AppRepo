"""Figures of the seismic engine's method "psf" (``docs/seismic/img/psf_*.png``), public API only.

1. ``psf_sections.png``: x-tau section through the 3D image of a point scatterer for max dip 30 / 45 /
   60 deg (30 Hz Ricker, v = 3000 m/s) and the kx-f amplitude spectrum with the cone limit.
2. ``psf_vs_1d.png``: a 2D model with dipping layers, a normal fault and a pinching-out wedge: the
   impedance section, method 1d, method psf and psf - 1d.
3. ``psf_4d.png``: a velocity drop in part of a reservoir layer: base, monitor, monitor - base and the
   time-shift section (method psf).

Run: ``.venv/bin/python scripts/seismic_figures.py`` (a few seconds).
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import logatlas.seismic as seis  # noqa: E402

OUT = REPO / "docs" / "seismic" / "img"
SEIS = "RdBu_r"  # one diverging map for every seismic panel: blue <-> red, light neutral at zero
SEQ = "Purples"  # one single-hue sequential map for magnitudes (spectra, time shift)
W_IN = 4.8  # figure width (in): at 250 dpi 1200 px, i.e. 400 px at 3x on a phone
DPI = 250
V = 3000.0
WAV = seis.Wavelet.ricker(30.0)

plt.rcParams.update({"font.size": 9, "axes.titlesize": 9.5, "axes.labelsize": 9, "xtick.labelsize": 8,
                     "ytick.labelsize": 8, "axes.spines.top": False, "axes.spines.right": False})


def sym(ax, img, extent, lim):
    """Seismic panel: diverging map, symmetric limits."""
    return ax.imshow(img, cmap=SEIS, vmin=-lim, vmax=lim, aspect="auto", extent=extent, interpolation="bilinear")


# ------------------------------------------------------------------------------------------ 1
def figure_psf():
    n, dx = 121, 5.0
    zi = np.empty((n, n, 3))
    zi[..., 0], zi[..., 1], zi[..., 2] = 1500.0, 1502.0, 1800.0
    rho = np.full((n, n, 2), 2.3)
    rho[n // 2, n // 2, 0] = 2.5  # a 5 m x 5 m x 2 m density anomaly
    vp = np.full((n, n, 2), V)
    geom = seis.TraceGeometry.from_interfaces(zi, dx, dx)
    e = seis.Earth(geom, vp, vp / 2, rho, above=(V, V / 2, 2.3), below=(V, V / 2, 2.3), v_overburden=V)
    fig, axs = plt.subplots(2, 3, figsize=(W_IN, 4.2), constrained_layout=True)
    x = (np.arange(n) - n // 2) * dx
    kx = np.fft.fftshift(np.fft.fftfreq(n, dx)) * 1e3  # cycles / km
    for c, md in enumerate((30.0, 45.0, 60.0)):
        out = seis.synthesize(e, WAV, method="psf", dt=0.0005, window=(0.85, 1.15), dtype="float64",
                              psf=seis.Illumination(max_dip=md, velocity=V))
        img = out.data[0]  # (nx, ny, nt)
        sec = img[:, n // 2, :]
        tau = (out.t - 2 * 1501.0 / V) * 1e3
        im = sym(axs[0, c], sec.T / np.abs(sec).max(), [x[0], x[-1], tau[-1], tau[0]], 1.0)
        axs[0, c].set(xlim=(-150, 150), ylim=(50, -50), title=f"max dip {md:g}°", xlabel="x (m)")
        # kx-f amplitude spectrum: the ky = 0 plane of the 3D spectrum of the (tapered) image
        win = np.hanning(n)
        taper = win[:, None, None] * win[None, :, None] * np.hanning(img.shape[-1])
        S = np.fft.fftshift(np.abs(np.fft.fftn(img * taper))[:, 0, :], axes=0)
        f = np.fft.fftfreq(img.shape[-1], out.t[1] - out.t[0])
        pos = (f >= 0) & (f <= 100)
        im2 = axs[1, c].imshow((S[:, pos] / S.max()).T, cmap=SEQ, vmin=0, vmax=1, origin="lower", aspect="auto",
                               extent=[kx[0], kx[-1], 0, f[pos][-1]])
        # cone edge (max dip + taper): tan(phi) = v k_h / (4 pi f), k_h = 2 pi kx  ->  f = v |kx| / (2 tan phi)
        k = np.linspace(-80, 80, 161)
        axs[1, c].plot(k, V * np.abs(k) * 1e-3 / (2 * np.tan(np.radians(md + 5.0))), "--", color="0.2", lw=0.9)
        axs[1, c].set(xlim=(-80, 80), ylim=(0, 100), xlabel="kx (1/km)")
    axs[0, 0].set_ylabel("τ (ms)")
    axs[1, 0].set_ylabel("f (Hz)")
    for c in (1, 2):
        axs[0, c].set_yticklabels([])
        axs[1, c].set_yticklabels([])
    fig.colorbar(im, ax=axs[0, :], shrink=0.85, label="amp. / peak", ticks=[-1, 0, 1])
    fig.colorbar(im2, ax=axs[1, :], shrink=0.85, label="|spectrum|", ticks=[0, 1])
    fig.suptitle("Point scatterer: psf image (top), kx-f spectrum (bottom)", fontsize=9.5)
    fig.savefig(OUT / "psf_sections.png", dpi=DPI)
    plt.close(fig)


# ------------------------------------------------------------------------------------------ 2
def model_2d(nx=480, dx=5.0):
    """Layers dipping 6 deg, a normal fault at x = 1300 m (40 m throw) and a low-impedance sand wedge
    (layer 3) pinching out at x = 500 m (35 m thick from x = 1080 m)."""
    x = np.arange(nx) * dx
    h = np.array([40.0, 25.0, 30.0, 0.0, 35.0, 20.0, 45.0, 30.0])
    zi = np.empty((nx, 1, h.size + 1))
    for i, xi in enumerate(x):
        hh = h.copy()
        hh[3] = np.clip((xi - 500.0) * 0.06, 0.0, 35.0)
        zi[i, 0] = 1500.0 + xi * np.tan(np.radians(6.0)) + np.concatenate([[0.0], np.cumsum(hh)])
        if xi > 1300.0:
            zi[i, 0] += 40.0
    shale, sand = (2900.0, 1450.0, 2.40), (2600.0, 1450.0, 2.15)
    props = np.array([shale, sand, shale, (2450.0, 1500.0, 2.05), shale, sand, shale, sand])
    vp, vs, rho = (np.broadcast_to(props[:, j], (nx, 1, h.size)).copy() for j in range(3))
    geom = seis.TraceGeometry.from_interfaces(zi, dx, dx)
    e = seis.Earth(geom, vp, vs, rho, above=shale, below=shale, v_overburden=2400.0)
    return e, x, zi


def figure_compare():
    e, x, zi = model_2d()
    kw = dict(angles=[10.0], dt=0.001, dtype="float64", window=(1.2, 1.5))
    a = seis.synthesize(e, WAV, **kw)
    b = seis.synthesize(e, WAV, method="psf", psf=seis.Illumination(velocity=2700.0), **kw)
    s1, s2 = a.data[0, :, 0], b.data[0, :, 0]
    lim = np.abs(s1).max()
    fig, axs = plt.subplots(2, 2, figsize=(W_IN, 4.4), constrained_layout=True)
    # impedance in depth: each depth sample takes its cell's value (shale outside the grid)
    zz = np.linspace(1480, 1820, 341)
    ai = e.vp[:, 0] * e.rho[:, 0] / 1e3
    imp = np.full((x.size, zz.size), 2.9 * 2.40)
    for i in range(x.size):
        k = np.searchsorted(zi[i, 0], zz, side="right") - 1
        ok = (k >= 0) & (k < ai.shape[1])
        imp[i, ok] = ai[i, k[ok]]
    axs[0, 0].imshow(imp.T, cmap="Greys", vmin=3.5, vmax=8.0, aspect="auto", extent=[x[0], x[-1], zz[-1], zz[0]],
                     interpolation="nearest")
    axs[0, 0].set(title="Impedance (dark = high)", ylabel="z (m)")
    ext = [x[0], x[-1], a.t[-1], a.t[0]]
    sym(axs[0, 1], s1.T, ext, lim)
    axs[0, 1].set_title("1d")
    im = sym(axs[1, 0], s2.T, ext, lim)
    axs[1, 0].set_title("psf, max dip 45°")
    sym(axs[1, 1], (s2 - s1).T, ext, lim)
    axs[1, 1].set_title("psf − 1d")
    for ax in (axs[0, 1], axs[1, 0], axs[1, 1]):
        ax.set_ylabel("t (s)")
    for ax in axs[1]:
        ax.set_xlabel("x (m)")
    fig.colorbar(im, ax=axs[:, 1], shrink=0.5, label="amplitude", ticks=[-0.2, 0, 0.2])
    fig.savefig(OUT / "psf_vs_1d.png", dpi=DPI)
    plt.close(fig)
    return float(np.abs(s2 - s1).max() / lim)


# ------------------------------------------------------------------------------------------ 3
def figure_4d():
    nx, dx = 400, 5.0
    x = np.arange(nx) * dx
    h = np.array([60.0, 30.0, 25.0, 40.0, 60.0])
    zi = 1600.0 + np.concatenate([[0.0], np.cumsum(h)])[None, None, :] + (0.03 * x)[:, None, None]
    base = np.array([(2900, 1450, 2.40), (2650, 1500, 2.20), (2900, 1450, 2.40), (3100, 1600, 2.45),
                     (2900, 1450, 2.40)], dtype=float)
    vp = np.broadcast_to(base[:, 0], (2, nx, 1, h.size)).copy()
    vs, rho = (np.broadcast_to(base[:, j], (nx, 1, h.size)).copy() for j in (1, 2))
    vp[1, (x > 700) & (x < 1300), 0, 1] *= 0.92  # monitor: gas in part of the reservoir layer, Vp -8 %
    geom = seis.TraceGeometry.from_interfaces(zi, dx, dx)
    e = seis.Earth(geom, vp, vs, rho, above=tuple(base[0]), below=tuple(base[-1]), v_overburden=2400.0,
                   step_axis=0)
    out = seis.synthesize(e, WAV, method="psf", angles=[10.0], dt=0.001, dtype="float64", timeshift=True,
                          window=(1.32, 1.52), psf=seis.Illumination(velocity=2900.0))
    b0, m1 = out.data[0, 0, :, 0], out.data[1, 0, :, 0]
    lim = max(np.abs(b0).max(), np.abs(m1).max())
    ext = [x[0], x[-1], out.t[-1], out.t[0]]
    fig, axs = plt.subplots(2, 2, figsize=(W_IN, 4.4), constrained_layout=True)
    im = sym(axs[0, 0], b0.T, ext, lim)
    axs[0, 0].set_title("Base")
    sym(axs[0, 1], m1.T, ext, lim)
    axs[0, 1].set_title("Monitor: Vp −8 %")
    sym(axs[1, 0], (m1 - b0).T, ext, lim)
    axs[1, 0].set_title("Monitor − base")
    ts = out.timeshift[1, :, 0] * 1e3
    im2 = axs[1, 1].imshow(ts.T, cmap=SEQ, vmin=0, vmax=2.0, aspect="auto", extent=ext)
    axs[1, 1].set_title("Time shift")
    for ax in axs.ravel():
        ax.set_ylabel("t (s)")
    for ax in axs[1]:
        ax.set_xlabel("x (m)")
    for ax in axs[:, 1]:
        ax.set_ylabel("")
        ax.set_yticklabels([])
    fig.colorbar(im, ax=axs[0, :], shrink=0.8, label="amplitude", ticks=[-0.1, 0, 0.1])
    fig.colorbar(im2, ax=axs[1, :], shrink=0.8, label="shift (ms)", ticks=[0, 1, 2])
    fig.savefig(OUT / "psf_4d.png", dpi=DPI)
    plt.close(fig)
    return float(ts.max())


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", seis.SeismicWarning)
        figure_psf()
        d = figure_compare()
        ts = figure_4d()
    print(f"max |psf - 1d| / max |1d| = {d:.3f}; max time shift {ts:.2f} ms")
    print("wrote", *sorted(str(p.relative_to(REPO)) for p in OUT.glob("psf_*.png")))


if __name__ == "__main__":
    main()
