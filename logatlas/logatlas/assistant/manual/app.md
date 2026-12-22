# LogAtlas app manual (for the assistant)

Hand-written pages; the endpoint reference, the settings table and the methods notes
(docs/*.md) are added by `logatlas/assistant/manual.py` from the code and the docs, so they
follow the app. A section starts with `## <id> | <title>`.

## about | What LogAtlas is
A desktop app for geospatial analysis of well logs ahead of and through reservoir modelling:
where the wells are, what each zone looks like across the field, how properties vary vertically
and laterally, whether a 3D grid honours the wells, and - after the grid is built - property
modelling, saturation height, volumes and a simulation-ready hand-over. A Svelte UI in a native
window with a Python engine; no network port. Data stay on the user's machine. Conventions:
metres, projected X / Y, MD along hole, TVDSS positive down, fractions for porosity and Sw.

## views | The views (sidebar order)
overview (Overview), map (Map), logs (Log viewer), statistics (Statistics), spatial (Spatial
analysis), view3d (3D view), gridqc (Grid QC), modeling (Modelling), simready (Simulation model).
Every analysis view uses the global filter (filter bar on top). Map, 3D view, Log viewer and
Spatial analysis take part in linked views with the plot dock and the marking bar; Statistics has
the marking bar without the dock. See view:<id> for each.

## view:overview | Overview
Purpose: what is in the project. Shows the project chooser (samples, open folder, import files),
the wells table (location, depth range, path type, curves), curve coverage per well, zones with
their well counts, and load warnings (folded, each with what to add to fix it).
Use it for: checking what loaded, which wells miss which curves, why a well has no location.

## view:map | Map
Purpose: the field in plan view. Wells and trajectories coloured by zone; one value per well per
zone as bubbles or labels (mean of a curve, zone thickness, N/G, top depth); interpolated surfaces
by kriging / IDW / nearest / trend with kriging standard deviation and leave-one-out
cross-validation; lateral trend surfaces with residuals; grid layers and isochores when a grid is
loaded; the field outline. Controls: the curve or variable, the zone, the algorithm and its
variogram, colour scale, background. Shift-click wells or Shift-drag a lasso to mark them.
Use it for: lateral trends, sparse areas, outliers per well, comparing a map with the grid layer.

## view:logs | Log viewer
Purpose: logs along the well. Multi-track log plot (zone track, GR, porosity, Sw, permeability,
density-neutron, resistivity, facies), editable tracks, picks, cursor read-out; multi-well
correlation flattened on a pick. Shift-drag (or a drag with Exclude picked in the bar) saves a manual exclusion of a
stretch (all curves or chosen ones) with a reason; a drag with Mark picked marks a
depth range. Picks, zones, the geometry track and dimming are in the Show menu.
Use it for: QC of a well, spikes and washouts, checking zone picks, choosing exclusions.

## view:statistics | Statistics
Purpose: distributions and relations. Histograms and CDFs per zone / well / facies, raincloud
plots, a summary table (n, mean, std, percentiles - weighted as the filter says), box plots, a
crossplot with linear or RMA fits per group, the correlation matrix, the per-well zone table with
net cutoffs (net thickness, N/G). Dragging over a histogram marks a value range.
Use it for: comparing zones or wells, choosing cutoffs, poro-perm relations, checking the weighting.

## view:spatial | Spatial analysis
Purpose: spatial continuity and trends before modelling. Vertical and horizontal variograms with an
editable model (type, nugget, ranges), the variogram map and the anisotropy ellipse, vertical trend
and facies proportion curves per zone, depth trend, lateral trend with Moran's I, cell
declustering (naive vs declustered mean), well spacing diagnostics.
Use it for: variogram ranges for modelling, whether declustering matters, trends to model.

## view:view3d | 3D view
Purpose: wells, zones and the grid in 3D. Well paths coloured by zone or a log, zone tops,
wells-only surfaces, the grid shell with I / J / K slicing and value thresholds. Works without a
GPU (software rendering; recovers from a lost WebGL context).
Use it for: geometry checks, laterals against the grid, where a property is high.

## view:gridqc | Grid QC
Purpose: does the grid honour the wells. Logs vs upscaled (blocked) wells vs a grid property:
distributions on shared bins, a per-zone table, a blocked-vs-grid crossplot, vertical profiles per
layer, zone agreement between the zone log and the grid zones.
Use it for: checking an imported or modelled property against the logs it should honour.

## view:modeling | Modelling
Purpose: populate the grid from the wells per zone (interval): facies (truncated Gaussian /
indicator style with a proportion curve), porosity, permeability (optionally co-simulated with
porosity) and N/G from facies, with a live preview of one layer or section for every parameter
(transform, distribution source, vertical / lateral trend, variogram, seed, per-facies modelling,
scale-up). Run writes a grid property and records its recipe in the model chain; "Run all zones";
realisations (mean / std / p10 / p50 / p90); QC of the last run. The model strip on top shows the
chain and the headline numbers. Methods: method:modeling.
Use it for: building the property model and seeing what a parameter does.

## view:simready | Simulation model
Purpose: from the property model to a simulation-ready hand-over. Fluid contacts per region (FWL,
GOC, densities, Bo, Bg, Rs), the saturation-height function fitted on the logs (J-function family,
per rock type), grid Sw, derived properties (calculator: linear, poro-perm, kv/kh, lookup, cut...),
in-place volumes (GRV, NRV, PV, HCPV, STOIIP, GIIP) per zone and region, readiness checks
(pass / info / warn / fail) and Eclipse include / ROFF export. Methods: method:saturation,
method:simulation-ready. Use it for: contacts, Sw, volumes and the export.

## workflows | The analysis workflow, end to end
1. Data in: open a sample, a project folder, import files, or come from DataFrames (Python). Check
   the Overview for load warnings and missing curves (workflow:data-in).
2. QC: Log viewer per well, Statistics per zone and well, the data-quality filter (inclination,
   position uncertainty, weighting) and manual exclusions (workflow:qc).
3. Statistics: distributions and relations per zone / facies, cutoffs, the zone table.
4. Spatial: variograms, trends, declustering, spacing (Spatial analysis, Map).
5. Grid QC: load the grid; logs vs blocked wells vs grid properties.
6. Modelling: facies -> porosity -> permeability -> N/G per zone, with preview (Modelling).
7. Saturation: contacts and the saturation-height model, grid Sw (Simulation model).
8. Simulation-ready: derived properties, volumes, readiness checks, export.
Steps 6 - 8 form the live model chain (concept:model-chain): change a parameter upstream and the
dependants and the volumes update.

## workflow:data-in | Getting data in
Open a bundled sample (volve, drogon), a project folder (wells/ LAS-CSV-RMS, wellheads.csv,
trajectories/, tops.csv, polylines/, grid/, project.json), import loose files (classified by
content), or Python `logatlas.from_frames(logs=..., wells=..., trajectories=..., tops=...)` then
`logatlas.show(project)`; `.logatlas` columnar folders open in seconds. Zones come from picks (a
zone runs from its top to the next pick) or from a discrete zone log (set_zonation).

## workflow:qc | Data QC
Look for: wells without location or trajectory (Overview warnings), curves missing per well,
unphysical values (porosity above 0.45, negative, Sw outside 0-1), spikes, high-angle sections
dominating averages (filter_summary's highAngleShare and topWell), zone thickness outliers (zone
table), wells far from the rest. Tools: the data-quality filter (maxInclination,
maxTvdUncertainty, weighting 'tvd'), manual exclusions with a reason (saved in
logatlas.edits.json; source files never change), the marking bar's "Exclude as intervals".

## concept:filter | The global filter
The scope of every analysis: wells, zones (names; null = all samples incl. unzoned), cutoffs on
curves (min / max), discrete code lists, TVDSS / MD ranges, the data-quality limits (they travel
as cutoffs on the derived curves INCL and TVDUNC), the statistical weighting ('md' = along-hole
length a sample represents, the default; 'tvd' = vertical thickness, so laterals do not dominate;
'equal'), whether manual exclusions apply, and selections (markings made durable: keep only /
exclude). Every number in the app is computed under the filter; say which filter was in force.
JSON: {wells, zones, cutoffs:[{curve,min,max}], discrete:{CURVE:[codes]}, tvdssRange, mdRange,
weighting, applyExclusions, selections:[{mode:'keep'|'exclude', marking}]}.

## concept:marking | Marking and linked views
A marking is a transient selection INSIDE the filter that every linked view highlights without
changing a number: a value range on a histogram, a lasso on a crossplot or the map, wells,
zones, discrete codes, depth intervals. Brushes made in different places intersect; within one
place they add (Shift) or subtract (Alt). The marking bar shows the marked samples and offers Keep
only / Exclude (a filter rule), Exclude as intervals (manual exclusions) and Undo. Methods and
rules: method:linked-views.

## concept:model-chain | The live model chain
Every computed grid property keeps its recipe (the exact endpoint parameters, same seeds) and its
inputs (fingerprinted by value): facies -> porosity -> permeability -> N/G -> Sw -> derived ->
volumes. States: current, stale (with reasons), failed, never. "Update" re-runs the out-of-date
steps in order; with "Update downstream" on, every run in the views is followed by an update of
its dependants. "What-if downstream" runs an edited step and its dependants on temporary copies
before anything is stored. Recipes are saved in logatlas.workflow.json; computed properties are
not saved, "Rebuild model" regenerates them. Details: method:model-chain.

## concept:horizontal-wells | Horizontal wells and position uncertainty
Every well carries derived curves INCL (inclination from vertical, degrees) and TVDUNC (indicative
1-sigma vertical position uncertainty, m). High-angle and horizontal sections can carry most of
the along-hole weight of a pooled statistic; use weighting 'tvd' or a maximum inclination, and say
so. Path types: vertical, deviated, high-angle, horizontal.

## glossary | Glossary
GRV gross rock volume; NRV net rock volume (GRV x N/G); PV pore volume; HCPV hydrocarbon pore
volume; STOIIP stock-tank oil initially in place (HCPV oil / Bo); GIIP gas initially in place; FWL
free-water level; OWC / GOC oil-water / gas-oil contact; Bo, Bg formation volume factors; Rs
solution gas-oil ratio; N/G net-to-gross; Sw water saturation; Swirr irreducible water
saturation; J-function (Leverett) J = Pc / (sigma cos theta) * sqrt(k / phi); SHF saturation-height
function; PHIT / PHIE total / effective porosity; KLOGH horizontal log permeability (mD); VSH shale
volume; blocked well = log upscaled into the grid cells it penetrates; simbox = a zone's grid
interval in its own stratigraphic coordinates; declustering = weights that undo the clustering of
wells; GRFS Gaussian random function simulation; SGS sequential Gaussian simulation; variogram
range = distance beyond which values are uncorrelated; nugget = short-scale variance; realisation
= one equally probable model; P10 / P50 / P90 = percentiles (P10 low, P90 high, the app's
convention: p10 is the 10th percentile).

## assistant | What the assistant is and may do
An optional assistant in a panel. It sees only what its tools return (compact summaries, never
bulk log samples), and the app context the panel sends with each message (view, filter, marking,
selection). It reads freely; it drives the view (navigate, filter, marking, plots) without asking
but visibly and undoably; every change of the project or its model, every long computation and
every file written outside the app's own folder waits for the user's approval in the panel. It has
no shell, no file access and runs no code. Reports it drafts go to the app's own folder; the user
saves them elsewhere.
