# Property modelling in LogAtlas - methods note

This note describes what the modelling engine (`logatlas/modeling/`) does, why, and
where it approximates. It is written for someone who knows Petrel- or RMS-style
property modelling and wants to judge whether the numbers LogAtlas shows can be
trusted when playing with parameters before committing to them in the real
modelling package. Every statistical claim in it is demonstrated by a test in
`tests/test_modeling_*.py`; section 12 lists them with the measured numbers.

Scope: everything between a loaded grid with wells and a set of grid properties -
facies, porosity, permeability, N/G - as single models or realisation sets.
Saturation modelling, contacts, Kv/Kh, volumetrics and simulator export live in
another module and consume these results as ordinary grid properties.

## 1. The pipeline at a glance

```
log samples --filter--> located in cells --scale up--> blocked cells (one value per cell)
blocked cells --truncate, log10, - trends, normal score--> y_d ~ N(0,1) at well cells
variogram model (in the simbox) + seed --Gaussian simulation / kriging--> y(x) for every cell
y(x) --back-transform (+ trends, 10^, clip)--> property; well cells = blocked values
```

Facies use the same Gaussian machinery, truncated at thresholds that follow
vertical proportion curves. The chain facies -> porosity (per facies) ->
permeability (per facies, co-simulated with porosity) -> N/G is a sequence of such
jobs; each can also start from an imported property.

The engine is built for an interactive loop: `modeling_preview` returns one layer
or section of the model in a few hundredths of a second, and it is **exactly** the
corresponding slice of what `modeling_run` then writes for the whole zone (same
seed, same parameters), because the Gaussian field is always computed for the
whole simbox and only the back-transform is restricted to the slice.

## 2. Conventions

| Item | Convention |
|---|---|
| Lengths | metres. Depth is TVDSS, positive down |
| Cell indices | I, J, K 1-based on the wire, K ranges inclusive |
| Variogram range | **practical range**: the distance at which the model reaches its sill (spherical) or 95 % of it (exponential `1 - exp(-3h/a)`, gaussian `1 - exp(-3h²/a²)`). Same as GSLIB and as the Spatial view of LogAtlas (`logatlas.analysis.variogram`), so ranges of different model types are comparable |
| Sill | 1: the simulated variable is a normal score. Nugget and nested-structure sills are fractions of 1 |
| Azimuth | direction of the major range, degrees clockwise from north, geographic (not grid-relative) |
| Minor range | perpendicular to the azimuth within the layering; must not exceed the major range |
| Vertical range | across the layering, in metres of simbox thickness = layers x mean layer thickness of the zone |
| Dip | degrees the major axis plunges below the layering along the azimuth; default 0 (the simbox already follows the layers) |
| Percentiles | **P10 = 10 % of the values are lower** (the low case); P90 = 90 % are lower (the high case). This is the cumulative convention of statistics and the **opposite** of the exceedance convention of reserves reporting (SPE-PRMS: P90 = low). Every label says "P10 (low)". Cell-wise P10 / P50 / P90 properties of a realisation set are summaries, not realisations (section 7.10) |
| Seed | integer. A realisation is identified by (seed, realisation index); see section 8 |
| Sample weights | along-hole length (`DMD`) for averaging inside a cell; the filter's weighting (`W`: md / tvd / equal) for raw-log statistics; declustering weights (mean 1) for blocked-cell statistics |

## 3. Scale-up of well logs ("blocked wells")

Samples are taken only through `Project.samples(curves, Filter)`, so every data
selection of the app applies to modelling without special code: wells, cutoffs on
any curve, the inclination and position-uncertainty cutoffs (`INCL`, `TVDUNC`),
manual exclude-intervals and the sample weighting. The filter's *zone* selection
is deliberately ignored: the interval to model is chosen by grid layers.

Each sample is assigned to the cell that contains its (X, Y, TVDSS) point (xtgeo's
point-in-cell search, the same as the Grid QC view) and the samples of a cell are
averaged:

| Option | Meaning |
|---|---|
| `method` | `arithmetic` (additive properties: porosity, N/G, bulk volumes), `harmonic` (flow across layers), `geometric` (uncorrelated lognormal permeability), `median`, `rms`, `minimum`, `maximum`. Harmonic and geometric ignore non-positive values. Discrete logs always take the code with the largest length ("most of") |
| `weighting` | `length` (default): each sample counts with the along-hole length it represents - the "treat log as lines" answer to within one sample spacing, because a sample's whole length goes to the cell its point is in. `equal`: every sample counts once ("as points") |
| `minSamples`, `minCoverage` | drop cells the well merely clips. Coverage = along-hole length in the cell / cell thickness, capped at 1. For a deviated well the along-hole length exceeds the thickness penetrated, so a corner clip of an inclined well can pass `minCoverage` (Drogon Valysar: 21 cells of A-4 have coverage >= 0.5 by along-hole length but < 0.5 by vertical length); for a lateral neither definition means "fraction of the cell sampled" - use `minSamples` and the filter there |
| `biasCurve` | bias to a discrete (facies) log: the cell gets its most-of code first and the continuous average uses only the samples of that code, so a sand cell is not diluted by its shale streaks |
| `zoneMatch` | (default on) a sample is used only if its zone log equals the grid zone of its cell |

Two wells in one cell give one blocked value (all samples pooled).

**Horizontal and high-angle wells** change the character of blocked data:

* A lateral puts many cells in *one layer* (Drogon's A-4: 31 cells in 8 layers of
  Valysar; the synthetic test lateral: 30 cells in one layer). Those values are
  honest conditioning data and are honoured, but they are clustered and usually
  placed on purpose in good rock. Counted equally they bias the histogram: in
  Drogon Valysar the blocked mean of PHIT is 0.194 with all wells, 0.182 without
  A-4, and 0.182 again with A-4 when declustering weights are used.
* Their vertical position is the least certain (a small inclination error
  integrates over a long reach). Where the path is drawn in the wrong layer, or
  across a zone boundary of the grid, rock of one layer or zone conditions
  another. `zoneMatch` removes the worst of it (Drogon Valysar: 279 of 6 651
  samples carry another zone's log); the `TVDUNC` cutoff and exclude-intervals
  let the user remove what they do not trust.
* Along-hole continuity in a lateral is lateral continuity along one line. It
  must not be mistaken for the field's lateral variogram (section 6).

## 4. The simulation box ("simbox")

Gaussian algorithms need a regular lattice and a stationary covariance; a
corner-point grid offers neither. As in Petrel's simbox and the simulation box of
RMS, LogAtlas works in the **index space of one zone**: cell (i, j, k) sits at

```
(i * dx, j * dy, k * dz)
```

with `dx`, `dy` the median I- and J-edge lengths of the zone's active cells and
`dz` their mean thickness. The box is cropped to the columns with an active cell.
Layers follow the stratigraphy, so "lateral" correlation follows the beds -
through folds and across faults - which is where depositional continuity was
before deformation.

A variogram is specified in real units and geographic orientation. For an index
lag (di, dj, dk) the engine forms the map offset from the **mean direction** of the
grid's I and J edges,

```
h = di * dx * u_I + dj * dy * u_J        (east, north),      v = dk * dz
```

and evaluates the model at `(h, v)`. Rotated, sheared and left-handed grids
therefore honour the azimuth (tested on a grid rotated 30° with a flipped J axis).

What is lost, and why the industry accepts it:

* One `dx`, `dy` for the zone: where cells are much larger or smaller than the
  median, real distances are mis-stated by that ratio. Geomodelling grids are
  built near-regular laterally, so this is small.
* One `dz`: with proportional layering a layer is thinner where the zone is
  thinner. The vertical range is honoured in *layers*, i.e. it shrinks and swells
  with zone thickness. `modeling_describe` reports the P10/P50/P90 of zone
  thickness so the size of this effect is visible (Drogon Valysar: 11.5 / 16.4 /
  22.6 m against a mean of 17.2 m). This is geologically reasonable for
  proportional (conformable) layering and wrong for layers truncated by erosion
  or onlap, where an RMS-style choice of reference surface would be better.
* Faults: cells juxtaposed across a fault are neighbours in space but may be far
  apart in index space, and vice versa. Correlation follows the pre-faulting
  stratigraphy, which is the usual intent.
* The local grid direction: the azimuth is corrected with the zone's mean axis
  directions, not cell by cell. Strongly curved grids would need a locally
  varying azimuth, which is not implemented.

## 5. The transformation sequence ("data analysis")

The Gaussian model needs a stationary N(0, 1) variable. Per interval - and per
facies when modelling by facies - the blocked values `z` are transformed in this
fixed order, and the simulated field is transformed back in the reverse order:

```
w = log10( truncate(z) )                              working variable (log10 optional)
r = w - m_v(k) - m_l(i, j)                            residual after the trends
y = G⁻¹( F(r) )                                       normal score
```

* **Input truncation** sets values outside [min, max] to the limit (count
  reported). **log10** is offered for permeability-like data; non-positive values
  are dropped with a count.
* **Vertical trend** `m_v(k)`: one value per layer. `data`: a straight line is
  fitted to the blocked cells against layer number and the layer means of what it
  leaves are smoothed with a triangular window (half-width `smooth` layers),
  which also fills layers without data; smoothing departures from a line keeps a
  steady gradient unbiased at the top and base of the zone. `linear`: the line
  alone. `user`: values from top to base, resampled to the layers.
* **Lateral trend** `m_l(i, j)`: a polynomial surface of order 1 or 2 in simbox map
  coordinates, least-squares fitted to what the vertical trend leaves. It is
  clipped to the range of values it takes at the wells - a trend is not
  extrapolated beyond its support. Order 1 needs data in 4 columns, order 2 in 7.
* Both trends are estimated with the declustering weights (below), so one
  lateral does not outvote the vertical wells of its layer.
* The trends are **additive** in the working variable and the residual is assumed
  stationary: one distribution and one variogram for the whole interval or
  facies. A residual whose variance changes with the trend (heteroscedasticity)
  is not modelled; the QC histogram and the per-layer profile show when that
  assumption is strained.

**Normal-score transform.** One monotone table maps residual to score and back
(GSLIB `nscore` / `backtr`). For sorted values `r_(i)` with weights `w_i`,

```
p_i = ( Σ_{j<=i} w_j - w_i / 2 ) / Σ_j w_j ,      y_(i) = G⁻¹(p_i)
```

and the back-transform interpolates linearly in probability between table
points: `r = interp(G(y); p, r)`. Tails: below `p_1` and above `p_n` the table
returns its smallest / largest value - there is **no extrapolation** beyond the
data. Equal values (spikes at 0, at an N/G of 1) are ranked in a fixed random
order (GSLIB's random despiking), so the scores inside a spike carry no spatial
pattern, and all of them map back to the tied value.

The table is built from the **target distribution**, which the user chooses:

| `distribution.source` | Table built from | Use |
|---|---|---|
| `blocked` | blocked cells, equal weights | wells are a fair sample (default) |
| `declustered` | blocked cells, declustering weights | clustered or preferentially placed wells; proposed automatically when a lateral is present |
| `logs` | the raw log samples behind the blocked cells (their trend removed). The samples of a cell **share that cell's declustering weight**: `w_s = w_cell · W_s / Σ_{s' in cell} W_s'` (`W` the filter weight), so every cell counts once however many samples it holds | cells are much thicker than the scale of heterogeneity one wants the histogram to keep. Reproduces the log-scale spread within cells and the declustering between cells |
| `normal` | parametric: `N(shift, scale)` for the residual, **truncated to the output range** (below) | few data. `mean`, `std` are the parameters of the law before truncation (in log10 units when `log` is on); omitted, they come from the declustered data |
| `lognormal` | same in log10 space | `mean`, `std` are the **arithmetic** moments of the property before truncation: `σ²_ln = ln(1 + std²/mean²)`, `μ_ln = ln(mean) - σ²_ln/2` |

Because the *same* table transforms the data forward and the field back, well
cells are reproduced exactly whatever the choice, and the back-transformed field
has the target histogram wherever the field is N(0, 1). With `declustered`,
`logs` or a parametric law the blocked scores themselves are not N(0, 1) under
equal counting (their mean and standard deviation are reported), which is the
point: the data are then a biased or smoothed sample of the target.

Why the per-cell normalisation matters: a lateral cell holds the whole length of hole
that runs through it. On Drogon Valysar a cell of the horizontal well A-4 holds 174
log samples, a vertical-well cell 6. Weighted by sample (length) A-4 makes 68 % of
the raw-log target and the target mean is 0.230; with the normalisation each cell
keeps its declustering weight, A-4's share is its declustered 7.7 %, and the target
mean is 0.182 (the declustered mean) with a standard deviation of 0.098 (blocked
cells: 0.094; the extra spread is the within-cell variability the option is for).
`modeling_data` reports every well's share of each candidate target
(`blocked.wells[].blockedShare`, `declusteredShare`, `rawSampleShare`) and of the target
in use (`transform.distribution.wellShares`), so dominance by one well is visible for
every choice.

With trends and a parametric law the requested moments are those of the whole
field: the trend is shifted so that its mean over the cells plus `shift` equals
`mean`, and `scale² = std² - Var(trend over cells)` (not less than `(0.1 std)²`).

**Declustering weights.** Cell declustering (Journel 1983; Deutsch 1989) on the
blocked cells, layer by layer: a coarse lattice of `declusterCell` metres is laid
over the map, every occupied lattice cell of a layer gets the same weight, shared
equally by the blocked cells inside; results are averaged over four origin
shifts. A vertical well keeps one unit per layer; the string of cells a lateral
places in a layer shares about one unit per lattice cell it crosses. Default
size: the average well spacing, `sqrt(footprint area / number of wells)`. The
size is not optimised for an extreme of the declustered mean; it is a parameter.

**Output range.** Every property is kept within an output range `[min, max]`, set
by `outputRange` or by default as follows, and always within the input truncation:

* table-based targets (`blocked`, `declustered`, `logs`): the range of the target
  data (the table cannot reach beyond it; the clip only stops a trend from doing so);
* parametric laws (`normal`, `lognormal`): the **physical range of the curve
  family** - porosity, water saturation, shale volume and N/G in [0, 1] (when the
  data are fractions), permeability above 0 with no upper bound - and the data
  range for other curves. The law is **truncated** to that range, not clipped: in a
  cell with trend `m` the back-transform is the quantile of `N(shift, scale)`
  truncated to `[min - m, max - m]` (working units),
  `r = shift + scale · G⁻¹( G(a) + G(y) (G(b) - G(a)) )`, and the blocked data are
  scored with the same truncated law, so wells stay exact and no spike forms at a
  bound. The moments the truncated law actually gives are reported
  (`distribution.expected`); they differ from the entered `mean` / `std` by the
  truncation (Drogon Valysar PHIT, `normal` 0.18 / 0.09 truncated at 0: 0.185 /
  0.085). Before this rule the range was widened to ±4 standard deviations and
  that law wrote negative porosity into 2.9 % of the cells.

**What kriging returns.** The kriging algorithm estimates in normal-score space
and back-transforms the estimate. Under the multi-Gaussian model that is the
conditional **median**, not the mean; for a skewed variable (permeability) the
mean is higher. The conditional mean is the `mean` of a realisation set.

## 6. The variogram model

One model per interval (or facies) in normal-score space:

```
γ(h) = c0 · 1{h≠0} + Σ_s c_s · g_s( |R_s h| ),        c0 + Σ c_s = 1
```

with `g` spherical, exponential or gaussian in practical-range form and `R_s` the
reduction to the structure's axes: along the azimuth (and dip) divided by
`majorRange`, across it divided by `minorRange`, across the layers divided by
`verticalRange`. Nested structures have their own type, ranges, azimuth and sill
fraction. The nugget is treated as real short-scale variability (a discontinuity
of the covariance at the origin), so data are honoured exactly with a nugget too.

**Experimental variograms of the data** are computed where the model lives: on
the blocked normal scores in the simbox.

* vertical: pairs in the same well and the same or an adjacent column, lag =
  layers x `dz`;
* lateral: pairs in the same layer from **different wells**, by simbox map
  distance. Same-well pairs are excluded (and counted), so the cells of one
  horizontal well cannot define the lateral variogram from a single line.

**Defaults** (`modeling_defaults`) fit a spherical model to these with the app's
weighted least squares. The vertical range and nugget are taken when the fit is
stable. A lateral range is taken only with five or more wells *and* when it
exceeds 1.5 times the shortest separation the wells actually sample; otherwise
it is a rule of thumb (a quarter of the interval's lateral extent) and labelled
`default`, with a note saying the data cannot resolve it. With nine wells
(Drogon) the lateral range is a geological decision, and the tool says so.

## 7. Algorithms

### 7.1 The multi-Gaussian model

All continuous algorithms target the same model: the normal scores are a
stationary Gaussian random function `Y(x)` with mean 0, variance 1 and
correlogram `ρ(h) = 1 - γ(h)`, known at the well cells. Simulation draws from the
conditional law of `Y` given the data; kriging returns its mean.

### 7.2 Gaussian random function simulation (`grfs`, the default)

**Unconditional field - FFT moving average** (Oliver 1995; Le Ravalec, Noetinger
& Hu 2000). On a periodic lattice with covariance `C` and spectrum `S = FFT(C)`:

```
z_u = IFFT( sqrt(S) · FFT(w) ),       w ~ white noise N(0, 1) on the lattice
```

i.e. `z_u = g * w` with `g * g = C`. The covariance of `z_u` is exactly `C`, for
any model type, with no search neighbourhood, in O(N log N). The lattice is the
simbox plus padding (circulant embedding, Dietrich & Newsam 1993; Wood & Chan
1994). With `reach` the half-width of the correlation ellipsoid's bounding box
along an axis (ρ = 0 for the spherical model, ρ < 10⁻³ for the others), the
period along that axis is at least `n + reach`, so that periodic images of a box
cell are uncorrelated with every box cell, **and** at least `2 · reach`, so that
the covariance has died out at half a period. The second condition makes the
periodic covariance a sum of non-overlapping images of a valid covariance,
hence valid itself; it is what keeps ranges longer than the box - a thin zone,
a long lateral range - exact. (Without it, a single-layer interval or a dipping
model lost 3 - 8 % of its variance to clipped negative spectrum values during
development.) If the lattice would exceed 24 million cells the padding is
reduced and the result flags `paddingLimited`; negative spectrum values are then
clipped and their relative variance reported (`spectrumClipped`). With full
padding it is 0 for the spherical model and a few 10⁻⁵ for the exponential and
gaussian ones (measured 2.9·10⁻⁵ and 5.8·10⁻⁵: the 10⁻³ cut of their tails);
with limited padding it grows, e.g. 6 % for a 60 km exponential range on the
7 x 11 km Drogon grid. The covariance used downstream is always that of the clipped
spectrum, so simulation and conditioning stay consistent with each other.

The white noise is defined per lattice cell by position relative to the box: a
cell's deviate is a hash (splitmix64) of the seed and its signed coordinates,
mapped through the inverse normal CDF. It therefore does not depend on the
padding, and changing a variogram range filters *the same noise* differently:
the picture deforms continuously while a slider is dragged (correlation 0.994
between fields whose ranges differ by 5 %, 0.984 for 10 %) - the property the
FFT-MA generator was designed for.

**Conditioning by kriging** (Journel & Huijbregts 1978; Chilès & Delfiner 2012):

```
z_c(x) = z_u(x) + Σ_j λ_j C(x - x_j),         λ = C_dd⁻¹ ( y_d - z_u(x_d) )
```

This is simple kriging of the mismatch at the data in dual form with **all** data
of the interval (a unique neighbourhood: no screening approximation, no search
artefacts). Because blocked data sit on lattice nodes, the sum is a convolution
of a sparse lattice of the `λ_j` with `C`, evaluated with two more FFTs however
many data there are. Only the n x n matrix `C_dd` is factorised (Cholesky,
cached per data set and variogram); n is limited to 8 000 cells per interval.
A diagonal term of 10⁻⁸ guards round-off; for a gaussian model with nugget below
10⁻⁴ it is 10⁻⁴, because that matrix is otherwise numerically singular - the
reason GSLIB asks for a small nugget with the gaussian model.

`z_c` has the conditional mean (the simple-kriging estimate) and conditional
covariance of the multi-Gaussian model exactly. Measured: mismatch at well cells
before they are overwritten 10⁻⁷ to 10⁻⁸ in property units; over 500
realisations the mean differs from the kriging estimate by an RMS of 0.044
(the sampling error 1/√500 is 0.045) and the variance from the kriging variance
by 0.058 RMS. After the back-transform the well cells are set to the blocked
values, so the stored match is exact.

This decomposition - unconditional simulation by FFT plus kriging - is what
Petrel's "Gaussian random function simulation" is publicly described as (Daly,
Quental & Novak 2010). LogAtlas shares the principle; it does not claim to
reproduce that implementation (which, for instance, krigs in parallel local
neighbourhoods).

### 7.3 Sequential Gaussian simulation (`sgs`) and why it is the same target

SGS factorises the same conditional law node by node along a random path: at
each node, simple kriging from the data and the previously simulated nodes gives
a normal distribution to draw from (Deutsch & Journel 1998). With an unlimited
neighbourhood this is exact and equivalent to 7.2. In practice the neighbourhood
is limited (here: the 24 most correlated informed cells) and a multiple-grid
path is used so that long ranges survive; those approximations are the source of
SGS's known artefacts - variogram reproduction that degrades with range and
neighbourhood, path effects (Emery & Peláez 2011).

LogAtlas includes SGS as a **reference implementation**: a per-cell Python loop
at 10 000 - 25 000 cells per second, refused above 150 000 cells. The tests show the
two methods agree in data match and mean field within sampling error; SGS's
variogram runs 5 - 11 % low at **intermediate** lags (a 40 x 40 x 10 box, 30 data,
20 realisations: lag 6 east 0.81 against a model of 0.91 and FFT 0.92; lag 3
vertical 0.70 against 0.79 and 0.82) - the known effect of its limited
neighbourhood (Emery & Peláez 2011). It is for small
models and for comparison, not for production.

### 7.4 Kriging (`kriging`)

Simple kriging (mean 0 in normal-score space) or ordinary kriging in a unique
neighbourhood, computed as in 7.2 without the random field. Ordinary kriging
with all data estimates one global mean (the generalised-least-squares mean of
the scores) and krigs the departures. The FFT evaluation was checked against the
dense textbook solution with the true, non-periodic covariance: maximum
difference 5·10⁻⁸ (spherical), 1·10⁻⁵ (gaussian), up to 9·10⁻⁴ (exponential, the
10⁻³ tail tolerance of the padding; 4·10⁻⁴ and 8.5·10⁻⁴ on two configurations).

Kriging also writes `<name>_kstd`, the kriging standard deviation **in
normal-score units** (0 at well cells, 1 beyond the range of every well). It is
exact, `σ² = 1 - c0ᵀ C_dd⁻¹ c0` (plus the Lagrange term for ordinary kriging),
when n² x (cells of the zone) is affordable (up to 1.5·10¹¹; about 750 data cells
on a Drogon-sized zone of 270 000 cells), otherwise it is a Monte-Carlo **estimate** from 200
simulated kriging errors `z_u - K(z_u at the data)` (simple or ordinary kriging, as
chosen): relative standard error √(1/400) = **±5 % on the standard deviation per
cell** (one standard error); about 10 s on Drogon Valysar, cached per data set
and variogram. The choice depends on the zone and its data only, never on the
region requested, so a preview slice of the standard deviation is exactly the slice
of the run (before this rule a one-layer preview could be exact while the run of
the zone fell back to Monte Carlo, and the two differed by up to 0.6). The method
and its precision are reported (`variance.label`) and stored with the property.

### 7.5 Moving average (`movingAverage`)

Inverse-distance weighting of the normal scores, `w = r⁻ᵖ`, with `r` measured in
units of the variogram ranges (so it shares the model's anisotropy), data beyond
`radius` ranges ignored, exact at well cells, the median elsewhere when no datum
is in reach. A deterministic comparison interpolator; it has no variance model.

### 7.6 Collocated co-simulation with a secondary property

For permeability given porosity (or any property given an exhaustive secondary
`Z₂`), the secondary is rank-transformed to normal scores `Y₂` over the cells of
the interval (or facies) and the primary is built as

```
Y₁(x) = ρ · Y₂(x) + sqrt(1 - ρ²) · R(x)
```

with `R` a standard Gaussian field, independent of `Y₂`, conditioned (as in 7.2)
to the residual data `r_d = (y₁_d - ρ y₂_d) / sqrt(1 - ρ²)` at the well cells.
The covariance of the result is

```
C₁(h) = ρ² C₂(h) + (1 - ρ²) C_R(h),        cross-covariance C₁₂(h) = ρ C₂(h)
```

**What the entered variogram means** (`secondary.variogramOf`):

* `property` (default) - the variogram **of the property being modelled**, as a
  Petrel or RMS user enters it. The residual is given the covariance that makes
  the result reproduce it,

  ```
  C_R(h) = ( C₁(h) - ρ² C₂(h) ) / (1 - ρ²)
  ```

  evaluated on the simbox lattice: `C₁` is the entered model, `C₂` the experimental
  covariance of the secondary's normal scores over the interval's cells at every
  lattice lag (all cell pairs, two FFTs), used where at least half of the cells
  have a partner at that lag and faded linearly to 0 where fewer than a fifth do.
  The FFT simulation takes `C_R` directly through its spectrum; the lattice is at
  least twice the box per axis so that every in-box lag of `C₂` is represented.
  SGS and kriging use the same lattice covariance.
  **Admissibility.** `C_R` is a covariance only if the entered variogram is
  compatible with the secondary: `γ₁ >= ρ² γ₂` at every lag and
  `(γ₁ - ρ² γ₂) / (1 - ρ²)` a valid variogram. A short range entered against a
  smooth, long-range secondary at a high ρ, or a smooth entered model against a
  rough secondary, is not. The negative part of the spectrum is then set to 0 -
  the closest admissible covariance in the least-squares sense. When that adds
  more than half of the variance, the projection no longer resembles the request
  and can be so smooth that conditioning becomes unstable (Drogon, permeability
  per facies on a porosity that is 0 throughout the coal: the secondary is white
  noise there, and the projected residual blew the coal scores up to a standard
  deviation of 4); the entered variogram is then used for the residual instead
  (`residualCovariance: enteredForResidual`, a note says so). Either way the
  variogram actually obtained, `ρ² γ̂₂ + (1 - ρ²) γ_R`, is reported along the box
  axes (`secondary.variogram.axes[*].expected`) next to the entered one; when the
  two differ by more than 0.1 the result says `admissible: false` and a note asks
  for a longer range or a lower ρ. The sampling noise of `C₂` from one finite
  field always leaves a few per cent of negative spectrum, even when the entered
  model equals the secondary's; that is why admissibility is judged on the
  variogram obtained.
* `residual` - the entered variogram is that of `R`. The result then follows
  `ρ² γ₂ + (1 - ρ²) γ_entered`: a 400 m range entered for permeability against a
  4 000 m porosity at ρ = 0.8 gives permeability an effective range of about
  3 000 m (Drogon Valysar). Offered for users who want to specify the residual.

Either way the QC shows the curve the result is expected to follow
(`variograms.result.*.model`, with `entered` beside it), and the experimental
variogram of the result follows it (Drogon Valysar, the 4 000 m / 400 m case:
within 0.015 at lags 1 - 8 cells, averaged over four seeds).

Consequences:

* `Var(Y₁) = 1` and `corr(Y₁, Y₂) = ρ` by construction: there is **no variance
  inflation** and no correction factor to tune. Measured on Drogon: standard
  deviation of the simulated scores 1.00, correlation 0.80 for ρ = 0.8.
* Well cells are honoured exactly.
* In normal-score space this *is* a linear poro-perm transform plus a spatially
  correlated residual.

**How this differs from collocated cokriging in the commercial packages.**
Collocated cokriging (Xu et al. 1992) as implemented in Petrel's and RMS's
kriging / SGS co-kriging options is, as publicly described, a kriging system in
a local search neighbourhood that uses the primary data and only the secondary
value at the cell being estimated, with the cross-covariance of the first Markov
model (MM1, Almeida & Journel 1994): `C₁₂ = ρ C₁`, i.e. the secondary is assumed
to have the primary's variogram. The user enters the primary's variogram and ρ.
In a sequential simulation, retaining only the collocated secondary inflates the
variance (Babak & Deutsch 2009), which packages counter with a variance reduction
factor. LogAtlas differs in three ways: (1) the cross-covariance is that of the
second Markov model (MM2, `C₁₂ = ρ C₂`; Journel 1999; Shmaryan & Journel 1999) -
the secondary's own covariance, measured from the property, not assumed equal to
the primary's; (2) with the default `property` meaning the primary's entered
variogram is honoured as in the packages, when the combination allows it;
(3) nothing is approximated - the decomposition is the exact conditional
simulation of this model with an exhaustive secondary, so there is no variance
inflation and no neighbourhood. MM1 and MM2 describe the same law only in the
intrinsic case `C₁ = C₂ = C_R`; otherwise the two give different results, also far
from wells (in a sequential collocated cosimulation previously simulated primary
nodes are always in the neighbourhood, so the estimate is never just `ρ Y₂`).
The fast collocated co-simulation of Petrel's GRFS is described as exact and
free of the reduction factor (Daly et al. 2010); LogAtlas does not claim to be
that algorithm.

**Consistency with the wells.** If ρ differs from the correlation the wells show,
the residual data do not have unit variance and the wells pull the result
towards their own correlation near them. Both numbers are reported
(`dataCorrelation`, `residualStd`); `modeling_defaults` lists candidate
secondaries with their well correlation. Synthetic case with a well correlation
of 0.93 in a densely drilled box: ρ = 0.93 gives 0.933; ρ = 0.7 gives 0.77 and
ρ = 0.3 gives 0.50, with residual standard deviations of 0.56 and 0.73 flagging
the mismatch. The standard deviation of the result stays 1.00 in all three.

**Seeds.** The random stream of a field includes the name of the variable being
modelled. Otherwise permeability's residual, simulated with the same seed and
variogram as porosity, would be the very same field as porosity's and the two
properties would come out almost perfectly correlated (this happened during
development: 0.95 instead of 0.80).

### 7.7 Modelling per facies

With `perFacies.property` (an existing discrete property, or a facies model made
here) each facies is a separate population: its blocked cells are those whose
*cell* carries that facies, with their own fitted transform (trends, target
distribution, normal-score table) and conditioning data; each is simulated over
the whole simbox and the results are merged by the facies of each cell.

By default every facies uses the job's `transform` settings, `variogram` and
`secondary`. `perFacies.overrides` sets them per facies code:

```
perFacies: { property: "FACIES_model",
             overrides: { "1": { variogram: {...}, transform: {...}, secondary: {property, correlation, variogramOf} },
                          "0": { secondary: { property: "PHIT_model", correlation: 0.3 } } } }
```

Each key given **replaces** the job's object of that name for that facies (it is not
merged field by field: an override `transform` must be complete); keys left out
fall back to the job's. Codes without an entry use the job's settings. The QC
reports each group's transform, variogram in effect and secondary
(`modeling_data` `groups[]`), and the run's `variograms.groups` compares each
facies' own field with its own expected variogram.

* A facies with fewer than three blocked cells is simulated unconditionally from
  the distribution of all blocked cells (noted in the result).
* With `scaleUp.biasCurve` set to the facies log, a well cell whose blocked
  facies differs from the facies property holds rock of another population. It
  is left out (Drogon Valysar: 6 of 193) rather than allowed to distort the
  facies' distribution; the note reports the count.

Check against Drogon's own geogrid (Valysar, PHIT per facies of the delivered
FACIES property, from the 9 wells alone): mean 0.1542 against 0.1548, standard
deviation 0.1009 against 0.1009; by facies 0.102 / 0.103 (floodplain), 0.273 /
0.274 (channel), 0.210 / 0.212 (crevasse), 0 / 0 (coal).

### 7.8 Facies: truncated Gaussian simulation with vertical proportion curves

A facies model is one or more standard Gaussian fields cut at thresholds that
vary by layer so that the expected proportion of each facies follows its
**vertical proportion curve** (Matheron et al. 1987; Galli et al. 1994; Armstrong
et al. 2011).

*Proportion curves.* From the blocked facies (most-of upscaling): declustered
counts per layer, smoothed across layers (triangular window), then shrunk
towards the global proportions with `prior` pseudo-cells so that a layer seen by
one well does not become 100 % of whatever that well found. Alternatives: the
global proportions in every layer (`constant`), a user table, and `target`
global fractions to which the curves are rescaled by iterative proportional
fitting.

*Truncation rules.*

* `ordered`: one field; facies occupy consecutive bands of it,
  `t_c(k) = G⁻¹(Σ_{c'<=c} p_c'(k))`. Only neighbours in the order share a boundary
  (A and C meet only where the field crosses all of B between adjacent cells: a
  few per cent of contacts for a smooth field). For depositional successions.
* `hierarchical` (default): one independent field per facies but the last.
  Facies 1 is where field 1 is below `G⁻¹(p_1)`; facies 2 is where field 2 is
  below `G⁻¹(p_2 / (1 - p_1))` in what remains; and so on, the last facies
  being the background. Any facies may touch any other and each may have its own
  variogram. This is a pluri-Gaussian model with a nested binary rule.
  **Background facies** (the last one): `truncation.background` when set (or the
  last code of `truncation.order`); otherwise the facies whose **name denotes the
  non-reservoir matrix** (floodplain, offshore, shale, mudstone, claystone,
  overbank, prodelta, background, non-net ...; the most abundant of them if
  several); otherwise the most abundant facies (declustered). The other facies are
  cut rarest first. The choice and the rule that made it are reported
  (`facies.background`; an order that ends with the facies the rule would pick is
  reported with that rule). Abundance alone is not used first because
  wells over-sample the reservoir: on Drogon Valysar they see 42 % channel
  (declustered), and "most abundant = background" made channel sand the matrix of
  floodplain, crevasse and coal bodies; the name rule picks Floodplain there (and
  Offshore in Therys).

*Conditioning* is exact, in two steps. At well cells the Gaussian values are only
known to lie in the interval of their facies. They are drawn from the
multivariate normal truncated to those intervals by Gibbs sampling (Geweke 1991;
Freulon & de Fouquet 1993), run on the whitened variables `w` of `y = L w` (`L`
the Cholesky factor of the data covariance) because updating `y` one value at a
time barely moves when cells along a well are strongly correlated (see Emery et
al. 2014), and started from a sequential draw that already satisfies every
constraint. The field is then simulated conditionally on those values as in
7.2.

The sampler cannot be run in a state that gives wrong values:

* **At least 10 sweeps** (`truncation.sweeps`, default 20, 10 - 500). The
  sequential start alone is biased by up to 0.5 in the scores (the old
  `sweeps = 0`).
* **Convergence diagnostic.** Two chains are run from different sequential
  starts; the Gelman-Rubin `R̂` of every well-cell value is computed from their
  second halves, and while its maximum exceeds 3 the number of sweeps is doubled
  (up to 500). The first chain's state is used. Each field reports `gibbs:
  {sweeps, sweepsRun, rhatMax, rhatMedian, converged}`, and a note says when the
  sampler did not converge (the facies at the wells are honoured all the same;
  the Gaussian values behind them, and so the shape of the bodies near the wells,
  are then not trustworthy).
* **Gaussian variogram.** A gaussian facies variogram needs a nugget of at least
  0.05; otherwise the request is refused with that explanation. The correlation
  of neighbouring well cells is then so close to 1 that the sampler sticks: on
  eight cells 0.5 m apart with a 6 m vertical range it was off by more than 1
  standard deviation after 500 sweeps without a nugget (and `R̂` in the
  hundreds), 0.3 - 0.5 off with a nugget of 0.01, within 0.06 with 0.05.

Checked against exact rejection sampling (1 000 - 3 000 accepted draws, 1 500
Gibbs draws, default settings): spherical and exponential vertical ranges of 6 -
17 m on 8 - 16 consecutive well cells, with and without nugget, means within
0.015 - 0.067 and standard deviations within 0.015 - 0.038; the diagnostic
declared every one of these converged (most after 20 sweeps, at most 160).
Cost: two chains x sweeps x n² for n well cells (about 1 s for 1 200 cells and
20 sweeps, per field; Drogon's 193 cells take a few hundredths of a second).

*Why not sequential indicator simulation.* SIS visits cells one at a time, which
pure numpy cannot do interactively on 10⁵-10⁶ cells, and it has its own defects
(noisy bodies, order-relation corrections, proportions that drift from the
target). Truncated Gaussian fields come straight from the FFT engine (0.05 s for
Drogon Valysar with four facies) and honour proportion curves by construction.

*What the variogram means.* It belongs to the Gaussian field. The indicator
variogram of a facies cut from it is rougher at the origin and somewhat shorter
(for a threshold at 0, `C_I(h) = arcsin ρ(h) / 2π`). Default facies ranges are
rules of thumb, labelled as such: the field behind the codes cannot be fitted
from blocked codes directly.

*Limits.* Proportions vary vertically only (no lateral probability maps or
seismic conditioning). The ordered rule imposes its order. Realisation fractions
fluctuate around the target (Drogon Valysar, one realisation: within 0.06).

### 7.9 Net-to-gross

Three routes, all giving a property between 0 and 1:

* from a facies property: 1 in cells of the net facies codes, else 0
  (`modeling_net_to_gross`). Its result carries QC (`qc`): per grid zone the net
  fraction of the model, of the facies log of the wells (length-weighted samples
  in the zone) and of the model at the cells those samples sit in, and the same
  per well - a gap between log and model at the wells means the facies property
  does not honour the log or the net codes are wrong;
* from a net flag log: the 0/1 curve is upscaled arithmetically - the blocked
  value is the net fraction of the cell - and modelled as a continuous property;
* from cutoffs (`netCutoffs`): the indicator "all cutoffs met" is formed on the
  log samples first, then treated the same way.

For the continuous routes the blocked data are mostly exact 0s and 1s; the
normal-score transform keeps those spikes (random despiking), so the model has
the same share of all-net and all-non-net cells as the target distribution, short
by half a sample at each end of the table (30 % zeros and 30 % ones in the table
gave 29.5 % and 29.6 % in the field: the back-transform interpolates between the
last table points).

### 7.10 Realisations and their summaries

Realisation `r` of a job is the run with realisation index `r` (0-based) and the
same seed. A set of `n` is summarised cell by cell: mean, standard deviation
(the population standard deviation over the `n` realisations, `ddof = 0`), P10,
P50, P90 (continuous; numpy's linear-interpolation percentiles; P10 = 10 % of the
realisations lower in that cell, the low case), or the probability of each
facies and the most probable facies. At well cells the standard deviation is 0.
The first `keep` members can be stored.

**The summaries are not realisations.** A cell-wise P10 map takes the low value
of every cell independently; no realisation is low everywhere at once, so the map
is smoother than any realisation, its spatial continuity is wrong, and its zone
average is far lower than the low case of the zone average. It must not be used as
a low / base / high model for volumes or flow: rank the realisations themselves
(by volume, say) and keep members instead. Every summary property carries
`meta.label` (e.g. "P10 (low: 10 % of realisations lower) - cell-wise summary of
the realisations, not a realisation ...") and `meta.summary = true`; the result
repeats the labels (`labels`) and the warning (`notes`). The spread of
the realisation means (`stdOfMeans`) is reported: it is the ergodic fluctuation -
how much the zone average moves between equally valid realisations - and it
grows with the ratio of range to zone size.

Every member carries `meta.set`, so a set's properties can be listed without
knowing names. Naming a stored set as `perFacies.property` or
`secondary.property` couples chains: realisation `r` of porosity is then
simulated in facies realisation `r`, and permeability `r` on porosity `r`.

## 8. Random numbers and reproducibility

A Gaussian field is fully determined by: the user seed; the realisation index;
the kind and name of the variable; the first layer of the interval; the facies
code or field number; and the cell's position relative to the simbox. Same
parameters, same result, on any machine. Different zones, variables and facies
never share noise even with one seed (two zones with boxes of equal shape would
otherwise receive identical fields).

## 9. What protects a model from horizontal wells

| Risk | Protection | Where it shows |
|---|---|---|
| Unreliable logs in high-angle sections | the app's filter: `INCL` and `TVDUNC` cutoffs, exclude-intervals, per-curve exclusions - all applied before scale-up | blocked-cell counts change with the filter |
| Wrong layer / zone from position uncertainty | `zoneMatch`; `TVDUNC` cutoff | `counts.nZoneMismatch` |
| Clustered, preferentially placed cells | declustering weights in the target distribution (with `logs`, the samples of a cell share its weight, so a lateral cell counts once), the trends and the facies proportions; the lateral is detected and the declustered distribution proposed | `wells[].cellsPerLayer`, `blockedShare` / `declusteredShare` / `rawSampleShare`, `distribution.wellShares`, naive vs declustered mean |
| One lateral defining the lateral variogram | same-well pairs excluded from the lateral data variogram; lateral range accepted from data only above the separation the wells resolve | `nSameWellPairs`, `sources`, notes |
| Cells clipped at a corner | `minSamples`, `minCoverage` | `counts.nCellsDropped` |
| Honouring versus trusting | the blocked values of a lateral that passes the filter are honoured exactly, like any well. The filter is where trust is expressed | - |

Position uncertainty is used to *select* data. It is not propagated (no
simulation of alternative well positions).

## 10. Quality control returned with every run

* conditioning: mismatch at well cells before they are set (should be ~10⁻⁷);
* histogram and CDF on shared bins, and n / mean / std / P10 / P50 / P90, of raw
  logs (filter weights), blocked cells and the modelled cells;
* the simulated normal scores: mean and standard deviation over the interval
  (0 and 1 up to ergodic fluctuation and the pull of the wells);
* experimental variograms of the simulated normal-score field along the simbox
  I, J and K axes with the model the field is expected to follow evaluated along
  the same axes (with a secondary: the variogram the co-simulation gives, next to
  the entered one; per facies: each facies' own field against its own model), and
  the model along its principal directions. These are computed on the conditional
  realisation, so at long lags they include ergodic fluctuation and the
  influence of the data;
* co-simulation: whether the entered variogram is reached (`admissible`), the
  secondary's experimental variogram and the expected one (section 7.6);
* kriging: the method and precision of the kriging standard deviation
  (`variance`);
* facies: the Gibbs sampler's convergence per field (`gibbs`) and the background
  facies of the hierarchical rule;
* the data variograms of section 6;
* per-layer mean of the result against the declustered blocked mean;
* the fitted transforms: trends, normal-score table, moments;
* facies: global and per-layer fractions, simulated against target and blocked;
* FFT lattice size, whether padding was limited, clipped spectrum, numerical
  nugget, timing.

## 11. Performance

Measured on a 4-core machine through the API, warm caches (first call of a
session adds about 0.4 s to locate all samples in the grid):

| | Drogon Valysar 92x146x20 = 268 640 cells, 193 well cells | Volve Hugin 88x58x63 box, 215 114 active, 381 well cells |
|---|---|---|
| preview after a variogram change | 0.05 - 0.09 s | 0.06 - 0.09 s |
| preview of another slice, nothing changed | 0.02 s | 0.02 s |
| full zone with QC | 0.14 - 0.16 s | 0.09 - 0.11 s |
| facies, four codes | 0.05 s | - |
| per-facies porosity, four facies | 0.23 - 0.29 s | - |
| 50 realisations with summaries | 3.9 - 4.2 s | 3.2 - 4.2 s |
| kriging with exact variance | 2.0 - 2.3 s | 3.6 - 4.8 s |

Caches: sample location (grid and well paths only), blocked cells (filter and
scale-up), fitted transforms, covariance spectrum (per variogram), Cholesky
factor (per data set and variogram), white-noise spectrum (per seed).

Dense factorisations are capped at two BLAS threads when `threadpoolctl` is
installed. On a busy machine OpenBLAS with all cores was measured 100 times
slower than with one (spinning worker threads); without the package the engine
works but can stall under load.

## 12. What the tests demonstrate

| Claim | Test | Measured |
|---|---|---|
| Range, azimuth, dip, nested-sill conventions | `test_range_convention...`, `test_azimuth...`, `test_nested...` | exact |
| Unconditional fields reproduce the variogram in I, J, K and the N(0,1) histogram, three model types | `test_unconditional_simulation_reproduces...` | max \|γ_exp - γ_model\| 0.007 - 0.036 over 8 seeds; variance 0.99 - 1.00; quantile error <= 0.06 |
| Azimuth is geographic on a rotated, left-handed grid | `test_anisotropy_azimuth_on_a_rotated_left_handed_grid`, `test_rotated_grid_keeps_geographic_azimuth` | within 0.06 |
| FFT dual kriging = dense simple and ordinary kriging, estimate and variance | `test_dual_kriging_by_fft_equals_the_direct_solution` | 5·10⁻⁸ |
| Exact conditioning; unit variance far from data; kriging variance near data | `test_conditional_simulation_is_exact...` | 10⁻⁷; 1.00 ± 0.05 |
| Mean of realisations -> kriging; variance -> kriging variance; Monte-Carlo variance | `test_mean_and_variance_of_realisations_approach_kriging` | RMS 0.044 and 0.058 (n = 500) |
| SGS and FFT sample the same law | `test_sequential_gaussian_simulation_samples_the_same_law` | variograms within 0.08 |
| Same seed, changed range: same noise; noise is white N(0,1) | `test_same_seed_same_noise...`, `test_lattice_noise...`, `test_seed_reproducibility...` | r > 0.97 for +10 % |
| Ranges longer than the box stay exact (valid periodic covariance) | `test_ranges_longer_than_the_box...` | clipped spectrum < 10⁻⁶ |
| Normal-score round trip, weights, tails, ties | `test_normal_score_table...`, `test_tied_values...` | exact at data |
| Trends removed and restored | `test_trends_are_removed_and_restored`, `test_vertical_trend_modes...` | residual-layer correlation < 0.05 |
| Target distributions: declustered, raw logs, normal, lognormal | `test_declustered_target...`, `test_raw_log_target...`, `test_parametric_distributions` | moments within 2 - 6 % |
| Scale-up methods, bias, zone match, coverage | `test_scale_up_methods...` | exact |
| Declustering down-weights a lateral | `test_declustering_weights...`, `test_horizontal_well_declustering...` | lateral share cut by more than half |
| Filters, exclusions, zone match reach the blocked data | `test_filters_change...`, `test_manual_exclusion...`, `test_zone_match...` | exact counts |
| Preview = slice of the full run | `test_preview_is_exactly_a_slice_of_the_full_run` | bit-identical, K / I / J slices |
| Co-simulation: correlation, no variance inflation, independent streams | `test_collocated_cosimulation...` | std 1.00 ± 0.04 |
| Co-simulation reproduces the ENTERED variogram (`variogramOf: property`); inadmissible combinations projected and the obtained curve reported | `test_cosimulation_residual_makes_the_property...`, `test_cosimulation_with_an_inadmissible...` | within 0.06 of the entered model (the old meaning was off by > 0.08); result within 0.05 of the reported curve; Volve PERM on PHIE at ρ = 0.7 with one variogram: within 0.06 of the entered model |
| Per-facies, facies rules, proportion curves, truncated-normal sampler | `test_modeling_facies.py` | fractions within 0.06 of the curves |
| Gibbs sampler = exact rejection sampling; minimum sweeps; R-hat diagnostic flags a stuck chain; gaussian facies variogram without nugget refused | `test_gibbs_sampler_against_exact_rejection_sampling...` | means within 0.06, std within 0.05; sequential start alone off by > 0.3 |
| Coupled facies -> porosity -> permeability -> N/G realisations | `test_facies_porosity_permeability_ntg_chain...` | - |
| Realisation summaries, sets, zone-by-zone properties, export round trip | `test_realisations...`, `test_zone_by_zone...`, `test_export_round_trip` | - |
| Interactive timing on a Drogon-sized zone | `test_interactive_timing...`, `test_drogon_timings...` | preview < 1 s, run < 3 s asserted (measured 0.05 / 0.15 s) |

## 13. Results on the sample projects

**Drogon** (synthetic; 9 wells, one horizontal). PHIT from wells against the
delivered geogrid PHIT:

| Valysar | mean | std | note |
|---|---|---|---|
| raw logs, length-weighted | 0.243 | 0.050 | dominated by the horizontal well A-4 |
| blocked cells (193) | 0.194 | 0.090 | |
| geogrid PHIT | 0.155 | 0.101 | modelled by facies; coal = 0 |
| LogAtlas, one population, declustered, vertical trend | 0.167 | 0.093 | cannot know the facies proportions |
| LogAtlas, per facies of the geogrid FACIES | 0.154 | 0.101 | by facies within 0.002 |

A facies model from the wells alone (hierarchical rule, Floodplain the
background) targets 42 % channel in Valysar - one realisation gave 40 % - against
31 % in the delivered model: the wells over-represent channel even after
declustering, and the delivered model used information the wells do not hold.
That is the honest limit of well-only modelling and the reason proportions can
be set by hand (`proportions.target`).

**Volve** (Hugin Fm.; 5 wells with porosity logs inside the grid). PHIE from the
LogAtlas quick-look logs: model mean 0.177, std 0.085 against blocked 0.172,
0.086. The simulation model's PHIF has mean 0.200, std 0.069: a different
interpretation on a different support (correlation with the blocked logs at the
well cells is only 0.26), so only the order of magnitude is comparable.
Permeability co-simulated with the modelled porosity at ρ = 0.7 (the porosity's
variogram entered for permeability, `variogramOf: property`) has simulated score
correlation 0.70 and standard deviation 1.00; the variogram obtained is within
0.06 of the entered one along the box axes.

## 14. Mapping to Petrel- and RMS-style workflows

Names are those commonly seen in those packages; they vary by version. Vendor
help files are not public and were not consulted - this table rests on public
product descriptions, the cited conference abstract and standard practice.
"No direct equivalent" means none is known to the author; an entry in brackets
is a description, not a menu name.

| LogAtlas | Petrel-style | RMS-style |
|---|---|---|
| `modeling_data`, `scaleUp` | Scale up well logs | Blocked wells |
| `scaleUp.method` | Average method (arithmetic, harmonic, geometric, median, RMS, min, max, most of) | same choices |
| `scaleUp.weighting` length / equal | Treat log as lines / as points | - |
| `scaleUp.minSamples`, `minCoverage` | no direct equivalent (Petrel's cell-assignment methods - simple / through cell / neighbour cell - choose which cells a well blocks, not a minimum) | no direct equivalent |
| `scaleUp.biasCurve` | facies bias / "use bias" | bias log |
| `scaleUp.zoneMatch` | no direct equivalent (filter the upscaled cells by zone) | no direct equivalent |
| `filter` (INCL, TVDUNC, exclusions) | well filters, log editing before upscaling | same |
| simbox (`modeling_describe`) | simbox | simulation box |
| `transform` | Data analysis: transformations | transformation sequence |
| `transform.truncate` | input truncation | truncate |
| `transform.log` | logarithmic | logarithmic |
| `transform.verticalTrend` | 1D trend | 1D (vertical) trend |
| `transform.lateralTrend` | 2D trend (here: polynomial only) | 2D trend |
| `transform.distribution.source` | normal score from upscaled logs / from raw logs; Distribution tab (standard, normal, lognormal) | normal score; distribution options |
| `transform.distribution.declusterCell` | no direct equivalent (weights prepared outside) | no direct equivalent |
| `transform.outputRange` | output truncation; min / max | truncate (output) |
| `variogram.type / nugget` | Type, Nugget (sill 1 for normal scores) | variogram type; standard deviation |
| `variogram.majorRange / minorRange / verticalRange` | Major, Minor, Vertical range | range parallel / normal to azimuth, vertical range |
| `variogram.azimuth`, `dip` | Azimuth (major direction), Dip | azimuth, dip |
| `variogram.nested` | nested structures | - |
| data variograms in `modeling_data` | Data analysis: variograms (major, minor, vertical) | variogram analysis |
| `algorithm: grfs` | Petrophysical modeling: Gaussian random function simulation | petrophysical modelling, simulation (FFT-based Gaussian fields) |
| `algorithm: sgs` | Sequential Gaussian simulation | - |
| `algorithm: kriging` | Kriging | prediction |
| `algorithm: movingAverage` | Moving average | - |
| `secondary.property`, `correlation`, `variogramOf: property` | Co-kriging tab, collocated co-kriging with a secondary 3D property and a coefficient: same inputs and same meaning of the variogram (the property's), but MM2 instead of MM1 cross-covariance, exact, no neighbourhood (section 7.6) | (co-simulation with a correlated secondary parameter; same remark) |
| `secondary.variogramOf: residual` | no direct equivalent | no direct equivalent |
| `perFacies` | conditioning to a facies property ("Facies" selection per zone) | per-facies jobs |
| `kind: facies`, `truncation.rule: ordered` | Facies modeling: truncated Gaussian simulation (one field, ordered facies) | (truncated Gaussian simulation of ordered facies) |
| `truncation.rule: hierarchical` (nested-binary pluri-Gaussian) | no direct equivalent | no direct equivalent confirmed (pluri-Gaussian options were not checked) |
| `truncation.background` | no direct equivalent | no direct equivalent |
| `proportions` | vertical proportion curves (Data analysis: proportion) | vertical proportion curves |
| `seed`, realisation index | seed; number of realisations | seed; realisations |
| `modeling_realizations` summaries | (statistics over realisations) | (statistics over realisations) |
| P10 = low (10 % of values lower) | the cumulative convention of statistics; volumetric and reserves reporting (SPE-PRMS) uses the exceedance convention, where P90 is the low case - check which one a Petrel / RMS report uses before comparing | same remark |
| `modeling_export` (ROFF, GRDECL) | import as ROFF / Eclipse keyword | same |

## 15. Approximations and limits, in one place

1. One `dx`, `dy`, `dz` and one pair of axis directions per zone (section 4).
   No locally varying azimuth or anisotropy.
2. Samples are assigned to cells by their point; "lines" is approximated by
   length weights. A cell crossed between two samples without containing one is
   not blocked.
3. Trends: vertical per layer and polynomial lateral only; additive; residual
   assumed stationary. No 3D trend property. A property can act as a trend
   through `secondary` with a high coefficient.
4. Normal-score tails of a table-based target do not extrapolate beyond the target
   data; ties are ranked at random. Parametric target laws are truncated to the
   output range (default: the physical range of the curve family, else the data
   range); their reported moments (`distribution.expected`) include the truncation.
5. Simulation uses simple kriging with the stationary mean 0 (the median of the
   target distribution, plus trend). The mean is not treated as uncertain.
6. Unique neighbourhood with at most 8 000 conditioning cells per interval.
7. Exponential and gaussian models: periodic images are cut at ρ < 10⁻³
   (kriging differences up to 9·10⁻⁴ in normal-score units). Ranges several
   times the box need a lattice of twice the reach per axis: an 8 km exponential
   range on Drogon takes 10 million lattice cells and about 0.7 s per
   realisation; beyond 24 million cells the padding is capped, flagged, and the
   long-range covariance is approximate.
8. Gaussian model without nugget: a numerical nugget of 10⁻⁴ is added.
9. Kriging back-transforms the estimate (a median); `_kstd` is in normal-score
   units, exact or a Monte-Carlo estimate (±5 % per cell) as reported.
10. Co-simulation is the exact MM2 residual decomposition (cross-covariance
    `ρ C₂`), not a collocated cokriging under MM1. By default the entered variogram
    is the property's and is reproduced when the combination with the secondary is
    admissible; otherwise the closest admissible one is used and reported
    (`admissible`, expected curve). `variogramOf: residual` keeps the older meaning.
11. Facies: vertical proportion curves only; Gibbs sampling with at least 10
    sweeps, extended until two chains agree (`R̂` <= 3) or 500 sweeps, with the
    diagnostic reported; no gaussian facies variogram with a nugget below 0.05; a
    facies' variogram is that of its Gaussian field.
12. Per facies: fewer than three blocked cells -> pooled distribution,
    unconditional.
13. Declustering: cell declustering per layer with a fixed cell size.
14. SGS: reference implementation, small boxes only.
15. QC variograms are along the simbox axes and of the normal scores; they are
    not directional variograms of the back-transformed property.
16. Position uncertainty selects data; it is not simulated.
17. Percentiles of a realisation set have the sampling error of n realisations;
    cell-wise summaries are not realisations.

## 16. Endpoints

`modeling_describe`, `modeling_defaults`, `modeling_data`, `modeling_preview`,
`modeling_run`, `modeling_realizations`, `modeling_net_to_gross`, `modeling_qc`,
`modeling_properties`, `modeling_rename`, `modeling_remove`, `modeling_export`.
Parameters and results are typed in `frontend/src/lib/api/types.modeling.ts`.
Results are grid properties (`GridProp.origin = 'computed'`, provenance in
`meta`): the `grid_*` endpoints display, compare and export them.

## References

* Almeida, A.S. & Journel, A.G. (1994). Joint simulation of multiple variables with a Markov-type coregionalization model. *Mathematical Geology* 26(5), 565-588.
* Armstrong, M., Galli, A., Beucher, H., Le Loc'h, G., Renard, D., Doligez, B., Eschard, R. & Geffroy, F. (2011). *Plurigaussian Simulations in Geosciences*, 2nd ed. Springer.
* Babak, O. & Deutsch, C.V. (2009). An intrinsic model of coregionalization that solves variance inflation in collocated cokriging. *Computers & Geosciences* 35(3), 603-614.
* Chilès, J.-P. & Delfiner, P. (2012). *Geostatistics: Modeling Spatial Uncertainty*, 2nd ed. Wiley. (Conditioning by kriging: sec. 7.3.)
* Daly, C., Quental, S. & Novak, D. (2010). A faster, more accurate Gaussian simulation. GeoCanada 2010, CSEG conference abstract. (Public description of Petrel's Gaussian random function simulation; read here in summary only.)
* Deutsch, C.V. (1989). DECLUS: a Fortran 77 program for determining optimum spatial declustering weights. *Computers & Geosciences* 15(3), 325-332.
* Deutsch, C.V. & Journel, A.G. (1998). *GSLIB: Geostatistical Software Library and User's Guide*, 2nd ed. Oxford University Press.
* Dietrich, C.R. & Newsam, G.N. (1993). A fast and exact method for multidimensional Gaussian stochastic simulations. *Water Resources Research* 29(8), 2861-2869.
* Emery, X. & Lantuéjoul, C. (2006). TBSIM: a computer program for conditional simulation of three-dimensional Gaussian random fields via the turning bands method. *Computers & Geosciences* 32(10), 1615-1628.
* Emery, X. & Peláez, M. (2011). Assessing the accuracy of sequential Gaussian simulation and cosimulation. *Computational Geosciences* 15, 673-689.
* Emery, X., Arroyo, D. & Peláez, M. (2014). Simulating large Gaussian random vectors subject to inequality constraints by Gibbs sampling. *Mathematical Geosciences* 46, 265-283.
* Freulon, X. & de Fouquet, C. (1993). Conditioning a Gaussian model with inequalities. In *Geostatistics Tróia '92*, Kluwer, 201-212.
* Galli, A., Beucher, H., Le Loc'h, G. & Doligez, B. (1994). The pros and cons of the truncated Gaussian method. In *Geostatistical Simulations*, Kluwer, 217-233.
* Geweke, J. (1991). Efficient simulation from the multivariate normal and Student-t distributions subject to linear constraints. *Computing Science and Statistics: Proc. 23rd Symposium on the Interface*, 571-578.
* Goovaerts, P. (1997). *Geostatistics for Natural Resources Evaluation*. Oxford University Press.
* Journel, A.G. (1983). Nonparametric estimation of spatial distributions. *Mathematical Geology* 15(3), 445-468.
* Journel, A.G. (1999). Markov models for cross-covariances. *Mathematical Geology* 31(8), 955-964.
* Journel, A.G. & Huijbregts, C.J. (1978). *Mining Geostatistics*. Academic Press.
* Le Ravalec, M., Noetinger, B. & Hu, L.Y. (2000). The FFT moving average (FFT-MA) generator: an efficient numerical method for generating and conditioning Gaussian simulations. *Mathematical Geology* 32(6), 701-723.
* Matheron, G., Beucher, H., de Fouquet, C., Galli, A., Guérillot, D. & Ravenne, C. (1987). Conditional simulation of the geometry of fluvio-deltaic reservoirs. SPE 16753.
* Oliver, D.S. (1995). Moving averages for Gaussian simulation in two and three dimensions. *Mathematical Geology* 27(8), 939-960.
* Pyrcz, M.J. & Deutsch, C.V. (2014). *Geostatistical Reservoir Modeling*, 2nd ed. Oxford University Press.
* Shmaryan, L.E. & Journel, A.G. (1999). Two Markov models and their application. *Mathematical Geology* 31(8), 965-988.
* Steele, G.L., Lea, D. & Flood, C.H. (2014). Fast splittable pseudorandom number generators. *OOPSLA 2014*. (splitmix64.)
* Wood, A.T.A. & Chan, G. (1994). Simulation of stationary Gaussian processes in [0,1]^d. *Journal of Computational and Graphical Statistics* 3(4), 409-432.
* Xu, W., Tran, T.T., Srivastava, R.M. & Journel, A.G. (1992). Integrating seismic data in reservoir modeling: the collocated cokriging alternative. SPE 24742.
* SLB, *Petrel Petrophysical Modeling* and *Petrel Data Analysis* product pages (public descriptions of the transformation sequence and of the SGS and GRFS options).
