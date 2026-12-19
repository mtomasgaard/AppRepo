# Plot library round 2: new plot types and a look review (proposal, 2026-12-19)

Status: **proposal, waiting for the user's go-ahead**. Nothing here is built yet.

Order the user asked for:
1. Research additional plot types.
2. Review the plot look and layout (colours, typography, anatomy), covering the new types too.

`plot-library.md` is the catalog of the 48 plots that exist today.

---

## Part 1: new plot types

Sources:
- The domain staples that our catalog lacks.
- The FT Visual Vocabulary, a chart vocabulary in nine families: deviation, correlation, ranking,
  distribution, change over time, magnitude, part-to-whole, spatial, flow
  ([FT chart-doctor](https://github.com/Financial-Times/chart-doctor/blob/main/visual-vocabulary/README.md)).
- What Spotfire users add as mods (Pareto, violin, gauge, funnel).

Each row gives what the plot answers and what it needs.

### Tier 1: high value, data we already have (proposed first build)

| id (proposed) | plot | answers | data / roles | notes |
|---|---|---|---|---|
| `typewell` | Type well (type curve) | "what does a typical well do?", P10/P50/P90 well profile | production: time, rate, well; aligned on months on production | Each month's percentile comes from the sorted rates of all wells. Individual wells are grey context. P90 is the low case, petroleum convention. ([IHS typewell theory](https://www.ihsenergy.ca/support/documentation_ca/Harmony_Enterprise/2019_2/content/html_files/ref_materials/analysis_method_theory/typewell_theory.htm), [JPT on type wells](https://jpt.spe.org/guest-editorial-informing-beyond-best-fit-rethinking-best-practices-for-type-wells-and-doing-more-with-percentiles), [EIA normalisation](https://www.eia.gov/analysis/drilling/curve_analysis)) |
| `pareto` | Pareto | which few causes or wells make most of the total | category, value | Sorted bars, with the cumulative % in a panel above (one y-scale per panel) and the 80% line marked. Fits NPT causes, production contribution and downtime ([NPT Pareto use](https://blog.minitab.com/en/reduce-downtime-in-the-oil-and-gas-industry-a-data-driven-approach-to-minimizing-npt)) |
| `section` | Cross-section / gun barrel | the subsurface along a line: surfaces, well paths, tops, well spacing | surfaces grid + trajectories + tops; a line through wells | Wells as points at true vertical depth along a map line, flattened on a key surface ([gun barrel plot](https://support.welldatabase.com/knowledge/gun-barrel-plot), [ROGII](https://rogii.com/blog/blog-post-the-power-of-the-gun-barrel-plot)) |
| `vpc` | Vertical proportion curve | how facies proportions change with depth or stratigraphic layer | logs: depth (or relative position in zone), facies | Stacked horizontal proportions per depth bin; uses facies colours ([proportion curves](https://link.springer.com/doi/10.1007/978-3-642-19607-2_4)) |
| `daysdepth` | Days vs depth (benchmark) | is this well drilling faster than its offsets? | drilling: well, day, md, phase | Depth runs downwards. Offset wells are grey and the subject well is coloured. Option to remove NPT ([SLB DrillOps days-vs-depth](https://www.slb.com/videos/drillops-performance-insightsdays-vs-depth-workflow)) |
| `shf` | Capillary pressure / saturation-height | Sw above the free-water level, per rock type | scal: sw, pc, rocktype; optional logs: Sw, height | Pc or height against Sw per rock type, with a Leverett-J, Thomeer or Brooks-Corey fit and log Sw overlaid ([PetroWiki Pc models](https://petrowiki.spe.org/Capillary_pressure_models), [Techlog SHM](https://slb.com/products-and-services/delivering-digital-at-scale/software/techlog-wellbore-software/techlog/techlog-reservoir-engineering/techlog-saturation-height-modeling)) |
| `bullet` | Bullet / actual vs plan | are we on target? | value, target, optional bands, category | The dashboard answer to gauges; also a KPI tile option ("vs plan") |
| `ridgeline` | Ridgeline | how a distribution shifts across many groups (GR by zone, porosity by well) | value, group | Overlapping densities down the page. Best when there is a clear pattern across groups ([data.europa.eu](https://data.europa.eu/apps/data-visualisation-guide/density-violin-and-raincloud-plots)) |
| `dumbbell` | Dumbbell / slope | before vs after per item (plan vs actual EUR, base vs update) | category, value A, value B (or value + a 2-level split) | Less ink than grouped bars; slope variant for two time points |
| `cashflow` | Cash-flow profile | when does the project pay back? | year, cash flow | Bars per year, with the cumulative J-curve in a panel above (no dual axis). Payback and breakeven are marked |
| (all plots) | **Trellis for every plot** | the same plot per well, zone or run | any cat column | Spotfire trellis: generalises today's `split` (line, scatter, histogram only) to every plot |
| (table widget) | **In-cell bars and sparklines** | rank and trend inside a table | numeric columns | Cells show bar or sparkline columns, which beats a dozen KPI tiles |

### Tier 2: strong domain plots, need a column or a sample dataset we lack

| id | plot | needs | notes |
|---|---|---|---|
| `diagnostic` | Well-test / RTA log-log diagnostic | Δp or RNP, and its Bourdet derivative, vs elapsed or material-balance time | Slope guides for flow regimes: unit slope = storage, flat = radial, ½ = linear, ¼ = bilinear ([PetroWiki diagnostic plots](https://petrowiki.spe.org/Diagnostic_plots), [JPT transient well analysis](https://jpt.spe.org/describing-shale-well-performance-using-transient-well-analysis)) |
| `matbal` | Material balance (Havlena-Odeh / Campbell) | F, Eo, Eg, Np (from PVT plus production) | Straight line gives N. Campbell (F/Et vs Np) shows water influx ([PetroWiki water drive MB](https://petrowiki.spe.org/Material_balance_in_waterdrive_reservoirs)) |
| `nodal` | IPR / VLP (nodal) | reservoir pressure, PI or Vogel parameters, lift curve(s) | Operating point where the curves cross |
| `pvt` | PVT panel | Bo, Rs, μo vs pressure | Stacked panels on one pressure axis with a Pb line ([PetroWiki oil fluid](https://petrowiki.spe.org/Oil_fluid_characteristics)) |
| `piper` / `stiff` | Water chemistry | Na+K, Ca, Mg, Cl, SO4, HCO3+CO3 per sample | Piper: two ternaries and a diamond (hydrochemical facies). Stiff: polygons, also usable as map glyphs ([Piper](https://en.wikipedia.org/wiki/Piper_diagram), [Stiff](https://www.wikipedia.org/wiki/Stiff_diagram)) |
| `avo` | AVO intercept–gradient crossplot | intercept, gradient (LogAtlas seismic engine) | Fluid line and class quadrants I to IV ([SEG wiki](https://wiki.seg.org/wiki/Interpretation_of_AVO_attributes)) |
| `synthetic` | Synthetic seismogram / wiggle track | AI from logs, a wavelet (LogAtlas seismic) | A track beside log tracks |
| `hingle` | Hingle plot | porosity, Rt | Linear porosity against Rt^(−1/m); sibling of Pickett ([KGS Pickett & Hingle](https://www.kgs.ku.edu/software/Pf/)) |
| `creaming` | Creaming curve | discovery order or date, volume | Steps of cumulative discovered volume, bubble = discovery size ([Wood Mackenzie](https://www.woodmac.com/reports/upstream-oil-and-gas-creaming-curve-fingerprinting-part-3-new-metrics-of-exploration-difficulty-and-performance-150154038/)) |
| `sankey` | Sankey | volume flows: STOIIP → reserves → produced, or well → platform → export | |

### Tier 3: general vocabulary, cheap once tiers 1–2 exist
- **Ranking:** lollipop / dot plot.
- **Ranks over time:** bump chart, e.g. well rank by month.
- **Distributions:** beeswarm / strip, raincloud (half violin + box + points, best for 2–5 groups).
- **Time:** calendar heat map (daily uptime), horizon chart (many wells' rates in little height).
- **Spread:** interval / error-bar plot (P10–P90 per well or scenario).

**Not recommended:** radar charts and gauges; bullet does the gauge's job better.

---

## Part 2: look review (why the plots feel generic)

### What I tested
- One dashboard of 12 typical plots, rendered three times:
  - today's look;
  - the "Basin" palette with warm neutrals;
  - the "Jewel" palette with cool slate neutrals.
- The new palettes pass the dataviz validator in light mode: CVD separation, normal-vision floor, lightness band and chroma floor.
- **Result: the palette swap alone changes surprisingly little.**
- Today's first two hues (blue, then orange, at full saturation) are the Tableau 10 default, so the palette is *part* of the generic feel. But it is not the main part.

### What actually makes it generic (by impact)

1. **No domain colour conventions.** Subsurface people read colour by meaning, and we ignore it:
   - **Fluids:** RFT pressures draw gas blue and oil orange. The convention is gas red, oil green, water blue, also in production plots.
   - **Facies and lithology:** facies get palette slots. The convention is sand yellow/ochre, shale grey-green, limestone blue, dolomite purple, coal black, anhydrite pink.
   - **Colour maps:** every map, heat map and 3D view defaults to one blue ramp, whatever the property. Depth would get a depth ramp, porosity viridis-like, Sw a water ramp, net pay an oil ramp, pressure magma.
   - **Wells:** wells on maps are plain dots. The convention is oil, gas, injector and dry-hole well symbols.
2. **No restraint.** Every series is fully saturated and equally loud. Modern dashboards use one focus colour against grey context, label a few things directly, and keep colour for meaning.
3. **Heavy marks.** Large flat area fills, thick bar blocks with no gaps, big opaque points.
   - The skill's marks spec: thin marks, 2 px lines, rounded 4 px data ends, a 2 px surface gap between fills, alpha on dense points.
   - The heat map prints a 4-digit number in every cell (0.0409), so it reads as a spreadsheet.
4. **Flat typography and tile anatomy.** All tiles share one header pattern:
   - a 500-weight title;
   - a dot legend row;
   - the axis title above the axis.

   There is no subtitle line for measure, unit, filter and count, so the units end up in axis titles. Numbers are not tabular, and ticks and labels all have the same weight.
5. **Plain chrome.** Grey neutrals with no character; the cards are a white box on near-white.
6. **Few annotations.** Reference lines, last-value labels, P10/P50/P90 and targets are rare. They are what makes a chart feel authored rather than default.

### Proposed direction ("subsurface-native, restrained")

| # | change | where |
|---|---|---|
| L1 | **Semantic colours by meaning**: fluid and phase columns (gas / oil / water / injection), facies and lithology names, producer vs injector. Applied automatically by category names, and still overridable (fixed category colours exist) | colours.ts, colorer |
| L2 | **Auto colour maps by property** (depth, porosity, Sw, perm, net pay, pressure, thickness), chosen from the column name and unit; `colormap` still overrides | registry / colormap |
| L3 | **Focus + context**: past N series the rest go grey with the top ones named directly. A "highlight" option on any plot | kit, line / bar / scatter |
| L4 | **Mark spec pass**: area fill at reduced opacity with a 1.5–2 px top line; bars thinner with 2 px gaps and rounded data ends; points sized and faded by density; heat-map labels only where they fit, in an adaptive format (4.1 %) | basic.ts and the plot families |
| L5 | **Tile anatomy**: title 13 px/600 plus a subtitle (measure · unit · filter · n) in ink-2; a compact legend on the header line when it fits; axis titles drop what the subtitle says; tabular numerals; a three-step type scale | Tile.svelte, kit frame |
| L6 | **Neutrals and chrome**: a tinted neutral set (warm "Basin" or cool slate), hairline or soft-shadow cards, a quieter grid (y only, lighter) | app.css |
| L7 | **Annotation layer**: reference lines and bands (value, mean, P50, target), last-value labels, a shared callout style. Exposed to the agent as plot options | kit + registry |
| L8 | **Palette**: a new default with more character (Basin, validated in light mode), the current one kept as "Atlas". Dark steps re-tuned and validated against the dark surface | colours.ts, app.css |
| L9 | **Well symbols** on maps, sections and 3D (oil, gas, injector, dry) | spatial.ts |

Open choices for the user:
- the palette direction (Basin warm, Jewel cool, or keep Atlas);
- a bundled font (Inter, about 100 KB in the single-file bundle) vs the system font (Segoe UI in the Windows host). I recommend the system font with tabular numerals.

### Suggested order once approved
1. L1, L2, L4, L5 on the existing 48 plots: the biggest change in feel.
2. Tier-1 plots, built in the new style.
3. L3, L7, L9.
4. Tier 2 when the data is there; each needs a sample dataset first.
5. A screenshot gallery before/after; expose new options to the agent (skill, `find` synonyms, catalog).
