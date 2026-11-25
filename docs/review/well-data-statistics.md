# Review: well-data handling, zonation, statistics and well-to-grid blocking

Reviewer: independent (petrophysics / geomodelling / statistics), 2026-11-25.
Scope: `logatlas/model.py`, `io/trajectory.py`, `io/zonation.py`, unit/mnemonic handling in
`io/project.py`, `io/las.py`, `families.py`, `analysis/zones.py`, `analysis/stats.py`,
`analysis/trends.py`, `grid/wells.py`, `grid/geometry.py`, `api/endpoints_{quality,stats,grid}.py`,
and the wire-type conventions in `frontend/src/lib/api/types{,.stats,.quality,.grid}.ts`.
Check scripts (outside the repo):
`/tmp/claude-0/-home-user-AppRepo/ab4da0a4-63c8-5c3e-896f-1a2a85463057/scratchpad/review_wellstats/`
(`mcm.py`, `synth*.py`, `drogon.py`, `drogon_grid.py`).

## Verdict

The core numerics are correct. I checked minimum curvature, the first-order TVDUNC formula,
weighted moments and quantiles, the KDE, the unit conversions it recognises, and cell location
and zone agreement, and they agree with hand calculations and independent code. For vertical
and moderately deviated wells with continuous sampling, the per-zone means, the statistics and
the blocked wells can be relied on.

**Horizontal and high-angle wells are not handled soundly.** The zone geometry treats every
zone run as a top-to-base penetration. As a result, laterals report wrong "complete"
thicknesses (Volve Hugin: 229 m and 282 m on the thickness map; Drogon A-4 Valysar 13 m against
a grid isochore of 18-22 m) and are put in the wrong place in the in-zone vertical trend.

The default weighting (`md`) lets a single lateral dominate pooled statistics: 84 % of the
Valysar weight in Drogon comes from one well. A data gap in a log turns its two edge samples
into tens of metres of weight. Some common unit spellings (`p.u.`, `percent`, `K/M3`) pass
through unconverted.

Use the zone-thickness maps, the vertical trends and the pooled statistics only with
`weighting: "tvd"` or an `INCL` cutoff, and only after checking the zone table for laterals,
until the `error` findings below are fixed.

## Findings

### E1 - error: zone runs in laterals give wrong "complete" thicknesses, which go straight onto the thickness map
*Where:* `logatlas/model.py:496-516` (`zone_intervals`); `logatlas/analysis/zones.py:39-64`
(`_zone_geometry`, summing `tvd_thickness` over runs and setting `complete`);
`zones.py:219-240` (`zone_values` "thickness"/"top_depth"/"base_depth", consumed by the maps
via `analysis/spatial.py:782`).

*What the code does:* each contiguous run of a zone code gets
`tvd_thickness = |TVDSS(exit) - TVDSS(entry)|`. `open_top` and `open_base` are set only when
the run touches the first or last sample of the well's data. Per (well, zone), the
`tvd_thickness` of all runs is summed. `complete = not open_top(first run) and not
open_base(last run)`.

Nothing checks that a run actually crosses from the zone above to the zone below. These cases
are all reported as complete, measured penetrations:
* a lateral that enters through the top and leaves through the top again;
* a lateral that sails 800 m through the zone;
* a well with several re-entries.

*What is correct:* a thickness (isochore, TVT) needs one boundary crossing into the zone above
and one into the zone below, close together in map view. Otherwise the TVD difference
includes structural relief along the path. Petrel and RMS compute isochores and well-top
thicknesses from the tops, with a TVT/TST correction for dip. They do not use the TVD span of
a lateral. Summing the runs double-counts the same stratigraphic interval.

*Demonstration:*
* Synthetic, flat beds, B = 20 m thick (`synth2.py`). A lateral enters B and leaves through
  its top. The tool returns `thickness = 0.0 m, complete = True` at the lateral midpoint. The
  vertical well returns 20.0 m.
* Synthetic, dip 0.57° (`synth3.py`). The lateral sails 4-5 m below the top. The tool returns
  `5.13 m, complete = True`. It also returns `top_depth` = 2000.87 at the run midpoint, where
  the true top is 2003.41.
* Drogon (`drogon.py`, `drogon_grid.py`). For 55_33-A-4 in Valysar, the run is 807 m MD with
  INCL 88.5-89.6°. The tool reports `tvd_thickness = 12.99 m, complete = True`. The grid
  Valysar isochore along the same lateral is min 18.0, median 18.9, max 21.8 m.
* Volve, Hugin Fm. These are all `complete = True` and all go into `zone_values("thickness")`.
  Vertical and near-vertical wells give 18-125 m.

  | Well | Runs | MD (m) | Tool "thickness" (m) |
  |---|---|---|---|
  | 15/9-F-11 B | 7 | 584 | 229.3 |
  | 15/9-F-15 D | 1 | 1089 | 281.6 |
  | 15/9-F-14 | 2 | 513 | 217.5 |
  | 15/9-F-1 C | 2 | 425 | 96.3 |

*Smallest acceptable fix:*
1. Classify each end of a run by the zone on the other side of the boundary: shallower in the
   stratigraphic order = top, deeper = base, no zone or open = unknown.
2. Mark a run `complete` only if it has one top end and one base end.
3. Never sum `tvd_thickness` over runs. Use the single complete run, or the shortest one when
   there are several.
4. Leave thickness, top and base undefined for runs whose entry and exit are more than a small
   map distance apart, or whose mean INCL exceeds a threshold. Otherwise apply the dip
   correction `TVT = TVD·(1 − tan I·cos β·tan δ)`.
5. Post `top_depth` and `base_depth` at the boundary crossing (the pick position), not at the
   run midpoint (see M5).

### E2 - error: the in-zone vertical trend / VPC places lateral samples at the wrong stratigraphic position
*Where:* `logatlas/analysis/trends.py:70-97` (`zone_positions`).

*What the code does:* the run's shallower end is taken as the zone top and its deeper end as
the zone base. Each sample then gets `(TVDSS − shallow)/(deep − shallow)`. A run is rejected
only if it is thinner than 1 m TVD or open on the needed side.

A lateral that enters at the top and leaves through the top again, or drifts with structure,
passes both tests. Its samples are then stretched over 0-1, although they all sit in a thin
slice of the zone.

*What is correct:* stratigraphic position = the distance below the zone top surface at the
sample's x, y, divided by the local isochore. In practice this comes from the grid layer index
of the blocked well (Petrel's VPC uses upscaled cells per layer) or from interpolated top and
base surfaces. The run's TVD span is only valid for a top-to-base penetration with little
lateral offset.

*Demonstration:*
* Synthetic (`synth3.py`): φ rises linearly from 0.10 at the top to 0.30 at the base. The
  lateral samples truly lie at proportional positions 0.00-0.25. The tool assigns them
  0.01-1.00. 1013 of 1076 samples land in the base layer.

  | Layer | Truth | Tool, default `md` weighting |
  |---|---|---|
  | 1 | 0.12 | 0.112 |
  | 2 | 0.16 | 0.138 |
  | 3 | 0.20 | 0.161 |
  | 4 | 0.24 | 0.186 |
  | 5 (base) | 0.28 | 0.126 |

  With `INCL <= 60` the tool recovers the truth exactly.
* Drogon (`drogon_grid.py`): located in the grid, every A-4 Valysar sample is in layers 0-7 of
  20 (top 40 % of the zone). The tool's VPC puts them across the whole zone, and the two base
  layers hold 1215 and 866 samples, mostly A-4.

  | Valysar PHIT VPC | Top layer | Base layer | Shape |
  |---|---|---|---|
  | Tool, default | 0.277 | 0.223 | flat, 0.22-0.28 |
  | INCL <= 60 (vertical wells only) | 0.20 | 0.11 | clear downward decrease |

  The default answer is the wrong trend shape for a modelling input.

*Fix:*
* Apply the same top-end / base-end classification as E1, and require it for
  `proportional`.
* When a grid with zone mapping is loaded, use `(K − k0 + 0.5)/(k1 − k0)` from the located
  cell as the proportional coordinate.
* At minimum, exclude runs whose mean INCL is above about 60-70° by default and report them in
  `excludedWells`.

### E3 - error: a gap in the log samples gives the edge samples half the gap as weight
*Where:* `logatlas/model.py:195-211` (`sample_thickness`). The claim in
`analysis/stats.py:7-10` and `types.stats.ts:8-10` ("gaps or irregular sampling do not bias
the result") is false.

*What the code does:* `DMD_i = (MD_{i+1} − MD_{i−1})/2` with no cap. Where rows are physically
missing (a spliced logging run, a CSV holding only valid rows, merged files), each sample next
to the gap represents half of the gap.

*Demonstration (`synth.py`):* 10 m logged at 0.5 m, a 100 m gap, then 10 m more. The two edge
samples get `DMD = 50.25 m` each. Setting one edge sample to 0.90 moves the weighted mean to
0.535. The length-weighted truth is 0.215.

*Fix:* cap each half-interval at the well's nominal step, e.g. `min(gap/2, median(ΔMD)/2)`,
and treat gaps larger than about 2× the step as breaks. Also correct the two docstrings. The
sample projects have no such gaps (max ΔMD 0.3 m), so their numbers are not affected.

### E4 - error: common percent and density unit spellings are not converted
*Where:* `logatlas/families.py:207-222` (`normalise_units`).

*What the code does:* percent → fraction only for the units `%`, `pu` or a missing unit (by
value range). kg/m³ → g/cm³ only for `kg/m3`, `kg/m^3`, `kg/m**3`, `kgm3` or a missing unit.

*Demonstration (`synth4.py`):*
* NPHI with values 5-45 and unit `p.u.`, `percent` or `PERC` stays 5-45. So do mislabelled
  `v/v`, `dec` and `frac`.
* RHOB with values 2350-2450 and unit `K/M3` stays 2350-2450. `K/M3` is the common
  Schlumberger LAS spelling.

None of these is flagged. A porosity of 20 "v/v" then goes into every statistic and into
saturation-height modelling.

*Fix:*
* Normalise unit strings by removing `.` and spaces and lower-casing, and accept
  `p.u.`/`percent`/`perc`/`pct` and `k/m3`/`kg/m³`.
* Apply the value-range test whatever the unit says. If p99 > 1.5 for a fraction family, or
  median > 100 for RHOB, convert and warn, or at least warn.

### E5 - error: net thickness is computed from net length, not N/G × gross, so filters and missing values shrink it
*Where:* `logatlas/analysis/zones.py:144-150`.

*What the code does:*
* `ntg = net_md / evaluated_md`, which is correct.
* `net_tvd_thickness = net_md × (tvd/md of the whole zone)`, where `net_md` counts only samples
  that pass the whole filter and have valid net curves.
* Samples removed by an `INCL` or `TVDUNC` cutoff, an exclusion, or missing VSH/PHIT therefore
  count as non-net in the net thickness, but not in the N/G.

*Demonstration (`synth4.py`):* a 100 m MD zone, 80 % net throughout, high-angle in its lower
half.

| Filter | Gross TVD thickness (m) | N/G | Net thickness (m) | N/G × gross (m) |
|---|---|---|---|---|
| None | 66.8 | 0.80 | 53.4 | 53.4 |
| `INCL <= 60` | 66.8 | 0.758 | 26.7 | 50.6 |

The `net_thickness` map variable silently halves under the very filter the app recommends for
laterals.

*Fix:* `net_tvd_thickness = ntg × tvd_thickness`. Report the evaluated fraction (`coverage`)
next to it, and set the value to NaN below a coverage threshold.

### E6 - error (for horizon-named picks): a well climbing back up through a surface stays in the wrong zone
*Where:* `logatlas/io/zonation.py:116-146` (`zones_from_picks`) and the module docstring
(lines 14-16).

*What the code does:* at every pick the zone switches to the pick's name, whatever direction
the well is going. This is correct only if every pick is named after the zone being entered.
Volve's picks follow that convention: every F-11 B pick is on a downward path. Petrel and RMS
well tops are normally named after the horizon instead. A lateral climbing out of B through
"Top B" then enters A, but the tool keeps it in B.

*Demonstration (`synth.py`):* picks A @900, B @1000, B @1600 (an upward crossing of Top B).
Every sample from 1000 to 1750 m is coded B. Samples deeper than 1600 m MD are in A.

*Fix:*
* Use the trajectory's TVD direction at each pick: dTVD/dMD < 0 means an upward crossing.
* On an upward crossing of a top pick "X", switch to the zone immediately above X in the
  global order.
* Document which pick-naming convention is assumed, and warn when picks repeat with
  decreasing TVD.

### M1 - misleading: default `md` weighting lets one lateral dominate pooled statistics, VPCs and depth trends
*Where:* `logatlas/model.py:162,386-395` (default `weighting="md"`); this is how
`stats.statistics`, `histogram`, `raincloud`, `crossplot`, `trends.*` and `compare("logs")`
weight samples.

*Demonstration (`drogon.py`), Valysar PHIT:*

| Weighting / filter | A-4 weight share | Pooled mean |
|---|---|---|
| `md` (default) | 84 % | 0.243 |
| `equal` | 84 % (uniform 0.15 m sampling) | 0.243 |
| `tvd` | 8 % | 0.188 |
| `INCL <= 60` | 0 % | 0.183 |

One well out of nine sets the default answer, and nothing tells the user.

*Comment:*
* Per-cell counting in Petrel blocked-well statistics also lets laterals contribute many cells,
  but there one cell is one cell. Here the 0.15 m lateral samples each count by length.
  Blocked A-4 is only 43 cells in Drogon, comparable to a vertical well's 36-55.
* Neither `md` nor `tvd` weighting is spatial declustering. `tvd` mostly suppresses the
  lateral, because its weight goes to 0 at 90°.

*Fix:*
* Report the weight share of the largest single well in every statistics result, and warn
  above about 30-50 %.
* For zone-level pooled statistics and VPCs, either default to `tvd` or offer per-well
  equalisation, i.e. one well = one vote at the zone-average level.
* Say plainly in the UI which weighting produced the number.

### M2 - misleading: TVDUNC is a correct first-order formula with optimistic defaults, and ignores trajectory approximation
*Where:* `logatlas/model.py:39-41,214-273`; `api/endpoints_quality.py:71-93`;
`types.quality.ts`.

*Formula:* `σ_TVD = √[(σ_I·HD)² + (ε·TVD_RKB)²]`.
* For a systematic inclination error, ∂TVD/∂I = −sin I·ΔMD integrates to σ_I × horizontal
  displacement.
* For a systematic depth-scale error, ∂TVD/∂MD = cos I integrates to ε × TVD.

So the formula is the right first-order model for the vertical component. I reproduced it
independently on A-4 to 0.001 m (6.69 m at TD).

*Defaults:*
* ε = 5.0e-4 is close to the ISCWSA MWD depth scale factor (DSF ≈ 5.6e-4, systematic;
  Williamson 2000, SPE 67616).
* σ_I = 0.15° is at the optimistic end. In the ISCWSA basic MWD model the inclination-type
  vertical terms at high angle are dominated by BHA sag (≈0.2° 1σ), plus misalignment and
  accelerometer bias. Their root-sum-square is about 0.2-0.25°.
* With 0.21° and 5.6e-4, A-4 TD gives 9.3 m, against the tool's 6.7 m.
* Not modelled: the depth reference term (≈0.35 m), depth stretch, and the lateral components.

I could not reach the ISCWSA e-book from this sandbox (network blocked). The magnitudes above
are from the published MWD model paper and should be confirmed against the current ISCWSA
Rev 4/5 tables.

*Misleading parts:*
1. Trajectories "approximated from picks" (every Volve well except F-12) get the same TVDUNC
   as a surveyed well. For F-12, the path built from its picks differs from the
   minimum-curvature survey path by up to 15.4 m in TVD and 119 m horizontally, while
   TVDUNC there peaks at 3.3 m.
2. Users will compare TVDUNC with the zone and layer thickness. A-4 has 3.2-5.3 m TVDUNC in
   Valysar, against about 1 m grid layers and an 18-22 m zone. The blocked layer index of a
   lateral is therefore uncertain by several layers, and nothing warns about it.
3. The docs do not state that TVDUNC is 1σ relative to a perfect reference. Survey ellipses
   are usually quoted at 2σ or 2.79σ.

*Fix:*
* Raise the default to about 0.2-0.25° or label 0.15° as "good-quality MWD with sag
  correction".
* Add a large fixed term, or flag the curve as unreliable, for approximate trajectories.
* Expose TVDUNC divided by local zone or layer thickness as the screening quantity.

### M3 - misleading / gap: blocked logs are always arithmetic DMD-weighted means, including permeability
*Where:* `logatlas/grid/wells.py:22-27,154-160`; also `grid/geometry.py:78-87` (layer map
"mean" is a dz-weighted arithmetic mean).

*Demonstration (`drogon_grid.py`):* for KLOGH in Drogon, the in-cell arithmetic/geometric ratio
has median 1.00, p90 228 and max 1.7×10⁵. In 10 % of cells, the blocked perm is more than two
orders of magnitude above the geometric average.

Petrel's "Scale up well logs" offers arithmetic, geometric, harmonic and RMS averaging, and
geometric is the usual choice for horizontal permeability. Here there is no choice, and the
method string reported in the result does say "arithmetic".

*Fix:* geometric averaging by default for log-scale curves (`is_log_curve`), with a
per-curve method option.

### M4 - misleading: the blocked-well side of the grid vertical profile cannot be filtered
*Where:* `logatlas/api/endpoints_grid.py:247-256`; `grid/wells.py:493-494` calls
`block_wells(model, project, [curve])` with the default `Filter()`.

*Consequence:* INCL/TVDUNC cutoffs, the weighting and the well selection do not reach the
blocked VPC that is drawn next to the grid's. So the lateral filtering the user relies on
elsewhere is silently absent here. Manual exclusions do apply.

*Fix:* pass the request's filter through.

### M5 - misleading: top/base depth values are posted at the zone midpoint in the well
*Where:* `logatlas/analysis/zones.py:49-51,206-208`.

For A-4 Valysar, the posted x, y is the midpoint of an 807 m run. It lies about 420 m from
the entry pick at (463850, 5931573). In `synth3.py` the posted value is 2.5 m off the true top
at the posted point. The docstring admits this, but the map does not.

*Fix:* use `Well.tops` (or the boundary crossing) x, y for top_depth and base_depth.

### M6 - misleading: "thickness" is TVD along the path, not dip-corrected, in deviated wells
*Where:* `model.py:511-512`; `zones.py:57`; `types.spatial.ts:309-310`
("Thickness = vertical (TVD) thickness along the path").

For a straight segment with inclination I, at azimuth β to the dip direction of a bed dipping
δ, TVT = TVD·(1 − tan I·cos β·tan δ). With I = 60° drilled down-dip through a 5° dip, the
error is 15 %. The code documents "not corrected for dip", but uses the value on isochore-type
maps with `complete = True`.

*Fix:* as E1. At least flag runs with large horizontal offset in the zone table.

### M7 - misleading: "Base" picks leave long stretches of laterals unzoned, and they silently drop out of every zone-filtered result
*Where:* `logatlas/io/zonation.py:133-140`.

| Volve well | Unzoned MD | Location |
|---|---|---|
| 15/9-F-1 C | 3504-3853.7 m (350 m, 113 m TVD) | below "Hugin Fm. Base" |
| 15/9-F-11 B | 3539-3809.5 m (270 m) | below "Hugin Fm. Base" |

This is the documented rule, but there is no warning or count in the zone table. The well
is most likely in the underlying formation (Sleipner).

*Fix:* report unzoned along-hole length per well. Optionally, assign the next zone below in
the stratigraphic order when a Base pick is crossed downward.

### M8 - misleading (minor): two different percentile definitions
`analysis/stats.py:75-95` uses Hazen (type 5). `grid/wells.py:213-223` uses the weighted type-7
analogue. The same data give different P10/P90 in the statistics panel and the logs-vs-grid
comparison: p10 0.5857 vs 0.5912 and p90 1.7872 vs 1.7724 in `synth4.py`. Use one function.

### M9 - misleading (minor): RMA is described as "the usual choice for poro-perm"
*Where:* `logatlas/analysis/stats.py:625-633`; `types.stats.ts:98`.

For predicting log k from φ, which is what a model transform is, OLS of log k on φ is the
conditional-mean estimator. RMA reproduces the spread but is not a predictor (Jensen, Lake,
Corbett & Goggin, *Statistics for Petroleum Engineers and Geoscientists*, regression
chapters). Back-transforming `10^(fit)` gives the conditional median, i.e. the geometric mean,
not the arithmetic mean of k.

*Fix:* say this in the docstring and in the UI help.

### Minor
* `model.py:480-486`: a zone boundary snaps to any pick between two samples, including
  unrelated ones. A "Fault F1" pick at 1004.1 became the A/B boundary instead of the B pick
  at 1004.5 (`synth4.py`). Match picks by zone name.
* `stats.py:126`: when all weights are 0 (e.g. `tvd` weighting on a purely horizontal subset)
  `describe` silently falls back to equal weights and reports `weight = n`, not 0. `min`/`max`
  always include zero-weight samples.
* `stats.py:142-144`: geometric and harmonic means drop k ≤ 0. Dropping zeros biases the
  harmonic mean high. It is documented, but it is the case where the harmonic mean matters
  most.
* `io/trajectory.py:120-123`: a 180° dogleg (antiparallel stations) gives `tan(π/2)` and
  garbage. For (90°, 0°) → (90°, 180°) over 100 m, the tool returns a 63.7 m TVD drop for a
  horizontal hole. Reject or warn on dogleg ≥ ~179°.
* `io/trajectory.py:44-66`: positions between survey stations are interpolated along chords,
  not arcs. The maximum TVD error at 3°/30 m DLS is 0.20 m with 30 m stations and 2.17 m with
  100 m stations (`mcm.py`). Interpolate with minimum curvature.
* `io/tables.py:85-90`: CSV/tops/trajectory tables drop the units row. Feet depths in CSV logs,
  tops and position tables are never converted (only LAS depth/elevation/coords are,
  `io/las.py:78,104,114`), and CSV log curves lose their units (so only the range heuristics
  of E4 apply).
* `model.py:204-205`: a single-sample well gets DMD = 1 m (arbitrary).
* `trends.py:241-247`: the exponential "compaction" fit is referenced to TVDSS = 0, not to
  burial depth below the mudline, and is fitted in ln-space, which minimises relative error.
  Both are documented. Fine as a screening fit, not as Athy φ0.
* Data, not code: `data/drogon/trajectories/55_33-A-4.csv` has MD 0→13 m with TVDSS
  −49→−30.9 m (more TVD than MD).

## Confirmed correct (how checked)
* **Minimum curvature** (`io/trajectory.py:97-130`), all in `mcm.py`:
  * a constant 3°/30 m build arc reproduces the analytic circle to 2e-13 m;
  * one interval checked by hand (I 10→13°, A 30→40°, ΔMD 30 m, DL 3.591°, RF 1.000328), with
    ΔN, ΔE, ΔV identical to 1e-12;
  * the small-dogleg limit (RF = 1), azimuth wrap 359°→1°, and vertical-to-90° in one step;
  * TVDSS = −KB at MD 0, and the vertical extension to the first station.
* **INCL** (10 m chord): matches the trajectory segment inclinations (A-4 max 89.65° vs
  89.47°).
* **TVDUNC:** reproduced independently on A-4 (max diff 0.001 m), including the closure-distance
  start for trimmed logs.
* **Zone runs:** run splitting, re-entry numbering and `open_top`/`open_base` at the data ends
  are correct on Drogon and Volve. Boundaries are placed at the matching pick when it lies
  between samples. Picks are ordered by their observed above/below relations, and the Volve
  zone order comes out right.
* **Zone table:** for vertical wells the means and std are correct. Synthetic V: φ linear
  0.10-0.30 gives 0.1975 with 0.5 m sampling and edge half-weights. Coverage and N/G (net/
  evaluated) are correct.
* **Weighted quantiles** (`stats.py`): equal to `numpy.percentile(method="hazen")` when
  unweighted. P10 < P90 is stated consistently in docs and types.
* **KDE:** Silverman with weighted spread and Kish n_eff. The lattice size cannot overflow.
* **Correlation:** weighted Pearson; Spearman with average ranks.
* **Line fits:** OLS and RMA slope formulas are correct, and the equation text matches the
  transform.
* **Unit conversions:** `%`/`pu`, a missing unit by range, kg/m³, us/m → us/ft and mm → in
  convert correctly. LAS depth and header elevations in feet are converted (0.3048). PHIF →
  PHIE and VCL → VSH are documented choices, not silent value changes.
* **Cell location:** xtgeo `get_ijk_from_points` with active, inactive and outside counts
  reported. Drogon log-zone vs grid-zone agreement is 97.5 % (Valysar 100 %, Therys 99 %,
  Volon 94 %).
* **Isochore:** the isochore = Σ active dz, and the Drogon Valysar values (18-22 m) are
  consistent with the vertical wells' zone thicknesses (17.7-21.8 m).
* **Tests:** the existing tests (`test_quality`, `test_stats_analysis`,
  `test_io_trajectory_zonation`, `test_core`) pass.

## Not reviewed
* `analysis/spatial.py` (kriging and variograms). It consumes `zone_values`, so E1, M5 and M6
  propagate into it. Its own run-thickness guard at lines 244-245 was not assessed.
* The frontend rendering of these results.
* `families.py` alias choices beyond unit and mnemonic number changes.
* The `xtgeo` point-in-cell algorithm itself, used as is.
* Survey files with magnetic, grid or true north handling. The docstring says convergence is
  not applied, and I did not check that further.
