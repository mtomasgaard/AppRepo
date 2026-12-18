# Seismic forward modelling in LogAtlas - methods note

This note describes what the seismic engine (`logatlas/seismic/`) computes, how, and where it
approximates. It is written for someone who knows convolutional modelling (seismic-forward, bruges,
the Petrel / RMS synthetic tools) and wants to judge whether the traces it makes from a simulation
grid can be trusted, and how fast they come. Every accuracy claim below is demonstrated by a test in
`tests/test_seismic_*.py`; section 11 lists them with the measured numbers. The design the code
follows is `design.md`; its section 12 lists where the code deviates and why. Equations and
literature are in `research.md`. Section 15 is the independent theory review (step 6): what was
checked and how, two defects fixed, the open questions.

Scope of this step: elastic properties on a grid (with batch dims for realisations and time steps)
-> layer stacks -> exact two-way times -> reflection coefficients -> method `"1d"` -> angle stacks,
time or depth domain, 4D outputs; and method `"psf"` (simulated prestack-depth-migrated image:
lateral resolution, dip-limited aperture), section 7a.

## 1. The pipeline at a glance

```
vp, vs, rho (..., ni, nj, nk) + interface depths ------------ TraceGeometry, Earth (fill, half-spaces)
  -> per trace and batch element: media [above, cells, below], t_k exact ---------- Earth.layers
  -> R_k per stack sub-angle (exact Zoeppritz, complex beyond critical) -- interface_reflectivity
  -> s(t_n) = sum_k Re R_k w(c (t_n - t_k)) + Im R_k H[w](c (t_n - t_k)) ---------- conv1d.synth
  -> (..., n_stack, nx, ny, nt) float32, or streamed per element; report of every choice made
```

Nothing is snapped to a sample: each reflection is placed at its exact time, and the output samples
are exact values (to the wavelet table's error, 1e-5 of the peak) of the continuous band-limited
trace. A 0.5 ms 4D shift snapped to 4 ms samples loses 8.6 % of the difference amplitude
(research 2.1); here the shift is measured back to 6e-12 s (section 11).

## 2. Conventions

| Item | Convention |
|---|---|
| Units | SI: m, s, m/s. Density in any unit (only ratios enter R). Angles in degrees in the API, radians inside |
| Depth, time | `z` positive down; two-way vertical time `t` positive down |
| Arrays | `(..., ni, nj, nk)`, `k = 0` the top cell; leading dims are batch dims (realisations, time steps), broadcast against each other and against the geometry's |
| Angle | `theta` = P incidence angle in the medium above each interface (angle-domain, as in migrated angle gathers), the same at every interface. Not offset |
| Polarity | impedance increase downwards -> R > 0 -> positive peak with a positive zero-phase wavelet (`polarity=+1`); `-1` flips |
| Fourier | numpy's, `X(f) = sum x(t) exp(-i 2 pi f t)` |
| Complex R | Aki & Richards' convention (time factor `exp(-i omega t)`, evanescent vertical slowness with `Im q > 0`); pulse `Re R w + Im R H[w]`, `H[cos] = sin` (section 4.3) |
| Wavelet orientation | `w(t_n - t_k)`: a causal wavelet arrives after the reflector (seismic-forward reads `w(t_k - t_n)`, which time-reverses non-symmetric wavelets; research 4.1) |
| Precision | float64 inside; output `dtype="float32"` by default |

## 3. Geometry and the layer stack

### 3.1 Traces (`geometry.py`)

A `TraceGeometry` holds interface depths `zi (..., nx, ny, nk + 1)` per trace (batch dims allowed:
structural realisations, compaction), the cell column `(ci, cj)` of every trace, trace `x, y`, and
for a lattice `dx, dy` and azimuth. Constructors:

* `from_zcorn(coords, zcorn, refine=(rx, ry))` - the xtgeo layout used by `logatlas/kernels/cells.py`
  (`zcorn (ncol+1, nrow+1, nlay+1, 4)`, value index 0..3 = SW, SE, NW, NE cell around the pillar).
  A cell's four corners on interface k are `sw = zc[i, j, k, 3]`, `se = zc[i+1, j, k, 2]`,
  `nw = zc[i, j+1, k, 1]`, `ne = zc[i+1, j+1, k, 0]`. Sub-trace `(a, b)` of a column sits at
  `u = (a + 0.5)/rx`, `v = (b + 0.5)/ry` and takes the bilinear interpolation of the four corners -
  exact for planar interfaces and vertical pillars; faults stay sharp because zcorn is discontinuous
  across columns. Trace `x, y` from the pillars at the grid's mean depth. Inclined pillars: see
  3.1a (`pillars=`).
* `from_zcorn(coords, zcorn, lattice=Lattice(...))` - traces at the nodes of a regular, possibly
  rotated lattice instead of per column (3.1a); `from_xtgeo(grid | path, refine= | lattice=)` reads
  an xtgeo grid or a ROFF / EGRID / GRDECL file and sets `geom.active` from ACTNUM.
* `from_cell_tops(top, bottom, dx, dy, gap_tol=0.01)` - interface k = `top[k]`, last = `bottom[-1]`;
  gaps / overlaps between `bottom[k-1]` and `top[k]` larger than `gap_tol` are counted and the
  largest reported (the gap belongs to the cell above).
* `from_interfaces(zi, dx, dy, ...)` - direct.

Negative thickness (inverted corner-point cells, NaN-free) is removed with a running maximum
down each column: an interface above its predecessor is moved down to it, the cells below keep
their depths. Count and the most negative thickness are reported.

### 3.1a Real grids: lattices, vertical lines through inclined pillars (`geometry.py`, `gridmap.py`)

**Lattice.** `Lattice(x0, y0, azimuth, dx, dy, nx, ny, right_handed=True, inline0=, inline_step=,
xline0=, xline_step=)`: node `(a, b)` at `(x0, y0) + a dx e_i + b dy e_j`, `e_i` at `azimuth`
(degrees clockwise from north), `e_j` 90 deg clockwise from it (right-handed) or anticlockwise;
inline `inline0 + a inline_step`, crossline likewise (SEG-Y numbering). `Lattice.covering(grid, dx)`
aligns it with the grid's first column direction and handedness and covers all pillars at all
depths (`nx = ceil(L / dx) + 1`); `Lattice.from_segy(path)` fits one to a SEG-Y's inline / crossline
/ CDP x, y headers by least squares and raises if the residual exceeds 1 % of a bin (cm coordinate
rounding: azimuth to 0.003 deg, spacing to 2e-3 m on a 9 x 4 test cube).

**Pillar deviation.** For every pillar the horizontal distance its line moves between the shallowest
and deepest corner depth on it; max / median / p90 in `report["pillar_deviation_*_m"]`.

**`pillars="exact"`** (default `"auto"`: exact when any pillar moves more than 1 mm, else
`"vertical"`). A trace is the vertical line through its node. For each interface k and each column
whose horizontal bounding box (all depths) holds the node, the crossing of the line with the
interface patch is computed: the patch is the bilinear surface through the four corner points, each
corner on its own pillar at its own depth; `(u, v)` from the inverse bilinear map in `x, y` (closed
form, cancellation-free root), crossing depth = bilinear corner depths at `(u, v)`. The crossings are
sorted by depth; duplicates (the same interface seen from two columns at < 1 mm) dropped. They are the
backbone of the line: between two crossings of the same column the line is in the cell below the
upper one. Every other stretch - between crossings of two different columns, above the line's first
crossing, below its last, and the whole of a line that crosses no interface, each over the depth range
of the line's candidate columns - is cut where the line meets a side surface of a candidate column. A
column's footprint at depth z is the quad of its four pillars at z, so the side between two pillars is
ruled by horizontal segments; a vertical line meets it at a root of a quadratic in z (the cross product
of the pillar-to-pillar and pillar-to-line vectors, both linear in z; cancellation-free roots, kept
when the point lies between the two pillars). Each piece takes the column holding the line at its
mid-depth and, in it, the cell below the upper crossing if that is the upper crossing's column, the
layer above the lower crossing if it is the lower's, and otherwise - a column the line enters and
leaves through its sides without crossing any of its interfaces - the layer given by the column's
interface depths at the line's pillar coordinates (bilinear in the corner depths). Neighbouring pieces
with the same cell merge; a line is trimmed to its first and last cell, and pieces between them that
lie in no cell (a gap between grid parts) become cell -1, a missing cell for Earth's fill rule. So a
trace's medium list follows its line: a column switch inside a layer at its exact depth, entries and
exits through a fault plane or the grid's side, repeated sections at reverse faults, gaps between grid
parts. Exactly-zero-thickness segments are dropped (they cannot change the output), lists padded at
the base with zero-thickness segments repeating the last cell. `geom.nk` is the largest number of
segments (Drogon: 94 for 67 layers), `geom.cell (..., n, nk)` the flat cell index `(i nj + j) nlay + k`
of each. A line without a cell misses the grid: `geom.outside`, an empty trace (the `above` medium
throughout, output 0), counted in `report["counts"]["outside_traces"]`, no warning. A line that passes
a fault plane between the top of one wall and the base of the other (a missing section thicker than
the grid) is in no cell but goes from the `above` to the `below` medium there: it gets one
zero-thickness missing segment at the depth where it crosses the fault plane (Earth merges it into
the medium above: one reflection, `above` over `below`). Such a line is generally in neither wall's box
of corner points, so lines without a cell are searched again with boxes that hold each column's
pillars over its own and its side neighbours' depth range. Drogon at 12.5 m: 568 such fault-gap lines
(they were empty traces before step 6), 3693 pieces in a column entered and left through its sides,
8283 / 8071 lines entering / leaving the grid through a side, 303099 switches. The vertical-line report
(`geom.report["vertical_lines"]`) gives these counts.

**Side-surface convention.** With parallel pillars every side surface is the plane through its two
pillars and all corner-point conventions agree; the tests use such grids. With non-parallel pillars
the face of the trilinear hexahedron through a cell's eight corner points (the usual point-in-cell
definition) is bilinear between the cell's corners on the two pillars, and differs from the
horizontal-ruled side surface by `t (1 - t) dz ds` laterally (t along the face, dz the corner-depth
difference along it, ds the difference of the two pillars' slopes): on Drogon p50 1.6 cm, p99 0.45 m,
largest 1.65 m (pillar slopes median 0.75, up to 3.8 m per m). The horizontal-ruled surface is one
surface per column side for all layers (the hexahedron's faces change at every interface); the
interface patches are the hexahedron's top and base faces, so the layer boundaries are the same in
both conventions. On Drogon 0.045 % of the line length lies outside its cell's trilinear hexahedron
(**Measured** below).
Cost (numpy, one thread): ~100 microseconds per trace on Drogon: 2.4 s at 50 m (30800 nodes),
10 s at 25 m, 47 s at 12.5 m (485070 nodes).
The side surfaces (step 6) add ~17 %: Drogon at 12.5 m with the container's 4 threads 15.5-16.6 s
before, 18.2-18.8 s after.

**`pillars="vertical"`**: each trace's column and `(u, v)` are found once at the grid's mean depth
and every interface is the bilinear corner-depth interpolation there - exact for vertical pillars
only. A `SeismicWarning` when the largest pillar move exceeds a quarter of the trace spacing.

**Measured** (tests in `tests/test_seismic_cornerpoint.py`, numbers below): on six synthetic grids
with parallel pillars leaning 0.3 to 0.8 m per m (a normal fault, a reverse fault, a steep reverse
fault, no fault, the lead's grid with 40 m layers and 100 m columns, a fault gap), 3000 lines over and
around each grid: every crossing depth equals the analytic plane crossing to 1e-9 m, every other
boundary lies where the true column changes, and no part of any line is in a wrong cell (sampled every
0.05 m; before step 6, with the switch placed within its segment, 0.5-1.0 % of the length here and
4.0 % inside the lead's grid); the fault-gap lines are exactly the true ones, cut at the fault plane to
1e-6 m. A lattice reproduces the refine traces at the same positions to 1e-9 m; on the same grid
`"vertical"` puts interfaces 0.1 to 2 m off. On Drogon (non-parallel pillars) a point-in-cell test
with the trilinear hexahedra (Newton, 3000 random lattice lines, 1.2 million points) finds 0.045 % of
the line length outside its cell's hexahedron, against 0.41 % before step 6; 506 of the 572 sampled
points that miss lie in the side neighbour's cell of the same layer (the side-surface convention
above), the other 66 (0.005 % of the length) were not classified. The step-6 change moves Drogon's base 1d stack by 3.0 % of the data RMS
(per trace: p50 0, p90 2.5 %, p99 18 %), the base time shift of monitor 3 by at most 0.7 ms (p99
0.006 ms), and gives 568 fault-gap traces their reflection.

On Drogon (pillars move up to 322 m, median 32 m, over
a median 43 m depth range; 64 % move more than a quarter of the 75 m cells) the base 1d stack with
`"vertical"` differs from `"exact"` by 0.68 of the data's RMS over all traces (per trace: median
0.24, p90 1.27; 62 % of the traces above 0.1), the grid top moves by 0.4 m median, 6.9 m p90, 79 m
at most (12.5 m lattice, 481343 traces, step-6 geometry; `scripts/seismic_demo_4d.py --check-pillars`,
`docs/seismic/bench/demo4d_*.json`): the approximation is not usable on such grids.

### 3.2 Media per trace (`earth.py`)

`Earth(geom, vp, vs, rho, above=, below=, fill=, active=, v_overburden= | twt_top=, ...)`.
`Earth.layers(index, traces)` returns for one batch element the media `(n, nk + 2)` =
`[above, cells..., below]` and interface times `t (n, nk + 1)`; interface k lies between columns
k and k + 1.

* With a cell map (3.1a) segment s of trace n takes cell `geom.cell[n, s]`; -1 (a line between
  grid parts) is a missing cell.
* Missing cells (NaN in any of vp / vs / rho, or `active == False`): `fill=None` (default) raises
  with the count of missing cells at least `h_min` thick and the options (thinner ones take the
  medium above anyway: Drogon's 246180 inactive cells all have zero thickness and need no fill); `fill="copy"` takes the nearest valid cell above in the column,
  else below (invents no contrast; an all-invalid column copies the `above` half-space, else `below`,
  else the trace is empty and its output 0); `fill=(vp, vs, rho)` a background medium, scalars or
  arrays over the cells. Only the user knows what inactive cells are; seismic-forward changed its
  default for this reason (research 2.3).
* Half-spaces `above` / `below`: `(vp, vs, rho)`, scalars or per trace. `None` = the first / last
  thick cell continues (no top / base reflection; recorded in `report["assumed"]`).
* Thin cells, `h < h_min` (default 0.01 m): the cell takes the medium of the nearest thicker cell
  above, so the interfaces around it have R = 0 except the one where the media that actually touch
  meet. Its thickness is traversed at that medium's velocity: the time error is at most
  `2 h_min |1/v_above - 1/v_cell|`, below 0.013 ms for velocities above 1500 m/s.
* `vp <= 0`, `vs < 0` or `rho <= 0` in a valid cell raises; exact Zoeppritz needs `vs > 0` in both
  media of every interface (a fluid layer is outside this engine's scope).

### 3.3 Two-way time

`t_0 = t_datum + 2 (z_0 - z_datum) / v_overburden` (scalar or per trace; required, no invented
default) or `twt_top` given per trace; then `t_{k+1} = t_k + 2 h_k / vp_k` as a running sum in
float64. The overburden is the same for all batch elements, so a velocity change in the reservoir
delays everything below it exactly (the 4D time shift). Test: hand computation to 1e-15 s.

## 4. Reflection coefficients (`reflection.py`)

### 4.1 Exact P-P Zoeppritz

Aki & Richards' explicit form with vertical slownesses, no inverse trigonometric functions:
`p = sin(theta) / a1`, `q_v = sqrt(1/v^2 - p^2)` for `v` = a1, b1, a2, b2, and

```
a = r2 (1 - 2 b2^2 p^2) - r1 (1 - 2 b1^2 p^2)      b = r2 (1 - 2 b2^2 p^2) + 2 r1 b1^2 p^2
c = r1 (1 - 2 b1^2 p^2) + 2 r2 b2^2 p^2            d = 2 (r2 b2^2 - r1 b1^2)
E = b qa1 + c qa2   F = b qb1 + c qb2   G = a - d qa1 qb2   H = a - d qa2 qb1   D = E F + G H p^2
R_PP = [ (b qa1 - c qa2) F - (a + d qa1 qb2) H p^2 ] / D
```

Real arithmetic while every `1/v^2 - p^2 >= 0`; entries where one is negative (beyond a critical
angle) are flagged and recomputed in complex arithmetic with `q = +i sqrt(p^2 - 1/v^2)` (Im q > 0:
the transmitted wave decays downwards for A&R's `exp(-i omega t)`). Identical media give exactly 0
(`a = d = 0`, `b = c`). The formula is checked against an independent solve of the 4x4 boundary-
condition system (research Appendix A.1, copied into the test as the oracle) for 3000 random media
at 0-89 deg, 931 of them beyond critical: largest difference 1.8e-15. The opposite branch
(Im q < 0) of the oracle equals `conj(R)` (1e-13), which is what numpy's positive frequencies use.

### 4.2 Linearised forms (options)

| `reflectivity=` | Formula | Notes |
|---|---|---|
| `"aki-richards"` | `1/2 (1 - 4 b^2 p^2) dr/r + 1/(2 cos^2 tb) da/a - 4 b^2 p^2 db/b` | means of the two media; `tb` = mean of incidence and transmission angle; `b^2 p^2` = mean Vs squared x p^2 |
| `"shuey"` | `A + B sin^2 tb + C (tan^2 tb - sin^2 tb)`, `B = 1/2 da/a - 2 K^2 (dr/r + 2 db/b)`, `C = 1/2 da/a` | `K = mean Vs / mean Vp`, at the mean angle |
| `"shuey2"` | Shuey without C | |
| `"normal"` | `(Z2 - Z1)/(Z2 + Z1)` at every angle | acoustic comparison |

Shuey with `K^2 sin^2 tb` replaced by `b^2 p^2` is A&R term by term (tested to 1e-14); as usually
written it is not (5e-4 apart at 40 deg, research 0.2). The linear forms are second order in the
contrasts from Zoeppritz (log-log slope 1.95-2.02 measured at 10-30 deg; error 1.2e-3 at 30 deg for
10 % contrasts). At normal incidence they give `1/2 (da/a + dr/r)`, which differs from the impedance
ratio by the third-order term `R_lin (r a/4) / (1 + r a/4)` (an identity, tested to 1e-15); only
`"zoeppritz"` and `"normal"` equal `(Z2 - Z1)/(Z2 + Z1)` exactly at 0 deg. Beyond a critical angle
the linear forms are undefined: `rpp` returns NaN there and `synthesize` raises rather than
inventing a value.

### 4.3 Complex R in the time domain

A&R synthesise with `exp(-i omega t)`, so in numpy's convention a positive frequency of the
reflected pulse is `conj(R) W(f)` and, with `R = a + i b`,

```
s(t) = 2 Re int_0^inf conj(R) W(f) exp(i 2 pi f t) df = a w(t) + b H[w](t),
```

`H[w]` having the spectrum `-i sign(f) W(f)`. Both pieces are evaluated in the time domain, so
post-critical reflections cost one more table pass and nothing else; the pass is skipped when all R
of a block are real (the common case). Test: the time path equals the frequency path (direct
summation of `conj(R) W(f)` from the closed-form Ricker spectrum) for case H at 45 deg,
`R = -0.23938 - 0.63453 i`, to 1.7e-6 |R| without stretch and 3.3e-6 |R| with it - the two table
errors. bruges returns `conj(R)` and pylops drops the imaginary part (research 1.2), so neither is
used as a post-critical oracle; pre-critically they agree with us to 1e-5 (bruges' rounding) and
1e-12 (A&R).

## 5. Wavelets (`wavelets.py`)

A `Wavelet` is a pair of continuous functions, `w(t)` and `H[w](t)`, each a table on a 0.01 ms
lattice read by linear interpolation (zero outside the table). The table function's spectrum is
known exactly, `W(f) = dt sum_n v_n exp(-i 2 pi f t_n) sinc^2(f dt)` (`Wavelet.spectrum`), so a
later method that works in frequency uses the same wavelet as the time-domain path.

* Table error inside the support: `h^2/8 max|w''|`, for the Ricker `7.4e-10 f_p^2` of the peak
  (6.7e-7 at 30 Hz, 2.7e-6 at 60 Hz; measured 6.66e-7 and 2.66e-6 - the bound is attained at the
  peak). Outside it the wavelet is cut where `|w|` stays below `1e-5` of its peak over the rest of
  the tail; one sample below the cut is kept at each end, so the interpolation never ramps from a
  value above the cut to 0. Overall error 9.97e-6 of the peak (the brief asked for < 3e-5).
* `w` and `H[w]` have separate supports: `H[w]` decays algebraically (like `1/t^3` for the Ricker,
  from a 0.83 peak) where `w` decays like a Gaussian, so at the same cut its support is about ten
  times longer (30 Hz Ricker: `w` +-40.9 ms, `H[w]` +-434 ms). Only post-critical reflections read it.
* `ricker(f_p)`: `w = (1 - 2x^2) exp(-x^2)`, `x = pi f_p t`; `H[w] = (2x + (2 - 4x^2) F(x)) / sqrt(pi)`
  with `F` Dawson's integral (closed form; agrees with a numerical Hilbert transform to 1e-11).
* `ormsby(f1, f2, f3, f4, length=)`: closed form from `sin^2(pi f t) / (pi t^2)` terms and
  `H[sin^2(pi f t)/(pi t^2)] = 2 pi f^2 (x - sin x) / x^2`, `x = 2 pi f t`. Its tails decay only as
  `1/t^2`, so `length` must be given (`None` = cut at 1e-5, seconds long); truncation recorded.
* `from_samples(samples, dt, t0)`: any phase. Band-limited interpolation by FFT zero-padding (Nyquist
  bin split so the interpolant is real and passes through the samples, 1e-12); `H[w]` from the same
  spectrum on a period 16 times the wavelet's length. `t0` = time of the first sample relative to
  the reflector.
* `phase(deg)`: `cos(phi) w + sin(phi) H[w]` (and `H` rotated likewise); `scale(a)`;
  `normalise("peak" | "rms" | "energy")`.

Angle stretch: the angle-domain image at half-opening angle theta has vertical wavenumber
`2 omega cos(theta) / v`, so the wavelet seen on a vertical trace is `w(t cos(theta))` (peak kept,
spectrum `W(f / cos theta) / cos theta`). Since the Hilbert transform commutes with a positive
dilation, `H[w(ct)] = H[w](ct)` and the stretch is a factor `c = cos(theta)` on the table argument.
On by default; `angle_stretch=False` when the wavelets were estimated from the real angle stacks
(which contain the stretch); then `wavelet` may be one per stack.

## 6. Method "1d" (`conv1d.py`, `_numba.py`)

For every trace, batch element and stack:

```
s(t_n) = polarity * sum_q sum_k [ Re R_kq w(c_q (t_n - t_k)) + Im R_kq H[w](c_q (t_n - t_k)) ]
```

at `t_n = t_start + n dt`, with the stack weights folded into `R_kq` (section 7). Only output
samples inside a wavelet's stretched support are visited. With the table origin `t0`, inverse step
`inv = 1/dt_tab`, the table index of sample n is the affine function

```
u_n = base + n step,   base = ((t_start - t_k) c - t0) inv,   step = dt c inv,
```

and the value `vd[i, 0] + (u - i) vd[i, 1]`, `i = floor(u)`, from an interleaved (value, slope)
table (one cache line per tap). The first and last tap are found from the monotonicity of `u_n`, so
the tap loop has no branch. Accuracy is that of the table: the single-interface test gives
`R w(t_n - t_k)` to 2.6e-7 |R| inside the support (7e-6 outside, the cut) for a reflector 1.3712 ms
after a sample (between table nodes); a brute-force reference (spikes on a 0.005 ms grid, convolution, decimation) agrees
to its own snapping error, which the test also shows is real (2.2e-4 |R| for an off-grid time).

* Output window: `window=(t_start, t_end)` or automatic, `[min t_0 + lo, max t_bottom + hi]` over
  all traces and batch elements (`lo, hi` the stretched support of `w`), rounded outward to `dt`, so
  every batch element shares one time axis. The automatic window costs a pre-pass over the layer
  stacks (10-20 % of the run time; pass `window` to avoid it). `H[w]` tails of post-critical
  events are evaluated wherever they fall inside the window but are not a reason to widen it.
* Sampling check: the output samples are exact values of the continuous trace, but they
  under-sample it when the wavelet has energy above the output Nyquist. The ratio
  `max |W(f >= f_N)| / max |W(f < f_N)|` of the table function (zero-padded FFT, times the `sinc^2` of
  the interpolation) is reported for each wavelet; above 2e-3 a `SeismicWarning` is issued. At
  4 ms: Ricker 30 Hz 1.3e-6, 40 Hz 1.5e-3 (no warning), 50 Hz 3.3e-2 (warning) - research 2.1.
* Time orientation: a causal wavelet gives exactly 0 at every sample before `t_k` (test).

## 7. Angle stacks

A stack `(theta_a, theta_b)` is the mean of the single-angle traces over the range,
`s = 1/(theta_b - theta_a) int s_theta dtheta`, by `n_q` Gauss-Legendre points (default 3) with weights
`omega_q / 2` folded into R. With the stretch each sub-angle has its own wavelet `w(c_q t)`, so a stack
costs `n_q` syntheses; without it the wavelet is shared and, by linearity, R is averaged first and a
stack costs one synthesis (exact: equal to the weighted sum of the sub-angle traces to 1e-15).
Convergence for a class III interface (R varies by 30 % over 20-40 deg) against a 2000-point
midpoint rule, error relative to the trace peak:

| n_q | 1 | 2 | 3 | 4 | 6 |
|---|---|---|---|---|---|
| with stretch | 1.4e-2 | 2.5e-4 | 4.2e-6 | 1.5e-6 | 7.6e-7 |
| without stretch | 9.7e-3 | 4.4e-5 | 1.9e-7 | 2.2e-9 | 2.5e-9 |

With the stretch the floor (~1e-6) is the table error, which differs between sub-angles; without
it both sides read the table at the same points. `angles=[...]` gives single-angle sections; the
default is `angles=[0]`.

**Near a critical angle** (review, step 6). R(theta) has a square-root branch point at a critical angle
(`sin theta = Vp1 / Vp2`, or `Vp1 / Vs2`), and Gauss-Legendre over a range containing it is far off:
case H (critical 38.68 deg), stack 30-45, n_q = 3: 23 % of the stack mean (5 points 10 %, 21 points
2 %); a range ending 0.7 deg below it (28-38): 0.4 %. Interfaces whose critical angle lies within
`reflection.near_width(n_q)` range widths of the stack (0.75 for n_q = 3, 0.24 for 5: where the
Gauss-Legendre error `~rho^-2n` from the branch point equals the 3-point value at 0.75 widths) therefore
get product-integration weights `W_q = 1/(b - a) int_a^b R(theta) L_q(theta) dtheta` (`L_q` the Lagrange
basis of the sub-angles; the range cut at the critical angles and each piece mapped by
`theta = l + (u - l) sin^2(pi s / 2)`, which makes the branch point analytic; 12 Gauss nodes per piece,
8 for a piece 0.1 widths or more below both critical angles, real arithmetic below them; each distinct
media pair once: a grid cell pair is seen by many lattice traces) in place of `omega_q / 2 R(theta_q)`; `sum_q W_q w(c_q t)` is
then the stack mean up to the interpolation of the stretched wavelet between sub-angles. Just beyond the
window Gauss-Legendre is within 2.4e-5 of |R| (case H; Drogon's base 4e-6 absolute; at half a width
8e-5). Measured (`test_stack_across_a_critical_angle`; coefficient against adaptive quadrature: 1e-11
with the critical angle inside the range, at most 6e-7 with it just outside, 3e-8 at 0.74 widths; at most
2.4e-6 against 32 nodes over Drogon's flagged pairs): without the stretch
the stack is exact at any n_q; with it, across the critical angle, 4e-4 of the peak at n_q = 3 and 2e-6
at n_q = 5 (the report notes this: use `n_q=5` for such stacks). Other interfaces are unchanged (the
same bits as before). Their count is `report["counts"]["near_critical_pairs"]`; those with a complex
coefficient (any part of the range beyond critical) are in `postcritical_pairs`. The linear forms
raise when any angle of a stack's range is beyond a critical angle. Cost: 1.8 microseconds per distinct
media pair in numpy; Drogon (44 million near pairs in the 10 x 4 run, ~60 traces per distinct pair) 1d
reflectivity 20 -> 38 s of 112 s (`bench/bench_step6_2026-12-11.json`).

## 7a. Method "psf" (`psf.py`, `_numba.py`)

The image a prestack depth migration would make of the model's primaries (Born), simulated by
filtering the reflectivity with a resolution function: lateral resolution, a dip-limited aperture and
the wavelet stretch of dipping reflectors. It works in vertical two-way time `tau`: the vertical axis
is then exact for any layering, as in method "1d", and the reference velocity enters only the mapping
of lateral wavenumbers to dips (design.md 7.1). `synthesize(..., method="psf", psf=seis.Illumination(...))`;
everything else (stacks, `time_reference`, `timeshift`, depth output, batches, `batch_callback`,
polarity) works as for "1d".

![Point-scatterer image for max dip 30, 45, 60 deg and its kx-f spectrum](img/psf_sections.png)

*The image of a point scatterer (the PSF), 30 Hz Ricker, v = 3000 m/s: a wider aperture narrows it
laterally; the dashed line is the cone edge (max dip + taper), the spectrum's arc the wavelet band.*

### 7a.1 Equations as implemented

Per batch element and stack sub-angle q (angle theta_q with its weight folded into R as in section 7,
`c_q = cos theta_q` with the angle stretch, 1 without):

```
1. D_q(x, f_j) = sum_k conj(R_kq) exp(-i 2 pi f_j (t_k - t_o)),  f_j = j / T,  j = 0..J   (D(0) = sum_k Re R_kq)
2. F_q(k, f_j) = FFT2 over the padded lattice of D_q(., f_j)
3. Y(k, f_j)   = sum_q H_q(k, f_j) F_q(k, f_j)
       tan(phi) = v |k| / (4 pi f_j),   psi = azimuth of the dip direction
       H_q      = W(f_j / (c_q cos phi)) / (c_q cos phi) * A(phi, psi)      [* cos(phi) if dip_correction=False]
4. inverse FFT2, crop the pad
5. s(t_o + m dt) = sum over j of Y_j exp(+i 2 pi f_j m dt) and its conjugate, / T     (times polarity)
```

* Step 1 is the exact DTFT of each trace's spike train at the band frequencies: every reflector at
  its exact time, no sampling of the reflectivity. `conj(R)`: R is in Aki & Richards' convention (time
  factor `exp(-i omega t)`), numpy's positive frequencies carry its conjugate; this is the frequency
  form of the 1d path's `Re R w + Im R H[w]` (H[w] has no zero-frequency content, hence D(0) = sum Re R).
  The exponentials come from a recurrence `E_{j+1} = E_j exp(-i 2 pi df tau)`, re-seeded with cos / sin
  every 64 frequencies: 4.8e-13 from an 80-bit evaluation over 400 frequencies (the direct float64
  exp: 5.1e-13; without re-seed 2.8e-13 at j = 399, growing linearly) - `test_exponential_recurrence_error`.
* `W` is the exact spectrum of the table function the 1d path reads (zero-padded FFT times the
  `sinc^2` of its linear interpolation and the origin phase, on a grid `df <= 1 / (256 max|t|)`), read by
  4-point cubic Lagrange (1e-10 of the peak); zero above the band top `f_max`, where `|W|` stays below
  1e-5 of its peak (117.8 Hz for the 30 Hz Ricker). The band is `f_J = max_q c_q f_max` (dips only
  compress it).
* Step 5 is an inverse real FFT of length N with the bins beyond N/2 folded onto their aliases, so the
  output samples are exact values of the band-limited periodic trace, as in 1d (section 6). Depth output:
  step 5 goes to a fine grid `dt = 1 / (16 f_J)` read at `t(z)` by 4-point cubic Lagrange (section 8).
* Sign of the dip azimuth: for `f > 0` the plane wave `exp(i (k.x - 2 pi f tau))` is a reflector
  deepening opposite to k. The lattice axes come from `TraceGeometry.azimuth` (clockwise from north) and
  the trace positions; `psi` is the azimuth (clockwise from north) of the direction in which the
  reflector deepens (`test_azimuth_convention_dip_direction_clockwise_from_north`).

**Normalisation.** A planar reflector of coefficient r and dip phi inside the aperture has its 3D
spectrum on the plane `k = 4 pi f tan(phi) / v` (along the dip direction); there H integrates to
`r w(c cos phi (tau - tau_0))` on every vertical trace: peak r, the wavelet stretched by
`1 / (cos theta cos phi)` (Toxopeus et al. 2008; research 3.2). For phi = 0 it is the 1d trace with angle
stretch; for a laterally invariant model only k = 0 carries energy and psf = 1d.

**Dip correction, and why it is switchable.** The reflectivity is the contrast between vertically
adjacent cells, as in 1d. On vertical traces a planar interface of dip phi then carries r per unit
*vertical* length, i.e. `r cos(phi)` per unit length along its normal, which is the direction the
resolution function images along; without a correction the image peak is `r cos(phi)` (research 3.3:
1.5 % low at 10 deg, 13 % at 30 deg, 50 % at 60 deg). The `1 / cos(phi)` in H restores r
(`dip_correction=True`, default). No published PSF workflow states this factor; Toxopeus et al. report
peaks equal to the reflectivity up to 60 deg, which holds if their reflectivity was defined per normal
length (not stated). `dip_correction=False` gives `r cos(phi)` for comparison with tools that filter the
vertical reflectivity grid without it. Both are tested (`test_planar_dipping_reflector`).

*Why the factor holds beyond planar reflectors (review, step 6).* In the linearised (Born) picture the
image at scattering wavenumber K is the derivative of the contrast function (at normal incidence
`ln(Z) / 2`) along K: `i |K| L(K)`, L the Fourier transform of `ln(Z) / 2`. The engine's reflectivity is
the vertical difference of the same function between vertically adjacent cells, whose transform is
`i K_z L(K) = cos(phi_K) i |K| L(K)`, phi_K the angle of K from the vertical - the dip that H assigns to
that wavenumber. Dividing by `cos(phi_K)` therefore turns the vertical-difference reflectivity into what
the migration images for any linearised medium (faults, wedges, curved or crossing layers), not only for
a planar interface; for one of jump r it is the statement above, `r delta(z - z0(x, y)) = r cos(phi)
delta(n.x - d)`. Each term of a linearised angle-dependent coefficient is the vertical difference of a
medium property and takes the same factor; theta is read about the reflector normal (design.md 12,
item 21). Checked in the review: the derivation, and the planar-reflector test (on: r, off: `r cos phi`,
both within 5e-5 r; section 7a.3).

**Illumination A(phi, psi).** `max_dip` (default 45 deg; a number or a function of the dip azimuth),
cosine taper over `taper` degrees (default 5): `A = 1` up to `max_dip`,
`0.5 (1 + cos(pi (phi - max_dip) / taper))` in the taper, 0 beyond; or a user function `A(dip_deg,
azimuth_deg)` (`function=`), which must vanish below 89 deg. One A serves every stack (it does not
depend on theta). The sharp default taper gives the PSF long tails along the aperture-edge dips
(line-scatterer amplitude 7 %, 1.8 %, 0.53 % of the peak at 50, 150, 300 m laterally); a wider taper
shortens them.

**Reference velocity.** `v` maps lateral wavenumber to dip: default the thickness-weighted
`2 sum dz / sum dt` over the grid of the first batch element (reported), fixed for every batch element
(one migration velocity for base and monitors), or `Illumination(velocity=...)`. It does not move
events: times are each element's own exact `t_k` (or the base's, with `time_reference="base"`).

### 7a.2 Discretisation: no wrap-around, lattice sampling, memory

* **Period.** `T` = output window + one wavelet span stretched at the steepest illuminated dip
  (`[lo, hi] / (min c_q cos phi_lim)`, `phi_lim` = max dip + taper; plus the Hilbert support when the
  pre-pass finds a post-critical pair) + `2 time_pad`. Default `time_pad = 2 x 2 tan(phi_lim) / f_peak`:
  the two-way time the PSF's aperture-edge tails need to reach two wavelengths laterally (0.16 s for
  the 30 Hz Ricker at 45 + 5 deg). Measured on a fault: wrap-around 2.7e-4 of the peak with the default,
  3.6e-3 with no time pad (`test_no_time_wraparound_of_fault_tails`). Reflectors outside
  `[t_start - hi, t_end - lo]` cannot reach the window and are left out. The grid depends on the
  window only, so a batch equals element-by-element runs bit for bit.
* **Lateral pad.** `lateral_pad` (default 3 dominant wavelengths `3 v / f_peak`, 300 m here): the edge
  traces are replicated over the inner half of the pad and cross-faded (cosine) to the opposite edge's
  traces over the outer half, so the periodic FFT sees no step where the two pads meet (plain
  replication with 2 wavelengths leaked 4.9e-3 of the peak, measured during development). A layer that
  ends at one lattice edge, largest difference from a run with a 6 km pad, fraction of the peak:

  | pad | lateral only (time pad 0.5 s in both) | with the default time pad |
  |---|---|---|
  | 2 wavelengths | 3.7e-4 | 3.6e-4 |
  | 3 wavelengths (default) | 8.5e-5 | 1.4e-4 (`test_no_lateral_wraparound_from_a_reflector_at_one_lattice_edge`, limit 5e-4) |
  | 4 wavelengths | 4.2e-5 | 1.2e-4 |

  This is the worst case (a 2D line termination with the sharp default taper). Replicated edges are a
  model assumption: the structure continues flat beyond the grid, so a dipping reflector bends at the
  lattice ends and diffracts back into the grid (on a 30 deg reflector 2e-4 r at 1 km from an end,
  3e-5 r at 2 km, 6e-6 r at 4 km). Keep a margin of the order of the PSF width (a few hundred metres) of
  grid outside the area to be interpreted.
* **Lattice sampling.** The steepest illuminated dip aliases on the lattice above the wavelet frequency
  `f_alias = v k_Nyq / (4 pi c sin phi_lim)`. When the wavelet spectrum there exceeds 1e-3 of its peak,
  a `SeismicWarning` says to refine laterally (`TraceGeometry.from_zcorn(..., refine=(rx, ry))`) and the
  report gives the level, `f_alias` and the spacing needed: dx <= `v / (4 f_max sin phi_lim)` for the
  whole band (7.9 m at 30 Hz, 3000 m/s, 45 + 5 deg; 12.5 m warns, 4 m does not -
  `test_lattice_sampling_warning_and_report`). On a 25 m reservoir grid either refine or accept that
  the steepest dips at the top of the band fold back (the report says how much). Model dips steeper than `phi_lim`
  are outside the aperture but not outside the lattice's alias range: with the whole-band spacing their
  content folds back into the cone at the top of the band (a 60 deg model dip with `phi_lim` 50 deg lands
  inside the cone from the wavelet frequency 0.815 `f_max` on, where the Ricker spectrum is ~1e-3 of its
  peak; review step 6). The warning covers the illuminated dips only; grids with much steeper model dips
  than `max_dip` need a finer lattice for the same leak level.
* **Memory.** The spectra of one pass, `n_sets x J x n_traces` complex (16 B in double precision,
  8 B in single; `n_sets` = stacks x n_q with the stretch, stacks without), are the large item. All
  stacks go in one pass when they fit in `memory_gb` (default 4), else one stack per pass (the layer
  stacks and reflectivity are recomputed per pass). The lateral FFTs work in frequency blocks of at
  most 256 MB. Peak = model arrays + output + one pass's spectra + ~0.5 GB. For 1e6 traces, 3 stacks
  with stretch, J = 99: 4.4 GB of spectra per pass in double precision (measured peaks in section 12).
* **Precision.** complex128 by default. `precision="single"` (complex64 spectra and FFTs; the DTFT and
  the filter accumulate in float64) differs by 1.1e-7 of the peak (`test_single_precision_within_1e5_of_the_peak`)
  and halves the spectra; it is an option, not the default.
* **Batches.** A lateral filter mixes traces, so the unchanged-trace skip of 1d becomes a whole-element
  skip: an element is copied only when none of its cells changed (`test_whole_element_skip_only`).

### 7a.3 Accuracy (tests in `tests/test_seismic_psf.py`)

* Laterally invariant model = 1d, with and without stretch: within `sum_k |R_k| (1e-5 + table bound +
  band tail)` per sample; measured 8.5e-7 / 1.2e-6 of `sum |R|` (4.4e-6 / 5.9e-6 of the trace peak).
  Both read the same table; psf drops what lies above the band top and the table's 1e-5 support-cut
  step (band-limited: 5e-6 |R| for one reflector), so "1e-6" cannot be reached by any band-limited
  path. Post-critical stack: 4.4e-7 of `sum |R|`.
* H made independent of k (reference velocity 1e-9 m/s: every k maps to zero dip) on a laterally
  varying model = 1d to the same bound (2.8e-6 of `sum |R|`): the pad, lateral FFT, filter and crop
  add nothing.
* Planar dipping reflector (density contrast, uniform Vp = reference velocity), dips 15 / 30 / 40 deg,
  theta 0 / 25 deg, dip correction on / off: the middle 80 traces of an 8 km line equal
  `r w(cos theta cos phi (tau - tau_0))` (on) and `r cos phi` times it (off) within 5e-5 r (measured
  1.1e-5 to 3e-5 r, the lattice-end diffractions); the other hypothesis is off by >= 50 % of the dip
  factor. Dips 52 / 55 / 60 deg (beyond 45 + 5): < 5e-5 r (3.9e-5, 2.7e-5, 1.8e-5).
* Point scatterer: the image is symmetric under (x, y) -> (-x, -y) and x <-> y to 2.5e-16; its 3D
  spectrum (Hann-windowed) has 3.5e-7 of its energy beyond 55 deg, 7.5e-9 beyond 60 deg, 7.5e-11 beyond
  the band; with `max_dip` 30 deg east-west and 55 deg north-south the spectrum stops at the right dips
  in each direction (`test_point_scatterer_azimuthal_max_dip`).
* Numba = numpy: 7.6e-15 of the peak (recurrence vs exact exponentials; not bit-identical, unlike 1d).
* 4D and depth: with `time_reference` own / base psf = 1d to the invariant bound and the time-shift
  volumes are identical; depth output within 1e-4 of the 1d depth traces (measured 9.3e-6).

![1d and psf on a model with dipping layers, a fault and a pinching-out wedge](img/psf_vs_1d.png)

*Layers dipping 6 deg, a 40 m normal fault and a low-impedance wedge pinching out (10 deg stack).
1d draws the fault as a vertical cut; psf smears it over the lateral resolution and adds the
diffractions a migration with a 45 deg aperture leaves; the difference (same colour scale) is largest
at the fault (half the 1d peak) and small on the 6 deg layers (the dip stretch, of the order of
1 - cos 6 deg = 0.5 %).*

![4D: base, monitor with a velocity drop, difference and time shift](img/psf_4d.png)

*Vp -8 % in a 600 m long part of a 30 m reservoir layer (psf, 10 deg): the monitor brightens and
pushes everything below by up to 2.0 ms; the difference shows the amplitude change and the shift.*

## 8. Depth output

`domain="depth"`, `dz` required, window in metres (or automatic). Each depth sample is the
continuous time trace evaluated at `t(z)`, the trace's piecewise-linear time-depth relation
(overburden average velocity above the grid, cell velocities, the `below` velocity), evaluated
exactly - no intermediate time grid (`conv_at`, a binary search per trace for the tap range).
`td_reference="own"` maps every batch element with its own velocities (a depth image with exact
velocities: no 4D shift in depth); `"base"` maps every element with its base's relation (like 4D
PSDM with one velocity model: time shifts become depth shifts). Tests: the depth trace equals
`R w(t(z) - t_k)` to 2e-5 r; with `"own"` the monitor's deep reflector stays at its depth (1e-12),
with `"base"` it moves by the analytic `v/2 x time shift` (within the 1 m sampling).

## 9. Batches, 4D outputs and streaming

* Batch dims broadcast (properties, geometry, `fill`, `active`); the output is
  `(..., n_stack, nx, ny, nt)` with one shared axis. Elements are processed one at a time in chunks
  of `chunk` traces (default 16384); `batch_callback(index, cube)` receives each element instead of
  storing it (`data` is then None), so memory does not grow with the number of realisations. The
  batch result equals element-by-element runs bit for bit, and the streamed cubes equal the in-memory
  result bit for bit.
* `step_axis` names the time-step axis; "base" is step 0 of the same realisation (without a step
  axis, element 0). Steps of one realisation are processed consecutively.
* `time_reference="base"` places each element's R at the base element's interface times: time
  shifts removed, amplitude changes kept (seismic-forward's `timeshift-twt`). The deep reflection of
  a monitor with a velocity change above it is then bit-identical to the base's.
* `timeshift=True` also returns `t_own - t_base` on the base time axis (exact at interfaces, linear
  inside cells - exact there too, since the time in a cell is linear in depth -, linear from 0 at the
  datum above the grid, constant below) and the shift at the grid base. Test: equals the analytic
  shift to 1e-15 s; the shift measured by cross-correlation of 4 ms traces equals
  `2 h (1/v2 - 1/v1) = -1.5873 ms` to 6e-12 s (tolerance 0.01 ms).
* Unchanged-trace skip (`skip_unchanged=True`): along the step axis a trace whose column inputs
  (properties, `active`, fill arrays, interface depths; NaN-aware, exact comparison) equal the
  previous step's is copied, not recomputed. Any change in a column recomputes the whole trace,
  because a velocity change moves every interface below it. Test: identical to full recomputation.
  Keeping the base for `time_reference` / `timeshift` / `td_reference="base"` costs 24 bytes per
  trace-interface (360 MB for 1e5 traces x 150 layers).
* `report`: `assumed` (half-space, overburden and fill choices), `warnings`, `counts` (filled, thin,
  empty, computed, copied, post-critical), `wavelets` (supports, truncation notes), `sampling`,
  `window`, `geometry` (gaps, clamps), `timings`, `kernels` ("numba" or "numpy").
* QC: `seis.reflectivity(earth, theta)` returns R `(..., n_theta, nx, ny, nk + 1)` (complex) and the
  interface times.

## 10. Kernels: numpy reference, optional Numba

The numpy path is the reference: vectorised over traces, looping over interfaces (each trace
writes its own row, no collisions). The Numba kernels (`_numba.py`: `zoe_stack`, `conv_uniform`,
`conv_at`) run `prange` over traces, no fastmath, and repeat the numpy arithmetic operation for
operation (only `+ - * /` and `sqrt`, correctly rounded, in the same order; the same affine table
index). Results are therefore **bit-identical** with and without Numba, time and depth domain,
including post-critical stacks (`test_numba_equals_numpy`, `np.array_equal`). The post-critical
complex fix-up of flagged pairs is numpy in both paths, and so is the near-critical product integration
(section 7; `zoe_stack` only flags those pairs, with `reflection.branch_near`'s comparisons: step 6).

Step 5 added three kernels with the same rule, each compared bit for bit with the numpy code it
replaces (`tests/test_seismic_speed.py`): `layers_build` (`Earth.layers`: gather through the cell map
or column, fill, thin-cell merge, half-spaces, times as the running sum of `np.cumsum`;
`Earth._layers_numpy` is the reference), `shift_build` (`earth.shift_on_axis`, the 4D time-shift
volume) and `line_sort` (the per-line ordering of vertical-line crossings, a stable sort by line and
an insertion sort within each line, = `np.lexsort`). `zoe_stack` now computes the angle-independent
terms (`1 / v^2`, `vs^2`, `d`) once per interface instead of per sub-angle (the same values). The psf
inverse along time copies the frequency bins in one block when none needs folding (the usual case;
= the bin loop, test). Vertical-line chunks run on threads (`NUMBA_NUM_THREADS`, else all cores; the
same arrays). Measured on the Drogon demo (12.5 m lattice, 485070 traces, 92 segments, 4 elements,
4 cores; `bench/demo4d_*.json`): method 1d 52 -> 12 s (layer build 28.3 -> 2.4 s, automatic-window
pre-pass 14.9 -> 1.2 s), geometry 47 -> 17 s, psf 124 -> 73 s (inverse along time 15.1 -> 6.3 s),
the whole demo 233 -> 108 s; outputs identical (the record's attributes match to the last digit). On the 1e5 x 150 bench model the layer build per element went
from 0.50 to 0.077 s. The pre-pass needs no separate kernel: it is the compiled layer build, ~10 %
of a 1d run and ~2 % of a psf run.

Registry decision. The repo's `logatlas.kernels` compiles the kernels listed in `_MODULES` at
application start (`warm_up`), wraps `prange` kernels with `one_at_a_time` (one parallel kernel at
a time, so two never oversubscribe the cores), caches compiled code on disk, self-checks every build
and honours `LOGATLAS_NUMBA=0`. Adding the seismic kernels to `_MODULES` would compile them at every
start for users who never model seismic; a local equivalent inside `logatlas/seismic/` would
duplicate the switch, cache and self-check, and a second lock would let a seismic and a modelling
kernel run in parallel at the same time. Chosen: a three-line hook, `_ON_DEMAND = {"seismic":
"logatlas.seismic._numba"}`, built only by `kernels.require("seismic")` (first call of
`synthesize`), never by `warm_up` / `wait_ready`. The seismic kernels share the lock, cache, switch
and status report; loading them from the disk cache took 0.14 s in the benchmark. Without Numba,
or with `LOGATLAS_NUMBA=0`, `require` returns None and the numpy path runs (about 25x slower).

## 11. What the tests demonstrate

| Claim | Test | Measured |
|---|---|---|
| Exact Zoeppritz = independent 4x4 boundary-condition solve, both branches | `test_zoeppritz_equals_boundary_condition_solve_random_media_both_branches` | 1.8e-15 (3000 media, 931 post-critical; asserted 1e-13) |
| Reference numbers (research 1.4): Ostrander-type case O, case H pre/post-critical, bruges' unit-test case, AVO classes I-IV | `test_case_O_reference_numbers`, `test_case_H_reference_numbers_pre_and_post_critical`, `test_bruges_unit_test_case_B`, `test_avo_class_table` | within the tables' rounding (5e-6; bruges 5e-7) |
| Identical media exactly 0; swap flips the sign; continuity at the critical angle | `test_zoeppritz_simple_properties` | exact; 1e-4 at +-1e-9 deg |
| theta = 0: exact and normal = impedance ratio; linear forms differ by a third-order identity | `test_normal_incidence_all_methods` | 1e-15 |
| Linear forms second order in the contrast | `test_linear_forms_error_is_second_order_in_the_contrast` | slopes 1.95-2.02 |
| Shuey with `b^2 p^2` = A&R; research tables of A&R, Shuey, Shuey-2 | `test_shuey_is_aki_richards_with_the_same_angle_and_means` | 1e-14; 5e-6 |
| Stack R average, complex fix-up, numba = numpy | `test_stack_reflectivity_average_and_postcritical_fixup` | 1e-15; bit-identical |
| bruges / pylops agree pre-critically (skipped if absent) | `test_cross_check_bruges_and_pylops_precritical` | 1e-5; 1e-12 |
| Ricker table error | `test_ricker_table_error_below_1e5_of_peak` (10, 30, 60 Hz) | 7.4e-8, 6.7e-7, 2.7e-6 inside; 1.0e-5 overall |
| Ricker zeros, spectrum of the table function | `test_ricker_closed_form_properties` | 2.3e-6 of the spectral peak |
| Ricker Hilbert closed form = numerical Hilbert; its table | `test_ricker_hilbert_closed_form_vs_numerical_hilbert` | 1e-11; 5.9e-7 |
| Phase rotation (90, 180, 37 deg, round trip) | `test_phase_rotation` | 1e-12; 2e-5 (two cuts) |
| `from_samples` reproduces samples, interpolates band-limited, its H | `test_from_samples_reproduces_samples_and_interpolates_band_limited` | 1e-12; 1e-5; 1e-4 |
| Causal wavelet zero before 0; normalisation; Ormsby spectrum and H | `test_causal_wavelet_is_zero_before_time_zero`, `test_normalise`, `test_ormsby_closed_form_spectrum_and_hilbert` | exact; 1e-12; 1e-3, 1e-4 |
| One interface at a sub-sample time = `R w(t_n - t_k)`; brute force agrees to its snapping | `test_single_interface_at_a_subsample_time_and_brute_force` | 2.6e-7 inside, 7.3e-6 outside the support (per \|R\|) |
| Two-way times by hand | `test_two_way_times_by_hand` | 1e-15 s |
| Wedge at 120 thicknesses = two-wavelet sum; tuning thickness and amplitude | `test_wedge_every_thickness_and_tuning` | per-sample table bound; 0.38970 / f_p (0.389848, flat maximum), 1.4462600 r (1.446260) |
| 4D shift by cross-correlation at 4 ms | `test_4d_time_shift_measured_by_cross_correlation` | 6e-12 s off `2 h (1/v2 - 1/v1)` |
| Angle stretch `R w(cos theta (t - t_k))` | `test_angle_stretch_single_angle` | per-sample table bound |
| Stack quadrature convergence; average-first exact | `test_stack_quadrature_convergence_and_average_first` | section 7 table; 1e-15 |
| Stack across / just below a critical angle (product integration) | `test_stack_across_a_critical_angle` | Gauss-Legendre alone 0.23; now 2.6e-7 without stretch, 4e-4 / 2e-6 with it at n_q 3 / 5; coefficient 1e-8 of adaptive quadrature (1e-11 measured); at the window's edge (0.74 / 0.76 widths) inside 1e-6, outside 3e-5 (Gauss-Legendre) |
| Near-critical pairs: any chunk size, each distinct media pair once, the compiled kernel's flags | `test_near_critical_chunks_do_not_change_the_result`, `test_near_critical_pairs_integrated_once_and_flagged_in_the_kernel` | bit-identical; 47 integrations for 1175 pairs (1175 before) |
| Post-critical time path = frequency path | `test_postcritical_time_path_equals_frequency_path` | 1.7e-6 / 3.3e-6 \|R\| |
| Causal wavelet: nothing before `t_k`, not time-reversed | `test_causal_wavelet_nothing_before_the_reflector` | exactly 0 before; 1e-13 after |
| `time_reference="base"`, time-shift volume | `test_time_reference_base_and_timeshift_volume` | bit-identical; 1e-15 s |
| Unchanged-trace skip = recomputation | `test_unchanged_trace_skip_is_exact` | bit-identical, 44 traces copied |
| Numba = numpy (time and depth, post-critical included) | `test_numba_equals_numpy` | bit-identical |
| Batch = element by element; streaming = in memory | `test_batch_equals_element_by_element`, `test_streaming_callback_equals_in_memory` | bit-identical |
| Zero-thickness and 4 mm cells = model without them | `test_zero_thickness_cell_equals_model_without_it` | bit-identical |
| Fill rules (copy, background, active mask) | `test_fill_rules` | bit-identical to the hand-filled model |
| API rules (no v_overburden default, unknown method, psf needs dx / dy, dz needed, no half-spaces) | `test_api_rules` | raises / zeros |
| Report, Nyquist warning, thin-cell count | `test_report_records_choices_and_sampling_warning` | - |
| Depth trace = continuous trace at `t(z)`; td_reference own / base | `test_depth_output_evaluates_the_continuous_trace_at_t_of_z`, `test_depth_reference_own_vs_base_4d` | 2e-5 r; 1e-12, within 1 m |
| QC reflectivity | `test_reflectivity_qc_function` | 1e-15 |
| On-demand kernel not in the warm-up | `test_on_demand_kernel_is_not_in_the_warm_up` | - |
| Geometry: planar refine, corner convention, faults, cell tops, clamp, gathers | `test_seismic_geometry.py` (5 tests) | 1e-9; exact |
| Vertical lines through inclined pillars, faults (normal, reverse, steep reverse, none, a fault gap) and the lead's thick-layer grid: crossing depths, side-surface boundaries, cells, fault-gap lines | `test_vertical_lines_exact_through_inclined_pillars_and_faults` (6 grids, 3000 lines over and around each) | crossings on their planes to 1e-9 m, every other boundary at a true column change; 0 of the line length in a wrong cell (0.05 m sampling; 0.5-1.0 % before step 6); the fault-gap lines exactly the true ones, at the fault plane to 1e-6 m |
| The vertical-line pass gives its freed work memory back (glibc), output unchanged | `test_vertical_lines_give_freed_work_memory_back` | called once per pass; bit-identical |
| Vertical pillars: exact = vertical mode; lattice = refine at the same positions | `test_vertical_pillars_exact_equals_vertical_mode_and_lattice_equals_refine` | 1e-6 of the peak (traces), identical cells |
| Inclined pillars: lattice = refine; vertical mode warns and is 0.1-2 m off | `test_inclined_pillars_lattice_vs_refine_and_vertical_mode_error` | 1e-9 m |
| Lattice ij <-> xy, inline numbering, covering; nodes outside the grid empty, no warning | `test_lattice_round_trips_and_covering`, `test_outside_nodes_are_empty_and_reported` | 1e-9 m; output 0 |
| Earth cell map; thin missing cells need no fill; thick inactive raises; changed traces | `test_earth_cell_map_gathers_each_segment_and_thin_missing_cells_need_no_fill` | exact |
| Drogon via xtgeo: ACTNUM, pillar deviation, exact chosen | `test_from_xtgeo_drogon_reads_pillars_actnum_and_chooses_exact` | 653764 active; 322 m max, 32 m median |
| npz and SEG-Y round trips; `Lattice.from_segy`; depth interval, delay rounding | `test_seismic_output.py` (3 tests) | bit-identical data; azimuth 0.003 deg, spacing 2e-3 m (cm headers) |
| Step-5 speed-ups = the code they replace: compiled layer build (every fill rule, half-space choice, cell map, errors), time-shift volume, per-line crossing order, psf time inverse by block copy, vertical lines on threads; psf in one pass per stack = all stacks in one pass | `test_seismic_speed.py` (20 tests) | bit-identical |
| **psf**: laterally invariant model = 1d (stretch on / off; post-critical stack) | `test_laterally_invariant_model_equals_1d`, `test_laterally_invariant_postcritical_equals_1d` | 8.5e-7 / 1.2e-6; 4.4e-7 of sum \|R\| (limit sum \|R\| (1e-5 + table bound + band tail)) |
| psf with H independent of k = 1d for a laterally varying model | `test_h_independent_of_k_equals_1d_for_a_laterally_varying_model` | 2.8e-6 of sum \|R\| (same limit) |
| Planar dipping reflector 15 / 30 / 40 deg, theta 0 / 25: `r w(cos theta cos phi (tau - tau0))`, `r cos phi` without dip correction | `test_planar_dipping_reflector` | 1.1e-5 to 3e-5 r (limit 5e-5 r) |
| Dips 52 / 60 deg beyond max dip + taper not imaged | `test_dip_beyond_the_aperture_is_not_imaged` | 3.9e-5, 1.8e-5 r (limit 5e-5) |
| No lateral wrap-around (layer ending at one edge); no time wrap-around (fault tails) | `test_no_lateral_wraparound_from_a_reflector_at_one_lattice_edge`, `test_no_time_wraparound_of_fault_tails` | 1.4e-4, 2.7e-4 of the peak (limits 5e-4, 1e-3) |
| psf Numba = numpy; exponential recurrence vs 80-bit | `test_numba_equals_numpy` (psf), `test_exponential_recurrence_error` | 7.6e-15 of the peak; 4.8e-13 (direct exp 5.1e-13) |
| psf batch = element by element, output real | `test_batch_equals_element_by_element_and_output_is_real` | bit-identical |
| Point scatterer: spectrum inside cone and band, symmetric; azimuthal max dip; dip-azimuth convention | `test_point_scatterer_spectrum_in_the_cone_and_band_and_symmetric`, `test_point_scatterer_azimuthal_max_dip`, `test_azimuth_convention_dip_direction_clockwise_from_north` | 3.5e-7 energy beyond 55 deg, 7.5e-11 beyond the band, symmetric 2.5e-16; amplitudes 1 / 0 / 0.5 to 5e-3 |
| psf 4D (time_reference, time shift) and depth output vs 1d | `test_4d_outputs_and_depth_consistent_with_1d_for_a_laterally_invariant_model` | invariant bound; identical shifts; depth 9.3e-6 of the peak (limit 1e-4) |
| psf whole-element skip = recomputation | `test_whole_element_skip_only` | bit-identical |
| psf single precision | `test_single_precision_within_1e5_of_the_peak` | 1.1e-7 of the peak |
| psf lattice sampling warning | `test_lattice_sampling_warning_and_report` | warns at 12.5 m, not at 4 m |

Run: `.venv/bin/python -m pytest tests/test_seismic_*.py -q`, and again with `LOGATLAS_NUMBA=0`
(the Numba-only comparisons then skip).

## 12. Performance

**What.** Wall time of `synthesize` per batch element (one realisation at one time step) and the
kernel rates: placements/s (one reflection coefficient's wavelet added to one trace; ~20 taps at
4 ms for the 30 Hz Ricker, `20/cos(theta)` with stretch) and Zoeppritz evaluations/s.

**How.** `.venv/bin/python scripts/bench_seismic.py` (2026-12-10, commit ffc9729): random layered
models of 1e4 / 1e5 traces (100 x 100, 316 x 316) x 50 / 150 cells over a 300 m interval, half-spaces
above and below, 3 stacks (5-15, 15-25, 25-35 deg), `n_q=3`, Ricker 30 Hz, dt 4 ms, automatic window,
float32 output in memory; 2 batch elements with Numba, 1 without; Numba on and off
(`LOGATLAS_NUMBA`); stretch on and off. Machine: 4 cores (Intel Xeon 2.1 GHz), 15.7 GB, Python
3.13.18, numpy 2.5.5, scipy 1.18.1, numba 0.68.1 (4 threads, OpenMP layer). Raw numbers:
`docs/seismic/bench/bench_2026-12-10.json`.

**Why.** The user runs many realisations x time steps; seconds per realisation-step for a given grid
size is what budgets a run. The brief set the reference rates from the research: 1D placement
2.9e7/s with 32 taps on 4 threads (9e8 taps/s) and Zoeppritz 2.6e8/s.

**Result.** Seconds per realisation-step, 3 stacks:

| traces x layers | Numba, stretch (default) | Numba, no stretch | numpy, stretch | numpy, no stretch |
|---|---|---|---|---|
| 1e4 x 50 | 0.21 | 0.11 | 4.7 | 2.0 |
| 1e4 x 150 | 0.74 | 0.27 | 18.1 | 7.7 |
| 1e5 x 50 | 1.92 | 1.07 | - | - |
| 1e5 x 150 | 6.23 | 3.84 | - | - |
| 1e5 x 150, dt 2 ms | 7.87 | | | |
| 1e5 x 150, 4D: 5 steps, 20 % of columns change per step | 2.98 (64 % of traces copied) | | | |

* Rates (Numba): 3.6-4.9e7 placements/s at 4 ms (0.8-1.0e9 taps/s), 2.5e7/s at 2 ms (~1.1e9 taps/s):
  the research rate. Zoeppritz 1.5-2.2e8/s (0.6-0.85 of the research rate; reflectivity is 12-22 %
  of the run, so not worth more work). The numpy path: 1.0-1.2e6 placements/s, 3-6e6 Zoeppritz/s.
* Where the time goes, 1e5 x 150 with stretch, per element: synthesis 3.4 s, layer stacks 1.25 s
  (numpy gathers, fill, thin cells, times), reflectivity 0.8 s, automatic-window pre-pass 0.6 s.
  Without stretch synthesis drops to 1.1 s and the layer stacks plus the pre-pass are half the run:
  the compiled layer builder of step 5 (section 10) took the layer build from 0.50 to 0.077 s per
  element; settings and the step-5 measurements: [performance.md](performance.md).
* Stretch costs `n_q` syntheses per stack against one without; choose `angle_stretch=False` only when
  it is physically right (wavelets from the real angle stacks), not for speed.
* Output memory: 1e5 traces x 3 stacks x ~90 samples x 4 B = 105 MB per element; stream with
  `batch_callback` for many elements.

### 12.1 Method psf

**What.** Seconds per realisation-step of `synthesize(method="psf")` and the peak resident memory of
the process during the call (model arrays, output and Python included; high-water mark reset after
the model is built), on the benchmark models above: lattices 100 x 100 and 316 x 316 at 25 m, 50 / 150
cells, 3 stacks with `n_q=3`, max dip 45 deg, taper 5 deg, reference velocity from the grid (2871 m/s),
Ricker 30 Hz, dt 4 ms, automatic window, 2 batch elements (1 for the numpy reference and the 1e6
case); plus method 1d on the same model, single precision, and a 1000 x 1000 lattice (1e6 traces) x 50
cells for the memory plan.

**How.** `.venv/bin/python scripts/bench_seismic.py --method psf` (2026-12-10, commit 2578625), every
case in its own process. 4 cores (Intel Xeon 2.3 GHz; the 1d run above had 2.1 GHz), 15.7 GB, Python
3.13.18, numpy 2.5.5, scipy 1.18.1, numba 0.68.1 (4 threads, OpenMP). Raw numbers:
`docs/seismic/bench/bench_psf_2026-12-10.json`. This container ran about 1.5x slower than the one
before a restart (same code: 1e5 x 150 psf 5.4 s, 1d 3.2 s, 1e6 x 50 42 s), so compare cases within a
run; timings on shared cloud machines vary by tens of percent.

**Why.** The same budget question as for 1d; psf adds lateral FFTs per frequency and spectra that
scale with traces x frequencies, so memory is the second limit.

**Result.** Seconds per realisation-step, 3 stacks, peak memory with the stretch:

| traces x layers | Numba, stretch | Numba, no stretch | numpy, stretch | numpy, no stretch | peak memory |
|---|---|---|---|---|---|
| 1e4 x 50 | 0.64 | 0.32 | 3.2 | 2.6 | 0.74 GB |
| 1e4 x 150 | 0.80 | 0.57 | 6.7 | 6.5 | 1.0 GB |
| 1e5 x 50 | 4.8 | 3.2 | - | - | 2.4 GB |
| 1e5 x 150 | 7.0 | 5.1 | - | - | 3.1 GB |
| 1e5 x 150, single precision | 6.4 | | | | 2.3 GB |
| 1e5 x 150, method 1d (same run) | 4.9 | | | | 1.4 GB |
| 1e6 x 50, double (3 passes, one per stack) | 64 | | | | 7.7 GB |
| 1e6 x 50, single | 54 | | | | 5.3 GB |

* psf costs 1.4x method 1d at 1e5 x 150 with the stretch (same run). Per element at 1e5 x 150:
  DTFT 2.6 s, lateral FFTs 1.2 s, layer stacks 0.5 s, reflectivity 0.95 s, inverse DFT 0.6 s, filter
  0.5 s, pre-pass 0.5 s. Padded lattice 343 x 343, period 0.84 s, 99 band frequencies up to 117 Hz.
* Memory at 1e6 traces: spectra 4.6 GB per pass (3 sub-angle sets x 102 frequencies x 1e6 x 16 B),
  model 1.5 GB (vp, vs, rho, interfaces in float64), output 1.1 GB (float32), ~0.6 GB else: 7.7 GB;
  single precision 5.3 GB. With 150 layers the model is 4.5 GB: ~10.7 GB double, ~8.3 GB single
  (estimated, not run). 16 GB holds 1e6 traces in either precision; beyond that, single precision or
  `batch_callback` streaming (the output of only one element in memory).
* The spectra of all 9 sub-angle sets (13.7 GB) exceed the 4 GB budget at 1e6 traces, so each stack is
  a pass and the layer stacks, reflectivity and exponentials are recomputed per pass: the DTFT then
  takes 45 % of the run. A larger `memory_gb` where memory allows puts all stacks in one pass
  (measured in [performance.md](performance.md)).
* The 25 m benchmark lattice is too coarse for 45 + 5 deg at 30 Hz: the steepest dips alias above
  38 Hz, where the Ricker is still 0.89 of its peak (warning; 8 m needed for the whole band). The
  cost does not depend on it; the image does (section 7a.2).
* 300 layers, 1e6 traces with 150 layers, 1 / 2 / 4 threads and the Drogon multi-realisation run:
  step 5, [performance.md](performance.md).
* Step 6 (review, section 15): the exact near-critical stacks (section 7) and side-surface cuts (3.1a)
  cost Drogon 0.45 s of reflectivity per element and +17 % geometry; measured in performance.md, "After the
  step-6 review" (Drogon 1d 10 x 4 112 s, psf 543 s; demo 88 s).

## 13. Approximations and limits, in one place

* Primaries only: no multiples, transmission loss, attenuation, mode conversion in the output (the
  converted waves enter only through the exact P-P coefficient), noise.
* Angle domain: theta is the local incidence angle at every interface (as in migrated angle
  gathers), not derived from offsets by ray tracing; the same theta at every interface regardless of
  the layer velocities above it.
* Method 1d: each trace sees only its own column; lateral resolution (Fresnel zone, migration
  aperture, dip limits) is method "psf".
* Method psf: a stationary resolution function (the same PSF everywhere: no overburden effects,
  shadow zones or acquisition footprint); one constant reference velocity for the dip <-> wavenumber
  mapping (a target 15 % faster than `v` has its dips misjudged by ~15 % in tan phi; times are exact
  regardless); the illumination is a plain dip cone (or a user function of dip and azimuth), the same
  for every stack angle; Born / primaries only, no transmission or multiples; the reflectivity is the
  vertical contrast of vertically adjacent cells (staircase interfaces of a corner-point grid are
  imaged as staircases, smoothed by the PSF); the lattice is taken as regular, its edges continue flat
  into the pad (diffractions from the lattice ends: 2e-4 r at 1 km on a 30 deg reflector); lateral
  sampling must carry the steepest illuminated dips (warning, refine laterally).
* Wavelet tables: error `max(7.4e-10 f_p^2, 1e-5)` of the peak for the Ricker; Ormsby truncated at
  the user's `length`; `from_samples` assumes the wavelet is zero outside its samples.
* Output samples are exact values of the continuous trace; aliasing is the user's choice of `dt`
  (warning above 2e-3 relative spectrum beyond Nyquist).
* Thin cells (< 0.01 m) traversed at the velocity of the medium above: < 0.013 ms.
* Corner-point grids: exact vertical lines (3.1a), cut at the interfaces and at the column side
  surfaces; for non-parallel pillars the side surface is the pillar quad at each depth, which differs
  from the trilinear hexahedron's face by `t (1 - t) dz ds` (Drogon p99 0.45 m laterally).
  `pillars="vertical"` (column at the mean depth) only for vertical pillars. Lattice nodes outside the
  grid are empty traces; a line through a fault gap gets the `above` / `below` reflection at the fault
  plane. A line's half-spaces are per trace: a stretch outside every cell before its first cell takes
  `above` (and after its last `below`) even where it lies below one wall's base (above another's top).
* Exact Zoeppritz needs `vs > 0` (no fluid layers).
* Automatic window: built from the support of `w`; long `H[w]` tails of post-critical events beyond
  it are not shown (values inside the window are complete).

## 14. Using it

```python
import logatlas.seismic as seis

geom = seis.TraceGeometry.from_zcorn(coords, zcorn, refine=(2, 2))
earth = seis.Earth(geom, vp, vs, rho,                      # (n_real, n_step, ni, nj, nk)
                   above=(2600, 1200, 2.35), below=(2700, 1300, 2.40),
                   fill="copy", v_overburden=2000.0, step_axis=1)
out = seis.synthesize(earth, seis.Wavelet.ricker(30),
                      stacks=[(5, 15), (15, 25), (25, 35)], dt=0.004,
                      time_reference="own", timeshift=True)
out.data            # (n_real, n_step, 3, nx, ny, nt) float32; out.t, out.x, out.y
out.timeshift       # (n_real, n_step, nx, ny, nt): t_own - t_base on the base time axis
out.report          # what was assumed, filled, clamped, warned; timings; kernels used
```

Method psf on the same earth:

```python
out = seis.synthesize(earth, seis.Wavelet.ricker(30), method="psf",
                      psf=seis.Illumination(max_dip=45, taper=5),   # velocity=None: from the grid
                      stacks=[(5, 15), (15, 25), (25, 35)], dt=0.004)
out.report["psf"]   # reference velocity, pads, period, band, passes, lateral sampling check
```

Building blocks: `Earth.layers(index, traces)` gives the media and exact `t_k` of every trace;
`reflection.interface_reflectivity(vp, vs, rho, theta, weights, method, average)` gives the
weighted `R_k` per stack (real and imaginary parts); `synth.angle_plan` the sub-angles, weights and
stretch factors; `Wavelet.spectrum` the exact spectrum of the wavelet the 1D path uses.

## 15. Review (step 6)

An independent theory review of every part of the engine (2026-12-11), with checks that do not use the
engine's own code where possible (scripts kept outside the repository; their results are here). Verdicts:
**correct** (checked, nothing to change), **fixed** (a defect, with a test that failed before and passes
after), **note** (correct, documentation added).

| # | Item | How it was checked | Verdict |
|---|---|---|---|
| 1 | Exact Zoeppritz, sign and phase incl. post-critical; `conj(R)` for numpy's positive frequencies; `Re R w + Im R H[w]` | Own 4x4 boundary-condition solve in numpy's convention (`exp(+i w t)`, evanescent `Im q < 0`), conjugated: 3.8e-15 over 3000 random media (1118 complex); bruges returns the numpy-convention value. End to end: the 1d trace of case H at 40 / 45 / 60 deg = an FFT synthesis of the own-solve coefficient with the analytic Ricker spectrum to 6e-6 of the peak; the opposite Hilbert sign is off by 0.26-1.1 | correct |
| 1 | Aki-Richards, Shuey (angle definitions) | bruges to 8e-17; the forms derived again (both at the mean of the incidence and transmission angles, as documented; `shuey_at` at a given angle) | correct |
| 1 | Angle stacks: Gauss-Legendre sub-angles, R averaged first | Mean of 3000 single-angle traces vs the stack: a range containing (or ending within ~2 deg below) a critical angle was 23 % off at n_q 3 (10 % at 5, 2 % at 21): R has a square-root branch point | **fixed** (section 7, design.md 38): product integration for interfaces with a critical angle within 0.75 range widths (`test_stack_across_a_critical_angle`, 0.214 before); each distinct media pair once, flagged in the compiled kernel (`test_near_critical_pairs_integrated_once_and_flagged_in_the_kernel`). Cost: Drogon 1d 10 x 4 reflectivity 20 -> 38 s of 112 s (44 million near pairs, ~60 traces per distinct pair) |
| 2 | Wavelet tables (0.01 ms), angle stretch `w(t cos theta)`, normalisation | Table vs closed form at 10-100 Hz: w within the 1e-5 cut (the interpolation bound `7.4e-10 f_p^2` is below it), H[w] within 1e-5 of its peak; stretch: each sub-angle its own `cos theta_q`, peak kept (NMO-stretch convention) | correct |
| 3 | TWT, `v_overburden` / `twt_top`, depth output, `td_reference` / `time_reference`, time-shift volume | Public-API spot check against hand-computed times (a 5 mm cell at the medium above, as documented); read against the equations: cumulative `2 h / v` from the datum, merged thin cells at the medium above (< 0.013 ms), the shift linear in base time inside a cell (exact: both times are linear in depth there), linear from the datum, constant below the base | correct |
| 3 | `skip_unchanged` (1d per trace, psf whole element), thin-cell merge, fill modes, cell -1 | A 1d trace depends only on the cells its own segments sample (incl. the fill source, which is one of them), the active mask and its depths - exactly what `changed_traces` compares; psf mixes traces, so only whole elements are skipped | correct; note: `fill="copy"` may copy from a valid cell thinner than `h_min` (merged into the medium above for its own interface, but still the nearest valid cell) |
| 4 | psf: `H(k, f_tau)`, `tan phi = v k / (4 pi f_tau)`, dip stretch, `1 / cos phi` dip correction, illumination, period, Hilbert-tail period | Derivations repeated; the lead's Born argument for the dip correction verified and written into 7a; the period covers window + stretched support (+ the Hilbert support when the pre-pass finds a complex coefficient - with item 1's fix that includes ranges reaching a critical angle) | correct; note added (7a.2): model dips steeper than the aperture alias into it at the top of the band (60 deg into a 50 deg cone from 0.815 `f_max`, Ricker ~1e-3) |
| 5 | Real grids: column switch at leaning pillars, entries / exits, fault-gap lines | Analytic grids (exact truth): 0.5-1.0 % of the line length in a wrong cell (4.0 % inside the lead's grid); fault-gap lines empty | **fixed** (3.1a, design.md 39): exact side-surface crossings; 0 wrong on six grids, the fault-gap lines exact (`test_vertical_lines_exact_through_inclined_pillars_and_faults`, `scripts/seismic_check_pillars.py`); Drogon: trilinear-hexahedron mismatch 0.41 % -> 0.045 % of the line length, base stack 3.0 % RMS change, geometry +17 %. The pass's freed work memory is given back (glibc; `test_vertical_lines_give_freed_work_memory_back`): without it every later stage's peak was 1.5-2 GB higher |
| 6 | Demo: post-critical pairs; stripes in the time-shift map | Per-facies properties and critical angles from the demo's own rock physics; a per-column sum of `2 h (1/v_mon - 1/v_base)` from the cells alone | answered: soft oil sand (Krief-type exponent 4.5, porosity to 0.38, Vp 1850-2010 m/s) on calcite stringers, critical 20.9-22.7 deg - plausible but at the soft end; the stripes are the grid's net-sand pattern along its rows (median 0.002 ms from the per-column sum), not an artefact |
| 7 | Docs against code | Every number touched by items 1-6 re-measured (`bench/bench_step6_2026-12-11.json`, `bench/demo4d_2026-12-11.json`) | corrected: README "followed exactly" (now true, with the convention), psf cost ratio 1.4x -> 1.8-2.1x, 3.1a / 13 vertical-line text, the gridmap module docstring (it still described the mid-depth rule), geometry timings, the demo and Drogon benchmark numbers |

**Open (not changed; for the user or the lead).**

* `n_q = 5` as the default for a stack whose range reaches a critical angle: with the stretch, n_q = 3 is
  4e-4 of the peak off there, 5 gives 2e-6 (the report says so); it costs 5/3 of the synthesis.
* The demo's rock physics (Krief-type exponent 4.5 instead of Krief's 3) makes its high-porosity sands
  soft enough to be post-critical at 21-23 deg on calcite: illustrative, but a reason for its
  post-critical and near-critical counts.
* The side-surface convention (horizontal rulings between two pillars) against the trilinear hexahedron's
  face: 0.045 % of Drogon's line length; exact hexahedral faces are possible (one quadratic per cell side
  instead of one per column side) at more cost.
* `fill="copy"` may copy from a valid cell thinner than `h_min`; a line's half-spaces are per trace
  (section 13); an interior missing stretch (cell -1) takes the fill rule.
* The near-critical integration runs in numpy (1.8 microseconds per distinct pair, Drogon 0.45 s more
  per element); a compiled version would matter only for models whose near-critical pairs rarely repeat
  (not the benchmark models: 1e6 x 150 reflectivity 5.8 s, 5.9 s before the review).

## References

Aki, K. and Richards, P. G. (1980, 2002). Quantitative Seismology, ch. 5 (explicit P-P coefficient;
complex coefficients beyond critical).
Shuey, R. T. (1985). A simplification of the Zoeppritz equations. Geophysics 50, 609-614.
Ostrander, W. J. (1984). Geophysics 49, 1637-1648 (the shale / gas-sand case O of research.md 1.4).
Rutherford, S. R. and Williams, R. H. (1989); Castagna, J. P. and Swan, H. W. (1997) (AVO classes;
the parameter sets of the class table were constructed in research.md 1.4).
Kallweit, R. S. and Wood, L. C. (1982). The limits of resolution of zero-phase wavelets. Geophysics
47, 1035-1046 (Ricker tuning; research.md 5).
NR seismic-forward documentation (orientation of the wavelet, fill defaults; research.md 2.3, 4.1).
Full list and equations: `docs/seismic/research.md`.
