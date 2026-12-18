# Seismic forward modelling - quick start

Elastic properties on a reservoir grid -> angle-stack traces, method `"1d"` or `"psf"`.
Theory, accuracy, limits: [methods.md](methods.md). Settings per machine: [performance.md](performance.md).

![Drogon 4D demo: inline section, base / monitor / difference, 1d and psf](img/demo4d_sections.png)

## 1. Your arrays in

Units: metres, seconds, m/s; density in any unit (only ratios enter R). `k = 0` is the top layer.

```python
import numpy as np
import logatlas.seismic as seis

# your rock-physics output, one array per property: (ni, nj, nk, n_steps)
vp = np.ascontiguousarray(np.moveaxis(vp4d, -1, 0))     # -> (n_steps, ni, nj, nk): batch dims go in front
vs = np.ascontiguousarray(np.moveaxis(vs4d, -1, 0))
rho = np.ascontiguousarray(np.moveaxis(rho4d, -1, 0))
# several realisations: (n_real, n_steps, ni, nj, nk), step_axis=1
```

Geometry, one of:

```python
geom = seis.TraceGeometry.from_xtgeo("model.EGRID")                       # grid file (ROFF / EGRID / GRDECL): a trace per column
geom = seis.TraceGeometry.from_xtgeo("model.EGRID", refine=(2, 2))        # 4 traces per column
lat = seis.Lattice.covering("model.EGRID", dx=12.5)                      # regular lattice over the grid
geom = seis.TraceGeometry.from_xtgeo("model.EGRID", lattice=lat)          # what "psf" needs
lat = seis.Lattice.from_segy("survey.sgy")                                # your survey's bins (pip install logatlas[seismic])
geom = seis.TraceGeometry.from_cell_tops(top, bottom, dx=50.0, dy=50.0)   # (ni, nj, nk) cell top / base depth arrays
```

Inclined pillars and faults are followed exactly: each trace is a vertical line, cut where it crosses a
layer interface or a column's side (pillar) surface, so it gets the cells it passes through, including
column switches inside a layer and fault planes (methods.md 3.1a; for non-parallel pillars the side
surface is the pillar quad at each depth, see the convention there). Lattice nodes outside the grid give
zero traces (`geom.outside`).

```python
earth = seis.Earth(geom, vp, vs, rho,
                   above=(2700, 1200, 2.35), below=(3200, 1600, 2.45),  # half-spaces (vp, vs, rho); None = no top/base reflection
                   active=geom.active,          # ACTNUM from the grid file (or your own mask)
                   fill="copy",                 # missing cells: "copy" (nearest valid above) or (vp, vs, rho); None raises
                   v_overburden=2200.0,         # average velocity datum -> grid top (or twt_top=...)
                   step_axis=0)                 # index 0 along it = the base survey
```

## 2. Method 1d

```python
wav = seis.Wavelet.ricker(30)                      # or seis.Wavelet.from_samples(samples, dt, t0), .ormsby(...)
out = seis.synthesize(earth, wav, stacks=[(5, 15), (15, 25), (25, 35)], dt=0.004)
out.data      # (n_steps, 3, nx, ny, nt) float32
out.t         # (nt,) s;  out.x, out.y (nx, ny);  out.report: what was assumed, filled, warned
```

## 3. Method psf (lateral resolution, dip-limited aperture)

```python
lat = seis.Lattice.covering(coords, zcorn, dx=12.5)            # fine enough: see section 5
geom = seis.TraceGeometry.from_zcorn(coords, zcorn, lattice=lat)
earth = seis.Earth(geom, vp, vs, rho, above=..., below=..., fill="copy", v_overburden=2200.0, step_axis=0)
out = seis.synthesize(earth, wav, method="psf", psf=seis.Illumination(max_dip=30, taper=5),
                      stacks=[(5, 25)], dt=0.004)
out.report["psf"]["lateral_sampling"]    # dx needed for the whole band, aliasing level
```

## 4. 4D outputs

```python
out = seis.synthesize(earth, wav, stacks=[(5, 25)], dt=0.004, timeshift=True)
diff = out.data[3] - out.data[0]          # monitor - base, each in its own time (includes the time shifts)
out.timeshift                             # (n_steps, nx, ny, nt): t_own - t_base on the base time axis (s)
out.timeshift_base                        # (n_steps, nx, ny): shift at the grid base
aligned = seis.synthesize(earth, wav, stacks=[(5, 25)], dt=0.004, time_reference="base")  # shifts removed
```

![4D attribute maps at the reservoir](img/demo4d_maps.png)

## 5. 1d or psf?

| | 1d | psf |
|---|---|---|
| each trace sees | its own column | the lattice around it (lateral resolution, migration aperture) |
| faults, pinch-outs, steep dips | sharp vertical cuts | smeared and diffracted as a migrated image |
| traces | any layout | a regular `Lattice`, spacing `dx <= v / (4 f_max sin(max_dip + taper))` |
| cost (1e5 traces x 150 layers, 3 stacks) | 1 x | 1.8-2.1 x (one pass; performance.md), plus memory for the spectra |

`f_max`: highest frequency with energy that matters (Ricker: ~3.2 f_peak at 1e-3 of the peak). 30 Hz Ricker,
3000 m/s, 30 + 5 deg: 13.6 m; 45 + 5 deg: 10.2 m. The engine warns when the lattice is too coarse and reports the
spacing it needs (`out.report["psf"]["lateral_sampling"]`). Keep a few hundred metres of grid around the area you interpret (the PSF reaches that far).

## 6. Options that matter

| Option | Default | Use |
|---|---|---|
| `stacks=[(a, b), ...]` / `angles=[...]` | `angles=[0]` | angle stacks (mean over `n_q=3` Gauss-Legendre angles; an interface with a critical angle near the range: R integrated exactly over it, methods.md 7) |
| `reflectivity` | `"zoeppritz"` | exact; `"aki-richards"`, `"shuey"`, `"shuey2"`, `"normal"` for comparisons |
| `angle_stretch` | `True` | `False` when the wavelets come from your real angle stacks (then one wavelet per stack) |
| `domain`, `dz` | `"time"` | `"depth"` with `dz=`; `td_reference="own"` / `"base"` |
| `window` | automatic | `(t0, t1)`: skips a pre-pass and fixes the axis across runs |
| `time_reference`, `timeshift` | `"own"`, `False` | 4D: aligned to the base, time-shift volume |
| `skip_unchanged` | `True` | copies unchanged traces (1d) / elements (psf) along the step axis: exact |
| `dtype` | `float32` | output precision |
| `Illumination(max_dip, taper, velocity, precision, memory_gb)` | 45, 5, from grid, `"double"`, 4 | psf settings |

## 7. Many realisations: stream them

```python
def save(index, cube, *shift):                 # cube (n_stack, nx, ny, nt), one element at a time
    np.save(f"syn_{'-'.join(map(str, index))}.npy", cube)

seis.synthesize(earth, wav, stacks=[(5, 25)], dt=0.004, window=(1.30, 2.10), batch_callback=save)
```

Memory then holds one element's output, not all of them. Fix `window` so every run shares one time axis.

## 8. Files

```python
out.to_npz("run1.npz");  back = seis.load_npz("run1.npz")        # everything, numpy only
out.to_segy("syn/run1", timeshift=True)                           # one SEG-Y per element and stack (segyio)
```

## 9. Speed

Numba on (the default when installed) is ~25x faster than numpy. Per realisation-step and the settings for a
given machine (threads, precision, chunk, memory): [performance.md](performance.md). Quick rules:

* `angle_stretch=True` costs one synthesis per sub-angle: 3x the synthesis of `False` - keep it when it is right.
* A fixed `window` saves the pre-pass; `skip_unchanged=True` copies what did not change.
* psf: `Illumination(precision="single")` halves the spectra (difference 1e-7 of the peak); raise `memory_gb`
  where RAM allows so all stacks go in one pass (1.4-1.8x faster).
* Cores: one process uses every logical processor (`NUMBA_NUM_THREADS`, set before Python starts, to change it);
  4 threads gave 3.6x (1d) and 2.7-3.1x (psf). To time your machine:
  `scripts/bench_seismic.py --suite step5 --only 1d_1e5x150_threads1,psf_1e5x150_threads1,1d_1e5x150_allcores,psf_1e5x150_allcores`
  (performance.md, last section).

## 10. The Drogon demo

`.venv/bin/python scripts/seismic_demo_4d.py` - the Drogon sample grid, a made-up waterflood (3 monitors) and a
deliberately simple rock-physics model (Gassmann on a porosity-dependent dry frame) that exists only to produce
vp, vs, rho: replace it with yours. Figures: [sections](img/demo4d_sections.png), [maps](img/demo4d_maps.png).

Size: 92 x 146 x 67 cells, 4 steps, a 12.5 m lattice of 555 x 874 = 485070 traces (94 segments each), one
stack of 3 sub-angles, 121 samples at 4 ms. On 4 cores (Xeon 2.3 GHz, 15.7 GB): **88 s** in all - geometry
17 s, 1d 11 s, psf 56 s for the 4 steps; 11.4 GB peak (both methods' cubes kept for the figures). Record:
[bench/demo4d_2026-12-11.json](bench/demo4d_2026-12-11.json) (after the step-6 review, which made the
vertical lines and the near-critical stacks exact: methods.md 15); before it 108 s
([record](bench/demo4d_2026-12-10.json), on a slower day of the VM), before the step-5 speed-ups 233 s
([record](bench/demo4d_2026-12-10_numpy_layers.json)). Over the 4 steps 149512 (trace, interface) pairs are
post-critical somewhere in the 5-25 deg range and 4.4 million have a critical angle near it (soft oil sand on calcite stringers,
critical at 21-23 deg): their stack coefficients are integrated exactly over the range (methods.md 7).
