"""Lead-session check (2026-12-11): vertical lines through inclined pillars against an analytic grid.
Run: .venv/bin/python scripts/seismic_check_pillars.py

Step 6 (review): the column switch is now exact (0.0000 below; it was 0.0404), and boundaries off the
horizon planes are side-surface crossings, checked against the true column change.

Truth: cells are parallelepipeds; point (x,y,z) is in column floor((x - x0(z))/D), floor((y - y0(z))/D)
where (x0(z), y0(z)) is the pillar shift at depth z; layer from the planes."""
import numpy as np
from logatlas.seismic import gridmap

D, ni, nj, nl = 100.0, 8, 6, 5
ztop, zbot = 1000.0, 2000.0
shx, shy = 300.0, 150.0          # pillar horizontal shift over 1000 m depth (0.3 m/m and 0.15 m/m)
a, bx, by, dk = 1300.0, 0.08, -0.05, 40.0   # horizon k: z = a + k*dk + bx*x + by*y

I, J = np.meshgrid(np.arange(ni + 1), np.arange(nj + 1), indexing="ij")
xt, yt = I * D, J * D
coords = np.stack([xt, yt, np.full_like(xt, ztop), xt + shx, yt + shy, np.full_like(xt, zbot)], -1).astype(float)
# pillar intersection with plane k: z = ztop + t*1000, x = xt + t*shx ...
zc = np.empty((ni + 1, nj + 1, nl + 1, 4))
for k in range(nl + 1):
    t = (a + k * dk + bx * xt + by * yt - ztop) / (1000.0 - bx * shx - by * shy)
    zc[:, :, k, :] = (ztop + 1000.0 * t)[..., None]

rng = np.random.default_rng(1)
n = 4000
x = rng.uniform(shx + 50, ni * D - 50, n)  # stay inside at all depths used
y = rng.uniform(shy + 50, nj * D - 50, n)
zi, cell, rep = gridmap.vertical_lines(coords, zc, x, y)
print("report", {k: v for k, v in rep.items() if not hasattr(v, "shape")})

def plane(k, x, y):
    return a + k * dk + bx * x + by * y

def truth_cell(x, y, z):
    s = (z - ztop) / 1000.0
    i = np.floor((x - s * shx) / D).astype(int); j = np.floor((y - s * shy) / D).astype(int)
    k = np.full(np.shape(z), -1)
    for kk in range(nl):
        m = (z >= plane(kk, x, y)) & (z < plane(kk + 1, x, y))
        k[m] = kk
    ok = (i >= 0) & (i < ni) & (j >= 0) & (j < nj) & (k >= 0)
    return np.where(ok, (i * nj + j) * nl + k, -2)

# 1) interface depths: the top and base of the grid must sit on planes 0 and nl
good = np.isfinite(zi[:, 0])
print("lines with crossings", good.sum(), "of", n)
e_top = np.abs(zi[good, 0] - plane(0, x[good], y[good])).max()
zb = np.nanmax(zi[good], axis=1)
e_bot = np.abs(zb - plane(nl, x[good], y[good])).max()
print(f"top depth error {e_top:.2e} m, base depth error {e_bot:.2e} m")
# each boundary lies on one of the planes, or where the true column changes (a side surface: step 6)
dz = np.min(np.stack([np.abs(zi[good] - plane(k, x[good, None], y[good, None])) for k in range(nl + 1)]), axis=0)
side = np.isfinite(dz) & (dz > 1e-9)
r_, c_ = np.nonzero(side)
zb_ = zi[good][r_, c_]
xs_, ys_ = x[good][r_], y[good][r_]
col_a = truth_cell(xs_, ys_, zb_ - 1e-6) // nl
col_b = truth_cell(xs_, ys_, zb_ + 1e-6) // nl
print(f"boundaries off every horizon plane: {side.sum()}, of them not at a true column change: "
      f"{int((col_a == col_b).sum())}")
# 2) cell assignment: sample each line densely, compare with truth
wrong_len = 0.0; tot = 0.0
nz = 400
for r in np.flatnonzero(good)[:1500]:
    z0, z1 = zi[r, 0], np.nanmax(zi[r])
    zs = np.linspace(z0, z1, nz + 2)[1:-1]
    seg = np.searchsorted(zi[r], zs, side="right") - 1
    seg = np.clip(seg, 0, cell.shape[1] - 1)
    got = cell[r, seg]
    tru = truth_cell(np.full(nz, x[r]), np.full(nz, y[r]), zs)
    wrong_len += (got != tru).mean() * (z1 - z0); tot += (z1 - z0)
print(f"fraction of line length in a wrong cell: {wrong_len / tot:.4f}")

# one line that switches column inside a layer
for r in np.flatnonzero(good):
    zs = np.linspace(zi[r, 0], np.nanmax(zi[r]), 402)[1:-1]
    seg = np.clip(np.searchsorted(zi[r], zs, side="right") - 1, 0, cell.shape[1] - 1)
    tru = truth_cell(np.full(400, x[r]), np.full(400, y[r]), zs)
    if (cell[r, seg] != tru).any():
        print("line", r, "x, y", x[r].round(1), y[r].round(1))
        print(" crossings", zi[r].round(2))
        print(" cells    ", [divmod(int(c), nl) for c in cell[r]], "(column flat, layer)")
        ch = np.flatnonzero(np.diff(tru) != 0)
        print(" truth changes at z", zs[ch].round(1), "to", [divmod(int(c), nl) for c in tru[ch + 1]])
        break
