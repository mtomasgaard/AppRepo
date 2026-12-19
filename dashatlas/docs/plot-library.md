# DashAtlas plot library: what subsurface people plot, and why

A Spotfire-style dashboard for subsurface work does two things:

* It offers **a fixed library of plot types that know the domain**. A Pickett plot has
  Archie iso-saturation lines, a tornado sorts its bars by swing, and a decline plot fits
  Arps curves.
* It lets **any plot be bound to any dataset** through named *data roles*, such as x, y,
  color, size, category, depth and well.

The library is pre-defined on purpose. Free-form chart grammars (as in Vega or Plotly
Express) are flexible. But a reservoir engineer building a Chan plot should pick "Chan
plot" and drop in a production table, not build log-log axes and a derivative by hand.

This page is the catalog: what each plot is for, which data roles it takes, and the domain
logic it carries. The plot ids match `frontend/src/lib/plots/` (`registry.ts`). Each plot
also has a sample binding, so the Library page and the palette show it with real
(synthetic) data at once.

## How the Spotfire model maps here

| Spotfire idea | DashAtlas |
|---|---|
| Data tables, columns, calculated columns | `datasets` (column store, see `HANDOFF.md`); calculated columns are expressions stored in the dashboard |
| Visualization + "columns on axes" | plot type + data-role bindings (`bind: {x: 'PHIE', y: 'PERM', color: 'FACIES'}`) |
| Filters panel (range and check-box filters, shared across tables) | filter widget and filter drawer; a filter on a column applies to every dataset with a column of that name (`well`, `date`, ...) |
| Marking (one row is marked or not; a marked well shows in every view) | one global marking; it propagates through shared category columns (mark wells on a map → their logs and production light up) |
| Details visualization, "limit data using marking" | per-widget *Limit to marked* switch |
| Text area, KPI chart, cross table | text, KPI, table and cross-table widgets |
| Pages | dashboard pages (tabs) |
| Trellis | *Split by* role on line, scatter and histogram (small multiples); `options.trellis` on every 2D plot: one panel per category, one shared legend (panels on their own scales) |
| Lines & curves (reference lines, curve fits), highlighting | `options.refs` on every plot with axes: a value, date, statistic (mean, median, P10 / P50 / P90, min, max) or band; `options.highlight` greys all but the named categories; curve fits on the scatter |
| Well symbols on maps (Petrel / Spotfire map layers) | `symbol` role on map, section and 3D scene: oil, gas, injector, dry / P&A, shut-in, exploration and planned symbols in their fluid colours |

Spotfire docs: a details visualization shows what is marked in its master; marking has a
resolution of rows; by default a visualization follows its page's filtering. Sources:
[details visualization](https://docs.tibco.com/pub/sfire-analyst/latest/doc/html/en-US/TIB_sfire-analyst_UsersGuide/vis/vis_what_is_a_details_visualization.htm),
[marking](https://support.tibco.com/external/article/75335/explanation-of-marking-and-how-it-is-dis.html),
[the UI](https://docs.tibco.com/pub/spotfire/7.0.0/doc/html/intro/intro_user_interface.htm),
[glossary of visualization types](https://docs.tibco.com/pub/sfire-analyst/latest/doc/html/en-US/TIB_sfire-analyst_UsersGuide/other/other_glossary.htm).
For an upstream vendor's Spotfire template set, see
[IHS Analytics Explorer](https://onlinehelp.ihs.com/Energy/AnalyticsExplorer/AE_9.0/Webhelp/Content/AnalyticsExplorer/Templates_Visualizations.htm).
The [AAPG white paper](https://www.aapg.org/wp-content/uploads/aapg-media-manager/documents/Spotfire_White_Paper_Final.pdf)
makes the point that subsurface questions are rarely answered by one chart.

Design rules carried over from LogAtlas and SimAtlas:
* Visuals carry the page, with little text.
* One y-scale per chart: two measures of different scale go in stacked panels, never a
  second axis.
* Categorical colours are taken in a fixed order and follow the entity, not its rank.
* Single-hue sequential and two-hue diverging ramps; no rainbow by default.
* Marking is drawn in a reserved "marker pen" colour.
* Everything draws on a 2D canvas, so no view needs a GPU (the 3D views are projected on the
  CPU).

## Roles

| role kind | accepts |
|---|---|
| `num` | numeric column |
| `cat` | category column (text codes) |
| `date` | date column |
| `numdate` | numeric or date |
| `any` | anything |

A role may take several columns (`multi`), for example the y series of a line chart, the
axes of a parallel-coordinates plot or the tracks of a log plot. Some plots take a
*secondary dataset*. Examples: the log plot draws formation tops from a tops table, and the
map draws a gridded surface beneath the wells.

## Catalog

### Basic and statistical

| id | plot | roles | notes |
|---|---|---|---|
| `bar` | Bar chart | category, value (agg), color (cat) | sum, mean, count, min, max, median, P10, P90; stacked or grouped; horizontal; sorted |
| `line` | Line chart | x (num or date), y (multi), series (cat), split | gaps at NaN; log y; one panel per y column if their units differ (no dual axis) |
| `area` | Stacked area | x, y, series | stacked contributions, such as field rate by well |
| `scatter` | Scatter or crossplot | x, y, color (num or cat), size, label, split | log axes, regression line (linear, log-y, power) with r²; density shading past 20 k points |
| `bubble` | Bubble chart | x, y, size, color | scatter with a size role (area ∝ value) |
| `hexbin` | Density crossplot | x, y | 2D histogram (count, or mean of a third column), for big crossplots |
| `histogram` | Histogram | value, color (cat), split | stacked by category; cumulative-percent overlay option; log-x bins for permeability |
| `box` | Box plot | value, category | median, IQR, 1.5·IQR whiskers, outliers |
| `violin` | Violin plot | value, category | kernel density per category, with median marks |
| `heatmap` | Heat map | x (cat), y (cat), value (agg) | well × zone tables, monthly uptime |
| `treemap` | Treemap | group, subgroup, size | cumulative production by field → well |
| `parallel` | Parallel coordinates | axes (multi num), color | multi-attribute screening of wells or realisations |
| `corrmatrix` | Correlation matrix | columns (multi num) | Pearson r, diverging colours |
| `splom` | Scatter matrix | columns (multi num, ≤ 5), color | pairwise crossplots, histograms on the diagonal |
| `waterfall` | Waterfall | step (cat), value | NPV bridge, reserves reconciliation |
| `cdf` | Cumulative distribution (S-curve) | value, series | P90, P50 and P10 marked; "exceedance" option (probability ≥ x, the expectation curve) |
| `probit` | Probability plot | value, series | normal or log-normal probability paper; straight line means a (log)normal population; used for permeability (Dykstra–Parsons) |
| `timeline` | Timeline (Gantt) | lane (cat), start, end, color | rig schedule, well events |
| `pareto` | Pareto (round 2) | category, value | sorted bars; cumulative % in its own panel above; the cut-off (80 %) marked and the bars past it lighter; tail folds into "Other" |
| `bullet` | Bullet, actual vs plan (round 2) | category, value, target, low, high | thin actual bar, target tick, qualitative range behind; % of target at the right; does the gauge's job |
| `dumbbell` | Dumbbell, before vs after (round 2) | category, from, to | ring = from, dot = to (blue up, orange down), % change at the right; sorted by change |
| `ridgeline` | Ridgeline (round 2) | value, group | overlapping densities down the page, median tick; GR by zone, porosity by well |


### Uncertainty and decisions

| id | plot | roles | notes |
|---|---|---|---|
| `tornado` | Tornado | parameter, low, high, base | bars sorted by swing around the base case ([Tufte](https://www.edwardtufte.com/notebook/tornado-plots/), [Oracle Crystal Ball](https://docs.oracle.com/cd/E36352_01/epm.1112/cb_user/ch09s05s04s02.html)) |
| `tornadomc` | Sensitivity tornado from realisations | response, inputs (multi) | per input: response P50 in its bottom vs top decile, and rank correlation; no extra runs needed |
| `spider` | Spider plot | input percentile, response, parameter | % change of the response as each input sweeps P10→P90 ([REP help](https://rep-help-docs.pages.dev/pr_sensplots.htm)) |
| `fan` | Fan chart | x (date), y, realisation | P10–P90 and P25–P75 bands plus P50 line over time (ensemble profiles) |
| `cashflow` | Cash-flow profile (round 2) | time, value | yearly bars below, cumulative J-curve above (one y-scale per panel); maximum exposure, payback and total / NPV marked; discount rate option |

Caveats noted in the sources: holding the other inputs at P50 understates the sensitivity
when inputs are correlated, so `tornadomc` (from the realisations themselves) sits beside
the classic one-at-a-time `tornado`. P50s do not add.


### Petrophysics

| id | plot | roles | notes |
|---|---|---|---|
| `logtrack` | Well log plot | well, depth, tracks (multi), zone; secondary: tops (well, surface, depth) | one track per curve; resistivity on log scale; neutron–density overlay with crossover shading; tops across all tracks |
| `ndx` | Neutron–density crossplot | neutron, density, color | sandstone, limestone and dolomite lines (Schlumberger-style chart); gas and shale directions ([AAPG wiki](https://wiki.aapg.org/Log_analysis:_lithology)) |
| `pickett` | Pickett plot | porosity, resistivity, color | log–log; Archie lines of constant Sw for a, m, n, Rw ([KGS](https://www.kgs.ku.edu/General/Tutorial/pfeffer/pickett.html)) |
| `poroperm` | Porosity–permeability | porosity, permeability, group | semi-log; exponential fit per facies with the equation |
| `mn` | M–N lithology plot | sonic, density, neutron, color | M and N computed from DT, RHOB, NPHI; quartz, calcite, dolomite, anhydrite points ([PetroWiki](https://petrowiki.spe.org/Multiple_log_interpretation)) |
| `buckles` | Buckles plot | porosity, Sw, color | constant bulk-volume-water hyperbolas; points on one curve mean the zone is at irreducible saturation |
| `ternary` | Ternary plot | a, b, c, color | QFL composition, Vsh–Vsand–porosity |
| `lorenz` | Lorenz plot | permeability, porosity, thickness, well | cumulative flow capacity vs storage capacity; Lorenz coefficient (0 = homogeneous) ([GeostatsGuy](https://geostatsguy.github.io/GeostatsPyDemos_Book/GeostatsPy_heterogeneity_metrics.html)) |
| `correlation` | Well correlation panel | well, depth, curve; secondary: tops | wells side by side, one curve each, tops joined well to well; flatten on a top |
| `vpc` | Vertical proportion curve (round 2) | depth, facies, zone, well | facies share per depth bin, or per position in the zone (top to base, per well) |
| `shf` | Saturation-height (round 2) | sw, pc, rocktype; logs (sw, depth) | Pc or height above FWL against Sw; Brooks-Corey fit per rock type (Pd, λ, Swirr); log Sw overlaid from a second dataset with the FWL option |


### Production and reservoir engineering

| id | plot | roles | notes |
|---|---|---|---|
| `decline` | Rate–time decline | time, rate, well | semi-log; Arps exponential, hyperbolic and harmonic fit with forecast and EUR ([PetroWiki DCA](https://petrowiki.spe.org/Production_forecasting_decline_curve_analysis), [ResInsight](https://opm.github.io/ResInsight-UserDocumentation/plot-window/declinecurveanalysis)) |
| `ratecum` | Rate vs cumulative | cumulative, rate, well | exponential decline is a straight line here |
| `chan` | Chan WOR diagnostic | time, oil rate, water rate, well | log–log WOR and its derivative vs time: coning vs channelling ([Chan review](https://ojs.srce.hr/rgn/article/view/28756)) |
| `wctcum` | Water cut vs cumulative oil | cumulative oil, water cut, well | waterflood performance; log(WOR) option |
| `hall` | Hall plot | time, pressure, injection rate, well | ∫(p) dt vs cumulative injection; slope ≈ 1/injectivity, kinks show plugging or fracturing ([IHS Hall theory](https://www.ihsenergy.ca/support/documentation_ca/Harmony_Enterprise/2019_2/content/html_files/ref_materials/analysis_method_theory/hall_plot_theory.htm)) |
| `pz` | P/Z plot | cumulative gas, P/Z | straight-line fit and extrapolation to P/Z = 0 (GIIP) |
| `pressuredepth` | Pressure–depth (RFT) | pressure, depth, fluid, well | gradient fit per fluid; contacts where the gradients cross |
| `relperm` | Relative permeability | Sw, krw, kro, rock type; Pc optional | SCAL curves; log-scale option |
| `depthprofile` | Depth profile | depth, values (multi) | depth increasing downwards: mud-weight window (pore pressure, mud weight, fracture gradient), temperature, days vs depth ([PetroWiki wellbore stability](https://petrowiki.spe.org/Predicting_wellbore_stability)) |
| `typewell` | Type curve, P10/P50/P90 (round 2) | time, rate, well | wells on their own clock (months on production); P10–P90 band, P50, mean; shut-in months left out; months with fewer than N wells cut |
| `daysdepth` | Days vs depth (round 2) | day, depth, well, phase | offsets grey, the subject well coloured by phase; depth down; subject by option, marking or last |


### Maps and 3D

| id | plot | roles | notes |
|---|---|---|---|
| `map` | Map | x, y, color, size, label, well; secondary: grid surface | wells as dots or bubbles over a gridded surface (colour fill plus contours); pan, zoom, lasso marking; equal x/y scale |
| `contour` | Contour map | grid surface | a surface with labelled contours, plus optional well posts |
| `scene3d` | 3D scene | trajectories (x, y, z, well), points; secondary: grid surface | surface mesh, well paths and points; orbit; projected on the CPU |
| `scatter3d` | 3D scatter | x, y, z, color | point clouds (cells, samples); orbit |
| `rose` | Rose diagram | azimuth, weight | fracture strike or dip direction, well azimuths; 10° petals, optional bidirectional |
| `stereonet` | Stereonet | dip direction, dip, color | poles to planes on a lower-hemisphere equal-area net |
| `variogram` | Experimental variogram | x, y, value | semivariance vs lag distance from sampled pairs, with a spherical model fit |
| `section` | Section / gun barrel (round 2) | x, y, depth, label, color; surface grid | wells projected on a line (long axis or azimuth), at their depth, with the surface sampled under them; corridor option |


### Widgets (not plots)

| kind | what |
|---|---|
| text | heading and notes (light markdown: `#`, `**bold**`, lists) |
| kpi | one aggregated number with a sparkline and change |
| table | row table of a dataset (filtered, marked rows highlighted, sortable) |
| crosstab | pivot: rows × columns × aggregated value |
| filter | range sliders and check lists for chosen columns |
| (visuals from apps) | LogAtlas / SimAtlas data drawn as library plots: `source_visuals` lists ready-made plot specs; no app UI runs inside |

## Sample datasets (synthetic, `samples/`)

| dataset | rows | for |
|---|---|---|
| `wells` | well header (x, y, type, field, cumulatives, averages) | map, bubble, bar, treemap |
| `logs` | 14 wells × ~1 300 samples: GR, RHOB, NPHI, RT, DT, PHIE, SW, VSH, PERM, zone, facies | log plot, crossplots, histograms, Lorenz, ternary |
| `tops` | formation tops per well | log plot, correlation |
| `trajectories` | well paths (x, y, TVDSS) | 3D scene |
| `production` | monthly rates, cumulatives, pressures per well | decline, Chan, WCT, Hall, line, area, fan |
| `pressure` | RFT points | pressure–depth |
| `scal` | relative permeability and capillary pressure by rock type | relperm |
| `volumetrics` | 2 000 Monte-Carlo realisations of STOIIP | cdf, histogram, tornadomc |
| `sensitivity` | one-at-a-time low and high results | tornado, spider |
| `ensemble` | field rate per realisation over time | fan |
| `surfaces` | 120 × 100 grid: top reservoir, thickness, porosity, net pay | map, contour, 3D |
| `fractures` | image-log picks (dip direction, dip, type) | rose, stereonet |
| `gasfield` | gas reservoir pressure history | P/Z |
| `geomech` | pore pressure, fracture gradient, mud weight vs depth | depth profile |
| `npv` | economics bridge | waterfall |
| `schedule` | rig schedule | timeline |
| `petrography` | quartz, feldspar, lithics by sample | ternary |

The data are synthetic and look like a small North Sea oil field. They are labelled
synthetic in the app.
