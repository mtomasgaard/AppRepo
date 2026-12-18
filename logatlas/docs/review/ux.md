# UX review: LogAtlas, driven through the real UI

Reviewer: UI/UX (independent), 2026-11-26. Build: `f5adbb6` (UI bundle rebuilt from the worktree).
Method: the real bundle in headless Chromium through `tests/e2e/harness.mjs`, real clicks, drags,
keys and hover; the test hook only to open a sample, set the viewport / theme and wait for idle.
Screenshots and driver scripts: `$S/ux/` with
`S=/tmp/claude-0/-home-user-AppRepo/ab4da0a4-63c8-5c3e-896f-1a2a85463057/scratchpad`
(screenshots in `$S/ux/shots/`). Data: a scratch copy of `data/` (`LOGATLAS_DATA=$S/ux/data`),
saved model recipes moved aside so the first contact is a first contact.

All paths below such as `G08-volumes.png` are in `$S/ux/shots/`. Viewport 1480x940 light unless
the finding says otherwise. No console errors and no failed API calls occurred in the session.

## 1. Verdict

The QC-and-statistics half of the work (overview, log viewer, data-quality filter, statistics,
spatial analysis, Grid QC) can be done fluently: views settle in 0.2-1.4 s, n is everywhere, and
the honesty of the warnings is exceptional. The modelling half looks live but is not wired the way
it looks, and the linked views lose the map behind their own overlays on any real window size.
**Most in the way:** (1) the Simulation model defaults to the imported PHIT / FACIES and N/G = 1,
so editing the porosity model moves φ +37 % and STOIIP -0.1 % while the strip shows a green
chain (UX-01); (2) the map with the plot dock: legend, warning banner and a missing re-fit hide
the lateral the marking is about, worst at 1100x700 (UX-02, UX-06); (3) one colour means two
things - facies, comparison series and curves reuse the zone hues on the same screen (UX-03).
**Works best:** the data-quality filter for horizontal wells (exclusion by shift-drag, ≤ 60°,
weighting, dominance warning, everything demoted not hidden); the marking bar and the log
viewer's bands; the model chain's stale / updating / what-if states and Grid QC.

| Severity | Count |
|---|---|
| blocker | 1 |
| major | 12 |
| minor | 19 |
| polish | 6 |

## 2. Findings (most severe first)

### UX-01 · blocker · Simulation model uses the imported properties, not the model just built
* Where: Simulation model, steps 3 and 5 - `frontend/src/views/simready/store.svelte.ts:249`
  (`gridPorosity = s.defaults.grid.porosity`), `StepVolumes.svelte:29` ("defaults: grid porosity"),
  backend `default_grid_properties` (`logatlas/api/endpoints_saturation.py:237`); strip
  `frontend/src/lib/workflow/ModelStrip.svelte`.
* Repro: Drogon, load grid, Modelling: run facies, porosity, permeability in all three zones, Write
  N/G. Simulation model: Save model (SHF), Grid saturation > Apply, Volumes.
* What happens: Grid inputs default to Porosity `PHIT` (imported), Permeability `KLOGH_model`,
  Rock type `FACIES` (imported); Volumes to Porosity `PHIT`, N/G "none (= 1)" (`G07-gridsat.png`,
  `G08-volumes.png`). The strip shows Facies › Porosity › Perm › N/G › Sw › Volumes, all green.
  Back in Modelling, Valysar porosity target Normal 0.25 / 0.05 and major range 3000 m, Run:
  φ Valysar 0.171 -> 0.234 (+37 %), the chain re-runs KLOGH_model, SW_SHF, volumes (9.8 s) and
  reports PV 83.23 -> 83.23, STOIIP 32.79 -> 32.77 (-0.1 %) (`G12-after-run.png`); what-if with
  mean 0.15: φ -34 %, STOIIP +0.0 % (`G13-whatif.png`).
* Why it matters: the user's stated goal is "edit porosity, see volumes change". With the
  defaults a user accepts, the chain looks live and tells them porosity hardly matters.
* Change: when the model chain has a step for a role (porosity, permeability, rock type, N/G),
  default the Grid saturation and Volume inputs to that property, and show in the strip which
  property each downstream step reads ("Volumes ← PHIT (imported)" in amber when it is not the
  chain's).

### UX-02 · major · Map with the plot dock: the map is covered by its own legend and warning
* Where: Map - `views/map/MapCanvas.svelte` (fit / frame), `MapView.svelte`, `Warnings.svelte`.
* Repro: Drogon, Map, *Plots*, drag the PHIT tail in the docked histogram.
* What happens: the canvas shrinks to 660x536 and is not re-fitted: 55_33-A-5 under the
  3-4-line kriging warning, 55_33-3 and the A-4 lateral (the well whose marked stretches matter)
  under the legend box (`E02-brush-tail-map.png`). *Fit* puts A-4 under the legend again
  (`E03-brush-map-fit.png`); only a manual pan shows it (`E05-brush-map-A4-panned.png`). The
  same warning text is repeated in the results panel.
* Why: "brush, see it on the map" is the core linked-view gesture; the answer is hidden.
* Change: fit to the canvas minus the legend and banner rectangles and re-fit whenever the canvas
  size changes (dock open / resize) unless the user has panned; reduce the canvas warning to a
  one-line chip ("assumed variogram - details") whose text lives in the results panel only.

### UX-03 · major · The zone hues are reused for facies, comparison series and curves
* Where: `frontend/src/lib/charts/colors.ts:166` (`codeColor` = `categorical(index)`), Grid QC
  `views/gridqc/DistributionChart.svelte` / `SummaryTable.svelte` (Logs / Blocked / Grid),
  Modelling `views/modeling/QcStrip.svelte` / `FractionBars.svelte` (Wells / Target / Model),
  log viewer NET track.
* Repro: Drogon Log viewer (`B01-logs-default.png`): zone track Valysar blue / Therys orange /
  Volon teal next to the facies track Floodplain blue / Channel orange / Crevasse teal. Statistics
  > Group by FACIES (`C03-group-by-facies.png`). Grid QC: Logs blue / Blocked orange / Grid green
  beside a crossplot coloured Valysar blue / Therys orange / Volon green (`F02-grid-loading.png`).
  Modelling Fractions: series bars orange / gray / teal labelled with facies swatches
  (`G01-modelling-initial.png`). Volve: GR green beside Skagerrak green, NET Non-net blue / Net
  orange beside Draupne blue / Heather orange (`V04-volve-logs.png`).
* Why: "same colour = same thing" is broken exactly where zones and facies are read together.
* Change: give discrete codes their own palette (a second categorical set or the slots from the
  end of the order, never those taken by the visible zones), and draw comparison series
  (logs / blocked / grid; wells / target / model) in ink / gray / dash styles, not categorical hues.

### UX-04 · major · Map and Spatial analysis do not share curve, zone or variogram
* Where: `views/map/mapState.svelte.ts`, `views/map/ControlPanel.svelte` (Variogram Auto-fit /
  Manual), `views/spatial/*`.
* Repro: Spatial analysis: PHIT / Valysar shows a fitted horizontal variogram (gaussian, range
  3,237 m, `D01-spatial-default.png`); Map for the same PHIT / Valysar says "no variogram could be
  fitted: the map uses an ASSUMED model ... range 3198 m" (`A04-map-default.png`). Set Spatial to
  SW / Volon, go to Map: still Mean PHIT / Valysar. Map > Variogram > Manual: four fields, no link.
* Why: task D (variogram -> kriged map with its uncertainty) needs both on one model; today the
  map's std comes from a model the app itself calls uncalibrated, while the fitted one is a view away.
* Change: add "Use the Spatial analysis model" to the Map's Manual variogram (Modelling already
  has exactly this: "Spatial analysis fitted a gaussian model ... Use the fitted model",
  `G14-manual-stale.png`), and let Map and Spatial analysis share curve + zone.

### UX-05 · major · The docked distribution cannot compare a small marked subset with the rest
* Where: `frontend/src/lib/link/DistributionPanel.svelte`, `lib/plots/Histogram.svelte`.
* Repro: Drogon Map, *Plots*, Shift-lasso four vertical wells on the map (`E09-map-lasso.png`).
* What happens: 1,180 marked samples of 10,802 are slivers at the foot of bars dominated by the
  A-4 lateral (along-hole weighting); the crossplot cluster (181 samples) is invisible in the
  histogram (`E10-crossplot-lasso-and-map.png`). In dark theme the washed bars nearly vanish
  (`T01-dark-map-dock-brush.png`).
* Why: "these wells against all the others" is what the lasso is for.
* Change: a "Marked vs rest" mode that normalises each to 100 % (two outlines or side-by-side
  bars), switched on automatically when the marked share is under ~20 %.

### UX-06 · major · At 1100x700 there is no workable dock size; the dock height ignores the window
* Where: `frontend/src/lib/link/dock.svelte.ts`, `PlotDock.svelte`, `PlotPanels.svelte`.
* Repro: drag the dock taller at 1480x940, resize to 1100x700 (Map): map 200 px high, all of it
  under warning + legend (`S02-map-dock-1100x700.png`); arrow the grip to its minimum: plots 130 px,
  crossplot squashed (`S03-map-dock-1100x700-small.png`). Log viewer: the plot column lies over the
  correlation toolbar and hides *Show filter* (`S04-logs-dock-1100x700.png`).
* Change: keep the dock height as a fraction of the work area clamped so the map keeps ≥ 320 px;
  at that size show one plot at a time with tabs instead of two squashed ones; double-click on the
  grip resets the height; in the Log viewer never overlay the toolbar row.

### UX-07 · major · The model strip compares unlike numbers ("from")
* Where: `frontend/src/lib/workflow/ModelStrip.svelte` (headline vs `previous`).
* Repro: Drogon Modelling > Porosity, run Valysar, Therys, then Volon for the first time.
* What happens: "φ Volon 0.184 from 0.175 +0.010" - Volon had no previous value; 0.175 is the
  mean over Valysar + Therys. After all zones: "φ 0.178 from 0.175 +0.003" (3 zones vs 2)
  (`G03-porosity-run.png`, `G05-simready-initial.png`).
* Why: the strip exists to show what a change did; it shows a change that did not happen.
* Change: compare per zone and only when the previous headline has that zone (and the same
  zone set for the total); otherwise show "first run".

### UX-08 · major · Statistics has a second, invisible weighting switch
* Where: `views/statistics/StatisticsView.svelte` / `shared.svelte.ts` ("Weighted by ... thickness").
* Repro: Data quality > Vertical thickness; Statistics: toggle "Weighted by TVD thickness" off.
* What happens: every card says "per sample (unweighted)"; the filter bar still says *Vertical
  weighting*; Map, Spatial, Grid QC stay weighted. Back in Statistics the switch keeps its state.
* Change: make the switch set the global `filter.weighting` (it then shows in the filter bar), or
  remove it.

### UX-09 · major · The per-well, per-zone table clips its numbers
* Where: `views/statistics/ZoneTableCard.svelte` (DataTable).
* Repro: Statistics, scroll to *Zones per well* at 1480x940 (`C02-zones-per-well.png`).
* What happens: table 1296 px in a 1190 px card; KLOGH mean is cut mid-number ("599.", "1,01"),
  SW mean off screen; the empty *No thickness* column takes ~300 px.
* Why: this is the "porosity per well per zone" table of task A.
* Change: hide columns that are empty for every row, give numeric columns a fixed min width and
  let *Note*-type columns wrap.

### UX-10 · major · The declared grid is not loaded, under three names, and a saved model is hidden
* Where: `views/map/ControlPanel.svelte` ("Load 3D grid"), `views/view3d` ("Load declared grid"),
  `views/gridqc/GridLoadPanel.svelte` / `views/modeling/NoGrid.svelte` ("Load the project's
  grid"); project open in `lib/state/project.svelte.ts`.
* Repro: open Drogon; Map / 3D / Grid QC / Modelling each ask. Reopen a project with a saved
  6-step model: Modelling shows only "A grid is needed" (`G16-reopen.png`); *Rebuild model*
  appears after loading (`G17-...`), and took 16 s (docs: ~5 s).
* Change: load the manifest's grid in the background on open (3.6-3.8 s here) with a progress
  chip in the shell; one name for the action; on the no-grid page say "a saved model with 6
  steps will be rebuilt after the grid loads".

### UX-11 · major · Volve opens framed on all 33 wellbores
* Where: `views/map/MapCanvas.svelte` (initial fit).
* Repro: Volve, Map (`V02-volve-map.png`): the 7 logged wells and the kriged surface are a
  ~50x50 px cluster in a 14 x 9 km frame of picks-only wells.
* Change: fit initially to the wells with a value in the selected zone (and the surface), with
  *Fit to data* cycling to "all wells".

### UX-12 · major · Missing side-by-side: a well's logs next to the map (and a map inset for the correlation)
* Where: shell / `views/logs`, `views/map`.
* Repro: on the Map, a click focuses a well and the tooltip is rich, but seeing its logs means a
  view switch; the correlation panel picks "first 8 of 9" wells in project order with no map to
  choose them (`B06-correlation.png`).
* Why: "does this well's log explain its map value?" and "where are these wells?" are the
  questions of tasks A, B and E; Petrel / RMS users expect a well section drawn from the map.
* Change: a "Log" panel in the plot dock that shows the focus well's tracks (the dock already
  hosts plots), and a small locator map in the correlation header where wells are picked by
  clicking.

### UX-13 · major · Building the model takes 15 clicks and 8 zone switches
* Where: `views/modeling/RunMenu.svelte`, `Workspace.svelte`.
* Repro: facies, porosity, permeability each need zone select + *Run <zone>* x3.
* Change: "Run all zones" (same parameters, one undoable step per zone) in the run menu.

### UX-14 · minor · Escape does not clear a brush or marking
* Where: `frontend/src/lib/link/MarkingBar.svelte:55` (Escape only closes menus).
* Repro: brush the docked histogram, press Escape: the marking stays.
* Change: Escape clears the live brush first, then the marking (Undo stays for the rest).

### UX-15 · minor · The exclude dialog does not show the interval it will exclude
* Where: `views/logs/ExclusionForm.svelte`, `SingleWell.svelte`.
* Repro: A-4, Shift-drag 3087-3168 m: only the cursor line is drawn (`B03-shift-drag-exclude.png`).
* Change: draw the pending interval as a hatched band while the dialog is open, following the
  MD fields.

### UX-16 · minor · The inclination limit is reported as "cutoffs" and well counts ignore the filter
* Where: map well notes (`views/map/WellValuesCard.svelte`), statistics subtitles
  (`views/statistics/shared.svelte.ts`).
* Repro: Data quality ≤ 60°: A-4 row "no PHIT samples in the zone passing the cutoffs" while
  *Cutoffs: None* (`B08-map-after-filter.png`); Statistics subtitles "9 logged wells" with 8
  contributing (0 with PHIT ≥ 0.9, `H04-empty-stats.png`).
* Change: name the rule that removed the samples ("steeper than 60°"); count wells that
  contribute.

### UX-17 · minor · Sample counts do not reconcile on one screen
* Repro: A-4: list / Overview 8,963, header "n = 9,129 samples in view range"; Grid QC "Blocking
  located 10,805 of 13,624 filtered samples" with 10,802 in the filter bar (`F02-...`).
* Change: say what each count covers ("9,129 incl. 166 outside the zones"); Grid QC should count
  in the filter bar's units.

### UX-18 · minor · The filter bar changes height and the view jumps
* Where: `frontend/src/lib/ui/FilterBar.svelte`.
* Repro: Drogon, a weighting or ≤ 60° change makes the dominance warning appear / disappear: the
  bar goes from two rows to one and the content moves 22 px (`B02-...`, `B07-...`).
* Change: reserve the second row (or put the warning in the summary row).

### UX-19 · minor · Data quality popover is taller than the window
* Where: `frontend/src/lib/ui/QualityFilter.svelte`.
* Repro: 1480x940, open Data quality: exclusions list and *Done* below the fold
  (`A07-dataquality-dropdown.png`, `B07-...`).
* Change: cap the popover at the viewport and scroll its body; keep *Done* sticky.

### UX-20 · minor · Log viewer tracks lose space and labels at 1480 px
* Where: `views/logs/SingleWell.svelte`, `TrackHeader.svelte`, `draw.ts`.
* Repro: Drogon with plots beside: KLOGH / RHOB / FACIES behind a horizontal scroll, well name
  "55_33-..." (`E08-...`); Volve without plots: headers "IN... d.", "KLO... m..", "RD... oh...",
  pick labels cut at the right edge, export icon alone on a wrapped row (`V04-...`, `V05-...`).
* Change: right-align pick labels inside the last track, abbreviate units not names, and let the
  toolbar wrap as one group.

### UX-21 · minor · 3D view frames the data loosely and labels float
* Where: `views/view3d/View3dView.svelte`, `builders.ts`.
* Repro: Drogon 3D with the marking, *Fit* (`E07-brush-3d-fit.png`): the wells fill ~40 % of the
  frame, labels sit at the top of the drawn context path far above the logged part.
* Change: fit to the logged / zone part when *Paths drawn* is "Context"; anchor labels at the
  top of the zone part.

### UX-22 · minor · Simulation model header stack
* Where: `views/simready/SimreadyView.svelte`, `SummaryStrip.svelte`, `ModelStrip.svelte`.
* Repro: 1100x700, Simulation model: filter bar + model strip + report line + sim strip -> content
  starts at y = 230 (`S07-...`); stat tiles truncate ("v/v over 9,766 calibrating sa..."), the
  contacts table cuts the Rs column (`G05-...`).
* Change: merge the two strips into one row, put the report line in a popover on the strip.

### UX-23 · minor · Developer words in the UI
* Repro: "Changed since the stored run ... transform.distribution.source: declustered → normal ·
  transform.outputRange.min" (`G09-...`); contacts help "made (simready_derive 'regions')".
* Change: use the field labels ("Target distribution: declustered → normal").

### UX-24 · minor · No input validation for output range; wrong error cause
* Where: `views/modeling/ParamGroups.svelte`.
* Repro: Porosity > Output range min = 3000 (v/v): accepted; preview fails with "The data have no
  variability; give the distribution a standard deviation" (`G09-porosity-edited.png`).
* Change: validate against the curve's physical range; report the parameter that is wrong.

### UX-25 · minor · Simulation model without a grid: wrong step states
* Where: `views/simready/Stepper.svelte`, `store.svelte.ts`.
* Repro: project without grid, Simulation model: *Contacts & fluids* green check with "no FWL";
  *Saturation height* "fitting…" with nothing in flight, indefinitely (`H02-nogrid-simready.png`).
* Change: step 1 "needs an FWL" (not done); step 2 "needs an FWL".

### UX-26 · minor · Own data without locations: degenerate map, no fix hints
* Where: `views/map/MapCanvas.svelte`, `views/map/WellValuesCard.svelte`, load warnings in
  `views/overview/OverviewView.svelte`, `ProjectChooser.svelte`.
* Repro: folder with 2 LAS + tops, no wellheads: map axes "−0 m / 0 m / 1 m", one well in a corner,
  the other missing, note "high-angle crossing (–° apparent inclination)" (`I04-own-map.png`);
  warnings say "no wellhead location found" without saying what to add (`I03-...`); in the path-
  only chooser nothing is said about formats.
* Change: on the map, "2 wells have no location - add wellheads.csv (well, x, y, kb)"; every load
  warning ends with its fix; show the format line and a link to the conventions under the path
  field always.

### UX-27 · minor · *Keep only* chip does not say what was kept
* Where: `frontend/src/lib/link/SelectionChips.svelte`.
* Repro: lasso on map + crossplot, Keep only: chip "Only map area · area on KLOGH × PHIT"
  (`E11-after-keep-only.png`).
* Change: name it ("area of 4 wells on the map", "KLOGH 0.13-7.5 × PHIT 0.03-0.18") and draw the
  map polygon while the chip is hovered.

### UX-28 · minor · Empty states do not name the rule that emptied them
* Repro: Cutoffs PHIT ≥ 0.9: "No PHIT values in the current selection - widen the global filter"
  (`H04-...`).
* Change: "PHIT ≥ 0.9 removes all samples - [remove]".

### UX-29 · minor · Three zone controls on the Map
* Where: `views/map/ControlPanel.svelte`.
* Repro: filter-bar *Zones*, "Zones shown" chips, "Zone value · Zone" select, all on screen
  (`A04-...`); their meanings differ (filter / display / mapped zone).
* Change: label the select "Map zone" and put it above the chips; chips read "Filter".

### UX-30 · minor · Statistics has no zone chips in its header
* Where: `views/statistics/StatisticsView.svelte`.
* Repro: Map and Log viewer have zone chips; Statistics only in *Zones per well*.
* Change: the same `ZoneChips` in the header row.

### UX-31 · minor · Dock grip has no reset and coarse keyboard steps
* Repro: double-click / Home / End on the grip do nothing; ArrowDown moves 24 px.
* Change: double-click resets; Home / End go to min / max.

### UX-32 · minor · Map is not refreshed for its zone count while the filter drops wells
* Repro: ≤ 60°: the zone select still reads "Valysar · 9 wells" with 8 contributing (`B08-...`).
* Change: "8 of 9 wells".

### UX-33 · polish · Contour labels read like well values; well labels overlap
* Repro: Drogon map: white tags 0.26 / 0.24 / 0.22 stacked in a column under 55_33-A-1; 55_33-1
  and 55_33-A-1 labels overlap (`A05-map-hover-A1.png`).
* Change: thinner, borderless contour labels along the line; label collision avoidance.

### UX-34 · polish · Wording and number formats
* "1 well here have"; "mean phit" (lower case, `H03-...`); Volve TVDSS top "81.96" among integers;
  *Max incl.* "–" for wells "assumed vertical".

### UX-35 · polish · Volve labels
* Correlation zone labels "Hugi...", "Draup..."; white text on the pink Sleipner band.

### UX-36 · polish · Horizontal variogram label sits on a point
* "sill = variance 0.00708" overlaps the last experimental point (`D01-...`).

### UX-37 · polish · Changed-since count disagrees with the what-if
* "1 dependent step will update" while the what-if (and the update) ran 3 (`G13-...`).

### UX-38 · polish · Stale report line under an all-amber strip
* After a filter change the line still says "After update ...: re-ran KLOGH_model, SW_SHF,
  volumes" above six out-of-date chips (`G15-...`).

## 3. Walk-throughs

### A. First contact (Drogon, 1480x940, light)

* Start screen (`A01-start.png`): two sample cards, a "Project folder / Files" switch and a path
  field. 1 click on *Open sample* (Drogon) - 0.56 s - lands on the Overview, not on a working view.
* Overview (`A02-drogon-overview.png`): wells table, curve coverage, zones. The coverage matrix
  shows **INCL and TVDUNC empty (0 %) for every well**, A-4 included, although both curves exist
  and are drawn in the log viewer (`B02-logs-A4-MD.png`).
* Map: 1 click, 1.3 s to settle (`A04-map-default.png`). It opens straight onto an ordinary-kriging
  surface whose own warning says no variogram could be fitted, the std is not calibrated and the
  cross-validation r = 0.02; the same warning is shown twice (over the map and in the results
  panel). Contour labels (white tags 0.26 / 0.24 / 0.22 ... stacked in a column) read like value
  tags of wells. Three zone controls on one screen: filter-bar *Zones*, the "Zones shown" chips
  and the "Zone value - Zone" select, with different meanings.
* Porosity per well for one zone: in the Map results table (*Wells in Valysar*: mean, n, note) -
  2 clicks from opening. Per well **and** per zone in one table: Statistics > *Zones per well*,
  at the bottom of a long page (scroll). Total: 2-3 clicks plus scrolling; not hard, but nothing
  points there.
* The filter bar's dominance warning ("79.0 % from 55_33-A-4 - Weight by vertical thickness") is
  a link that changes the global weighting with one click; good, but when it disappears the bar
  drops from two rows to one and the whole view jumps 22 px.

### B. Data QC (Drogon)

* Log viewer follows the focus well from the map (A-1 clicked on the map is shown). Good.
* A-4 (horizontal): Geometry switches on and an INCL track is added automatically; the header says
  "max incl. 89.5°"; quick action "Exclude section steeper than 60°". Good.
* Shift-drag over the tracks opens *Exclude interval* (MD from/to, scope, reason chips) -
  `B03-shift-drag-exclude.png`. **The interval being excluded is not drawn on the tracks while the
  dialog is open** (only the cursor line). Apply: 0.3 s; hatched band "Bad hole", filter-bar chip
  "1 exclusion", samples 11,342 -> 10,802, dominance 79 % -> 78 % (`B04-after-exclude.png`).
* Sample counts for A-4 do not reconcile on one screen: list and Overview 8,963; header
  "n = 9,129 samples in view range", "8,423 of 9,129 pass"; project total fell by 540.
* TVDSS axis on A-4: "high-angle well: a TVDSS axis folds the log" warning (`B05-A4-TVDSS.png`).
* Correlation: 0.47 s, first 8 of 9 wells (`B06-correlation.png`).
* Data quality popover: ≤ 60° and Vertical thickness, 0.45 s each (`B07-dq-60-vertical.png`).
  The popover is taller than the window at 940 px: its foot (exclusion list, *Done*) is cut off.
* Map after the filter (`B08-map-after-filter.png`): A-4 dashed, a "Data-quality filter" box in
  the results panel. A-4's row says "no PHIT samples in the zone passing **the cutoffs**" while
  the filter bar says *Cutoffs: None* - the inclination limit leaks out under the wrong name.
* Statistics subtitles say "9 logged wells · inclination ≤ 60°" while only 8 wells contribute.

### C. Zone statistics (Drogon)

* Statistics: 0.9 s; raincloud, distribution (panels / overlay, histogram / CDF), summary table,
  crossplot, correlation matrix, *Zones per well* (`C01-stats-default.png`, `C01-stats-full.png`).
  Group by Zone / Well / FACIES: 0.5 s (`C03-group-by-facies.png`).
* **Facies codes are drawn in the zone hues**: Floodplain = Valysar blue, Channel = Therys orange,
  Crevasse = Volon teal (Statistics grouped by FACIES, log-viewer facies track next to the zone
  track `B01-logs-default.png`, crossplot coloured by FACIES).
* **Statistics has its own "Weighted by TVD thickness" switch.** Turning it off makes every card
  "per sample (unweighted)" while the filter bar still says *Vertical weighting* and every other
  view stays weighted - two weighting controls, one of them invisible outside Statistics.
* *Zones per well* (the per-well, per-zone answer of task A) is wider than its card at 1480 px
  (scrollWidth 1296 vs 1190): KLOGH mean is cut mid-number ("599.", "1,01") and SW mean is off
  screen; the empty *No thickness* column takes ~300 px (`C02-zones-per-well.png`).
* Table twin (raincloud) and CSV export work; export reports "Saved /root/statistics-PHIT.csv"
  next to the button (no dialog in the harness - in the desktop a save dialog).
* Correlation matrix: click a cell -> crossplot switches to that pair (0.23 s). Good.
* Zone chips: only in *Zones per well*; the Statistics header row has none (the map and the log
  viewer have them) - zone filtering inside this view means the filter-bar dropdown.

### D. Spatial analysis (Drogon)

* 1.4 s to open; *Modelling parameters* strip (vertical / horizontal range, nugget, anisotropy,
  Copy, CSV), vertical and horizontal variograms with editable models, honest warnings
  (`D01-spatial-default.png`). Trends 0.5 s (`D02-spatial-trends.png`), Data configuration 0.4 s.
* The headline "Vertical range 26.09 m" is beyond the last lag (8.85 m) - the card says so in a
  footnote and "no sill" in small print; the strip shows it as a plain number.
* **Spatial analysis and the Map do not share curve or zone, nor the variogram.** Spatial set to
  SW / Volon -> Map still shows Mean PHIT / Valysar; back in Spatial it is SW / Volon again. The
  Map's kriging fits (or assumes) its own variogram on 9 zone means and says "no variogram could
  be fitted: ASSUMED model" while Spatial analysis has a fitted horizontal variogram for the very
  same PHIT / Valysar (gaussian, range 3,237 m). *Manual* in the Map offers type / nugget / sill /
  range fields with no "use the Spatial analysis model".
* Kriging std map (`D04-map-kriging-std.png`): the legend box covers the lower-right part of
  the surface and half of the 55_33-3 label.

### E. Linked exploration (Drogon, Map + dock)

* *Plots* opens the dock in 0.35 s (`E01-dock-open.png`). The map canvas drops to 660 x 536 and
  **is not re-fitted**: 55_33-A-5 sits under the kriging warning, 55_33-3 and the A-4 lateral
  under the legend box. *Fit* (button or double-click) does not help - the fitted frame still
  puts A-4 under the legend (`E03-brush-map-fit.png`, `E04-brush-map-A4-zoom.png`).
* Brushing the PHIT tail in the docked histogram: 0.67 s from pointer-down to settled marking,
  "PHIT ≥ 0.251 · 3,613 samples in 9 wells marked · 542 m of hole" (`E02-brush-tail-map.png`).
  Rings on vertical wells, casings along the lateral - **once panned out from under the legend**
  the lateral reads well (`E05-brush-map-A4-panned.png`).
* The kriging warning banner (3-4 lines) stays over the top of the map, repeating the results
  panel; only when the dock is dragged taller does it fold to one line (`E14-...`).
* 3D (1.0 s): the marking is kept; but the scene fills ~40 % of its frame even after *Fit* and
  the marked collars on 9 short sticks cannot be read at this size (`E06-brush-3d.png`,
  `E07-brush-3d-fit.png`). Well labels float at the top of the drawn context path, far above the
  logged part, so stick-to-label is ambiguous.
* Log viewer (dock beside it): bands, flags, per-well marked counts in the list - excellent
  (`E08-brush-logs-dock-right.png`). At 1480 px the tracks lose KLOGH / RHOB / FACIES to a
  horizontal scroll (tracks 824 px in 604 px) and the well name is truncated ("55_33-...").
* Map Shift-lasso around 4 wells: 1.0 s, chip "map area" (`E09-map-lasso.png`). **The docked
  histogram cannot show the comparison the lasso is for**: 1,180 marked samples of 10,802 are
  slivers at the foot of bars scaled by the A-4 lateral (along-hole weight). There is no
  "marked vs rest, each normalised" mode.
* Crossplot lasso of the low-perm cluster intersects with the map area: 0.7 s, two chips, 181
  samples in 3 wells (`E10-crossplot-lasso-and-map.png`). Rule and feedback are clear.
* Marking bar: Invert 0.25 s, Keep only 1.65 s (map, kriging and dock recompute on 181 samples
  in 3 wells, `E11-after-keep-only.png`), Undo 0.4 s, Exclude > Exclude as intervals (dialog
  "11 intervals in 3 wells, 27 m of hole", `E13-...`) 1.6 s, Undo 1.8 s, Clear 0.2 s. All work.
  The filter chip after Keep only reads "Only map area · area on KLOGH × PHIT": nothing tells a
  user later which area.
* **Escape does not clear a brush / marking** (only menus).
* Dock grip: drag and arrow keys both resize (separator role, focusable). Three panels at
  1480 px: the depth plot's selects truncate to "P...", "By..." (`E14-dock-three-panels-taller.png`).
* Displays the questions need side by side, and whether the app allows them:
  | Question | Pair | Possible? |
  |---|---|---|
  | where is the high-porosity tail? | histogram + map / 3D / logs | yes (dock) |
  | which wells / depths make this crossplot cluster? | crossplot + map + logs | yes, one at a time |
  | does this well's log explain its map value? | map + log of the clicked well | **no** - view switch |
  | is the kriged map consistent with the variogram? | variogram + map | **no** - separate views, separate models |
  | where is this well in the field while correlating? | correlation + map inset | **no** |
  | does the model honour the marked wells? | Grid QC / Modelling + marking | no (by design, documented) |

### F. Grid QC (Drogon)

* Before a grid is loaded every grid view asks for it, under three names: Map "Load 3D grid",
  3D view "Load declared grid", Grid QC "Load the project's grid" (`F01-gridqc-initial.png`).
  The project declares the grid in its manifest; nothing loads it by itself. Load: 3.6 s.
* Grid QC itself is strong (`F02-grid-loading.png` = loaded state, `F04-gridqc-bottom.png`):
  logs / blocked / grid histograms with the two deltas named (upscaling, modelling), blocked-vs-
  grid crossplot, statistics by zone with shaded deltas, vertical profiles per zone, blocked wells
  table, layer preview.
* **Series colours collide with zone colours on the same screen**: Logs = blue, Blocked = orange,
  Grid = green in the histogram and the zone table, while the crossplot next to it colours
  Valysar blue, Therys orange, Volon green. The focus well's black points have no legend entry.
* "Blocking located 10,805 of 13,624 filtered samples" - 13,624 is more than the 11,342 samples
  the project has (filter bar: 10,802); a reader cannot reconcile it.

### G. Model chain (Drogon)

Clicks to a first model: facies 3 zones (select zone + Run, x3), porosity x3, permeability x3,
N/G 1, then Simulation model: Save SHF, Apply Sw, Volumes - **15 clicks + 8 zone switches**;
there is no "run all zones". Times: facies 0.7-1.3 s per zone, porosity ~1.0 s, permeability
2.0-2.6 s, N/G 0.9 s, Sw apply 2.6 s, volumes immediate.

* **The default inputs of the simulation model ignore the model just built.** Grid saturation
  opens with Porosity = `PHIT` (the imported grid property), Permeability = `KLOGH_model`, Rock
  type = `FACIES` (imported); Volumes with Porosity = `PHIT`, N/G = "none (= 1)" although
  `NTG_model` was just written (`G07-gridsat.png`, `G08-volumes.png`). The model strip still draws
  Facies › Porosity › Perm › N/G › Sw › Volumes all green.
* Consequence, measured: changing the Valysar porosity model (target Normal 0.25 / 0.05, major
  range 1700 -> 3000 m) and running it moved φ Valysar **0.171 -> 0.234 (+37 %)**; the chain
  re-ran KLOGH_model, SW_SHF, volumes in 9.8 s and reported **PV unchanged (83.23 Mrm³), STOIIP
  32.79 -> 32.77 (-0.1 %)** (`G12-after-run.png`). The live chain the user asked for ("edit
  porosity, see volumes change") looks live and is not, with defaults a user will accept.
* The update itself is well signalled: chips turn to spinners, numbers tagged "updating", a
  progress line "step 1 of 3 · KLOGH_model…" (`G11-run-during.png`); KLOGH took 8.2 s here.
* Strip numbers compare unlike things: after the first porosity run of Volon the strip said
  "φ Volon 0.184 from 0.175 +0.010" - 0.175 was the mean over Valysar + Therys (Volon had no
  previous value); after all zones "φ 0.178 from 0.175 +0.003" (3 zones vs 2).
* "Changed since the stored run" lists internal parameter paths
  (`transform.distribution.source: declustered → normal · transform.outputRange.min: – → 3000`).
* Output range accepts 3000 for a porosity in v/v without a word; the preview then fails with
  "The data have no variability; give the distribution a standard deviation" - wrong cause
  (`G09-porosity-edited.png`). Clearing a number field needs select-all + Backspace + Enter.
* Two status strips stacked in Simulation model (MODEL strip + "FWL ... Leverett J ... Sw RMSE")
  plus the filter bar: ~150 px of header before content; stat tiles truncate their detail line
  ("v/v over 9,766 calibrating sa...") and the contacts table cuts the Rs column (`G05-...`).
* The contacts help box tells the user to run "simready_derive 'regions'" - an endpoint name.
* What-if downstream (porosity target mean 0.25 -> 0.15): 10.9 s, result "what-if · not stored:
  PHIT_model 0.234 → 0.154 · KLOGH_model 434.4 → 417 · SW_SHF 0.912 → 0.912 · STOIIP 32.77 →
  32.78 MSm³ (+0.0 %)" (`G13-whatif.png`) - clearly labelled, and it shows the same disconnect:
  porosity -34 %, STOIIP +0.0 %. The "Changed since" line above it says "1 dependent step will
  update" while the what-if ran 3.
* Update downstream off -> Run: Perm / Sw / Volumes chips amber, numbers tagged "out of date",
  button "Update 3 steps", reasons on hover ("PHIT_model changed (porosity was re-run)")
  (`G14-manual-stale.png`). Update 3 steps: 10.4 s. Clear and honest.
* Modelling offers "Spatial analysis fitted a gaussian model for PHIT: range 3,237 m ... Use the
  fitted model" in the variogram section - the link the Map lacks (see D).
* Data quality ≤ 60° with Update downstream on: all six steps go out of date with the reason
  "the data filter changed (no filter -> INCL <= 60)", "Update 6 steps" offered, no automatic run
  (as documented) (`G15-filter-change-stale.png`). The line under the strip still reports the
  previous round ("After update of the out-of-date steps: re-ran ...") above six amber chips.
* Reopen (Overview > Switch project > Open sample, 0.4 s): Modelling shows only "A grid is
  needed - Load the project's grid" (`G16-reopen.png`); nothing says a saved 6-step model is
  waiting. After loading (3.8 s) the strip offers *Rebuild model* with a clear sentence
  (`G17-after-reload-grid.png`); Rebuild took **16.0 s** (docs: about 5 s) and reported volumes
  "up to date without a re-run (its inputs came back identical)".

### H. Edges

* **No grid** (copy of Drogon without the grid, opened by typing its path + Enter, 0.4 s):
  Grid QC / Modelling show a clear "load a grid" page; Simulation model opens on *Volumes* (the
  step left open in the previous project) with a good empty state "Volumes needs the 3D grid -
  Open Grid QC" (`H02-nogrid-simready.png`). But step 1 *Contacts & fluids* carries a **green
  check with "no FWL"**, and step 2 says **"fitting…" forever** (no call in flight; nothing can be
  fitted without an FWL).
* **Filter that leaves nothing** (Cutoffs PHIT ≥ 0.9): every card says "No PHIT values in the
  current selection - widen the global filter" (`H04-empty-stats.png`), the map "No well has a value
  for mean phit" (lower-case curve name) with an n = 0 table (`H03-empty-map.png`). Good, but none
  of them names the rule that removed everything, and the Statistics subtitles still say
  "9 logged wells".
* **Long lists** (Volve, 33 wellbores, 13 zones): the log viewer splits the list into "With logs ·
  7" and "Picks only · 26" with type badges (DEV / HA / HZ) - good (`V04-volve-logs.png`).
  A picks-only well shows zones, picks and INCL with a plain notice (`V05-...`). The zone chips
  wrap and leave "All" alone on a second line; pick labels run out of the right edge
  ("Hugin Fm. Base / Sleipner Fr"); track headers truncate ("IN... d.", "KLO... m..",
  "RD... oh...") at 1480 px; white zone labels on the pink Sleipner band are barely legible.
* **Long names**: Volve correlation zone labels truncate to "Hugi...", "Draup..." (`V06-...`).
* **Resizing** 1480x940 -> 1100x700 with the Map open re-lays out cleanly (`S01-map-1100x700.png`).
  The dock keeps its pixel height across the resize: a dock dragged tall at 1480x940 leaves the
  map **200 px** high at 1100x700, all of it under the warning and the legend
  (`S02-map-dock-1100x700.png`); at its minimum the plots are 130 px (`S03-...`). Double-click and
  Home / End on the grip do nothing (arrows work, 24 px steps); there is no "reset height".
* Errors from the engine: none occurred in this session (no console errors, no failed calls in
  the harness log). The one modelling failure shown (output min 3000) is reported in the preview
  with the wrong cause (see G).

### Viewport and theme

* 1100x700: Log viewer with plots - the plot column lies over the correlation and hides the
  *Show filter* switch ("Sho...") (`S04-logs-dock-1100x700.png`). Modelling is usable
  (`S06-...`). Simulation model: filter bar (2 rows) + model strip (2 rows + report line) +
  sim strip = content starts at y = 230 of 700 (`S07-simready-volumes-1100x700.png`).
* Dark theme (sidebar Theme > moon, one click): consistent and calm (`T01-dark-map-dock-brush.png`,
  `T02-dark-logs-marked.png`). In the docked histogram the "washed" unmarked bars are nearly
  invisible on the dark surface, so the marked share has nothing to be read against.

### I. Own data

* Chooser (`A01-start.png`, `I01-chooser-files.png`): in the harness (no native dialogs) only the
  "Project folder / Files" switch and a path field show; the one line that explains formats
  ("A project folder, or LAS / CSV / RMS well files plus a tops table") is rendered only next to
  the dialog buttons, so a path-only user is told nothing about formats or conventions
  (metres, TVDSS positive down, tops columns).
* Bad path: "The project could not be opened - Folder not found: /nonexistent/folder" (`I02-...`).
* A folder with 2 Volve LAS files, a broken LAS and a semicolon tops file with other column
  names (`Well Name;Surface;Depth`), no wellheads: opens in 0.56 s with "5 load warnings" listed
  plainly (`I03-own-folder-overview.png`) - but none says what to add to fix it (e.g. a
  `wellheads.csv` with `well, x, y, kb`). Overview says "0 × 0 km area"; *Max incl.* "–" for wells
  "assumed vertical".
* Map of that project (`I04-own-map.png`): a degenerate frame (axes "−0 m, 0 m, 1 m", scale bar
  0.2 m), one well in the corner, the other not drawn, and the well's note reads
  "high-angle crossing (–° apparent inclination)" for a well assumed vertical.

### Clicks and settle times at a glance (Drogon, 1480x940)

| Step | Clicks | Settle |
|---|---|---|
| open sample from the start screen | 1 | 0.56 s |
| Overview -> Map (first time) | 1 | 1.3 s |
| Map -> Log viewer / Statistics / Spatial / 3D / Grid QC | 1 | 0.3 / 0.9 / 1.4 / 1.0 / 0.2 s |
| exclude a stretch (Shift-drag, reason chip, Apply) | 1 drag + 2 | 0.3 s |
| data-quality ≤ 60° / weighting | 2 | 0.45 s each |
| open plots, brush the tail | 1 + 1 drag | 0.35 s + 0.67 s |
| Keep only / Undo / Exclude as intervals / Undo | 1 / 1 / 3 / 1 | 1.65 / 0.4 / 1.6 / 1.8 s |
| load the declared grid | 1 | 3.6 s |
| first model (facies, φ, k x 3 zones, N/G, SHF, Sw, volumes) | 15 + 8 zone switches | ~25 s of runs |
| porosity re-run with Update downstream | 1 | 1.2 s + 9.8 s chain |
| What-if downstream | 1 | 10.9 s |
| Rebuild model after reopen | 2 (load grid, rebuild) | 3.8 s + 16.0 s |

## 4. Bugs (wrong on screen, each with a repro)

| ID | Bug | Repro | Finding |
|---|---|---|---|
| B-01 | Model strip "from" compares a zone mean with an all-zone mean of a partial previous run | Modelling > Porosity, run Valysar, Therys, then Volon: "φ Volon 0.184 from 0.175" | UX-07 |
| B-02 | Overview curve coverage shows INCL and TVDUNC at 0 % for every well | open any sample, Overview (`A02-...`, `I03-...`); the curves exist (`B02-logs-A4-MD.png`) | - (`views/overview/CoverageMatrix.svelte`) |
| B-03 | "Saturation height · fitting…" forever and a green check on "Contacts · no FWL" without a grid / FWL | project without grid, Simulation model (`H02-...`) | UX-25 |
| B-04 | Wells without location: map frame "−0 m / 0 m / 1 m", one of two wells drawn, note "high-angle crossing (–° apparent inclination)" | folder with LAS + tops only, Map (`I04-...`) | UX-26 |
| B-05 | Grid QC counts 13,624 filtered samples in a project of 11,342 (10,802 after the filter) | Drogon, 1 exclusion, Grid QC (`F02-...`) | UX-17 |
| B-06 | Statistics subtitles count logged wells, not contributing wells ("9 logged wells" with 8, and with 0) | ≤ 60° or PHIT ≥ 0.9, Statistics | UX-16 |
| B-07 | Output range min 3000 accepted for porosity; error blames "no variability" | Modelling > Porosity > Output range | UX-24 |
| B-08 | "1 dependent step will update" while 3 are re-run | edit porosity, read the Changed-since line, What-if | UX-37 |
| B-09 | Map zone select keeps "9 wells" when the filter leaves 8 | ≤ 60°, Map | UX-32 |

Performance against the docs: KLOGH_model co-simulation 8.2 s in the chain (docs: 2.5-3 s);
Rebuild model 16.0 s on Drogon (docs: about 5 s). Both were signalled with progress, so they read
as slow, not broken.

## 5. Keep (do not lose these when fixing)

* The **data-quality filter** as a whole: well-path types with counts, ≤ 45/60/75° shortcuts,
  TVDUNC limit, the three weightings with an explanation each, the filter-bar dominance warning
  with its one-click remedy, the quick action "Exclude section steeper than 60°" on a lateral.
* **Shift-drag to exclude** with reason chips, the hatched band with its reason, and the
  "Excluded" list under the tracks; removed data demoted (dashed on the map, hatched in logs).
* **Honest numbers**: n on every card, "assumed variogram / not calibrated / r = 0.02" on the map,
  "fitted range ran into its upper limit", "1 well without a low-angle top-to-base crossing left
  out", the picks-only notice in the log viewer.
* The **marking bar**: chips per brush, intersect-by-default, Invert / Keep only / Exclude /
  Exclude as intervals each with Undo, counts "3,613 samples in 9 wells · 542 m of hole"; the log
  viewer's bands, flags and per-well marked counts (`E08-...`).
* The **model chain's states**: spinner chips and "updating" tags during a run, amber "out of
  date" with reasons, "Update 3 steps", what-if labelled "not stored", rebuild with "inputs came
  back identical", and *Use the fitted model* from Spatial analysis in Modelling.
* **Grid QC**'s logs -> blocked -> grid chain with the two named deltas and per-zone profiles.
* Statistics' raincloud, table twins on every chart, correlation cell -> crossplot.
* Empty and error states ("Volumes needs the 3D grid - Open Grid QC", "Folder not found").
* Dark theme and keyboard-resizable dock grip (separator role, visible focus ring).

## 6. Fix plan for one agent (value for effort, grouped by component)

1. **Simulation model inputs** (`views/simready/store.svelte.ts`, `StepVolumes.svelte`,
   `logatlas/api/endpoints_saturation.py` `default_grid_properties`, `lib/workflow/ModelStrip.svelte`):
   UX-01 defaults from the chain + "reads" hint on the strip; then B-01 / UX-07 (per-zone
   "from"), UX-38 (clear the report line when the strip goes stale), UX-37 (dependent count).
   Highest value; small code.
2. **Map frame and overlays** (`views/map/MapCanvas.svelte`, `MapView.svelte`, `Warnings.svelte`,
   `ControlPanel.svelte`): UX-02 (fit to the free rectangle, re-fit on resize, one-line warning),
   UX-11 (initial fit to wells with values), UX-04 (Use the Spatial analysis variogram - reuse the
   Modelling code path), UX-29, UX-32, UX-33, B-04 / UX-26 (no-location state).
3. **Dock** (`lib/link/dock.svelte.ts`, `PlotDock.svelte`, `PlotPanels.svelte`,
   `DistributionPanel.svelte`, `MarkingBar.svelte`, `SelectionChips.svelte`): UX-06 (fractional,
   clamped height, tabs when low, reset), UX-05 (marked-vs-rest normalisation, dark-theme washed
   contrast), UX-14 (Escape), UX-27 (chip names), UX-31.
4. **Colour** (`lib/charts/colors.ts` `codeColor`, Grid QC and Modelling QC series): UX-03. One
   palette decision, then mechanical changes; re-run the palette validator in both themes.
5. **Statistics** (`StatisticsView.svelte`, `shared.svelte.ts`, `ZoneTableCard.svelte`): UX-08
   (weighting switch -> global), UX-09 (table columns), UX-16 / B-06 (contributing wells), UX-30.
6. **Grid loading** (`lib/state/project.svelte.ts`, `GridLoadPanel.svelte`, `NoGrid.svelte`, Map and
   3D load buttons): UX-10 auto-load + one name + saved-model note.
7. **Modelling** (`RunMenu.svelte`, `ParamGroups.svelte`, Changed-since line): UX-13 run all
   zones, UX-24 validation, UX-23 wording.
8. **Small fixes**: B-02 coverage of derived curves (`CoverageMatrix.svelte`), UX-15 pending
   exclusion band, UX-17 / B-05 counts, UX-18 filter-bar height, UX-19 popover height, UX-25 step
   states, UX-28 empty-state rule names, UX-20 / UX-21 / UX-22 / UX-34-36 labels and layout.
9. **Larger, decide with the user first**: UX-12 (a focus-well log panel in the dock and a locator
   map in the correlation) - most valuable missing link, but a new panel.

Leave alone: the filter / marking split and its rules, the marking colour, the honesty of the
warnings (shorten where they sit, not what they say), the stepper structure of both modelling
views, and the per-zone run model (add "all zones", do not replace it).

## Resolution

Fixed on branch `worktree-agent-af2204341689cced5`, one commit per group of section 6 (`56041ca`
group 1 ... `1f66072` group 9), then `d4230a8` (text diet), `f0b1733` (an engine deadlock found on
the way) and `be40ac4` (docs). The user's instruction during the work - "careful not to put too
much info and text on the pages ... the visualisations is the key elements" - outranked the
wording of individual recommendations: where a finding asked for a sentence, the fix is a short
label, a chip, or an "i" with the explanation on hover (`lib/ui/Info.svelte`), and existing help
text was folded the same way (per view below). After screenshots (real clicks, drags and keys in
the harness; 1480x940 and 1100x700, dark for the screens whose colour or density changed) are in
`$S/uxfix/shots/` and `$S/uxfix/chain/`.

Tests: `pytest` 447 passed, 1 skipped; `npm run build`, `svelte-check` 0 / 0; `npm run e2e` smoke,
linked views and chain all pass; desktop window check passes.

| ID | Status | What changed, where |
|---|---|---|
| UX-01 | fixed | Grid saturation (porosity, permeability, rock type), Volumes (porosity, N/G) and the hand-over roles PORO / PERMX / NTG default to the model chain's own properties once they cover the grid (>= 95 % of active cells): `chain_properties` (`logatlas/workflow/chain.py`), `default_grid_properties` / `default_roles`. An input still on its automatic value follows a newer default; one the user set keeps it (`views/simready/store.svelte.ts`). `workflow_status` lists per Sw / volumes step what it reads (`reads`, wire type `WorkflowRead`); the strip shows it in the chip's details and tags the chip "← PHIT" in amber when the step reads an imported property while the model has its own. Regression: `test_downstream_inputs_default_to_the_models_own_properties` (box model: defaults, reads, PV and STOIIP move in proportion to porosity) and `tests/e2e/chain.mjs` (Drogon, inputs NOT chosen by hand: the defaults are the model's, the strip names what the volumes read, editing the Valysar porosity target moves φ +16.5 %, PV +2.2 %, STOIIP +1.8 %; before: φ +37 %, STOIIP -0.1 %). Why PV moves less than φ: see "missed by the review" 2. |
| UX-02 | fixed | `MapCanvas` fits into the canvas part the top bar and legend leave free (above or left of the legend, whichever is larger), follows the canvas size (dock, window) until the user pans or zooms; the notice is one chip ("assumed variogram · std not calibrated · +1", full text on click); the full warnings are under a folded *Notes (n)* in the results panel - never twice on screen. |
| UX-03 | fixed (partly disputed) | Discrete codes take the categorical slots no coloured zone holds, from the end of the order (`codeSlots` / `codeColorAt`, `lib/charts/colors.ts`), so Floodplain is no longer Valysar blue; comparison series (logs / blocked / grid in Grid QC; wells / target / model and the variogram axes in Modelling) are inks (light dashed, mid gray, full ink), not hues. Palette validated (dataviz validator): the order passes in light and dark; the zone + code subsets used together pass adjacent checks; all 8 at once fail all-pairs CVD as any 8-hue set does - zone bands carry text labels, codes have a legend. Disputed: log-track curves keep the petrophysical family colours (charting rule 5), so a facies band can share a hue with a curve line (e.g. Channel / KLOGH violet); lines with named headers are not fills. |
| UX-04 | fixed | Map > Variogram has *Use Spatial analysis model* when that view has a horizontal model for the same curve and zone (type, range, anisotropy and nugget share; the sill of the zone values mapped, since zone means vary less than samples; tooltip says so); Map and Spatial analysis share curve and zone (each opens on the other's last choice). |
| UX-05 | fixed | Dock histogram: *vs rest* (marked and the rest each normalised to 100 %), on by itself under 20 % marked, a chip to override; washed bars stronger in dark theme (`lib/plots/Histogram.svelte`). |
| UX-06 | fixed | Dock height kept as a share of the window, clamped so the view keeps >= 320 px; below 230 px one plot at a time (the bar's plot names switch it); double-click resets; Log viewer overlay starts below its toolbar (`lib/link/dock.svelte.ts`, `PlotDock`, `PlotPanels`). |
| UX-07 / B-01 | fixed | "from" compares a zone with the same zone, the all-zone mean only with the same zone set; otherwise "first run" (`ModelStrip.svelte`). |
| UX-08 | fixed | Statistics' switch is now the global weighting (MD / TVD / Equal segmented, the filter bar follows); the private switch is gone. |
| UX-09 | fixed | Zones per well drops columns empty in every row, numbers compact, the Note column wraps (`DataTable` `wrap`). Fits at 1480 px. |
| UX-10 | fixed | The declared grid is read in the background on open: `grid_prefetch` (new, not state-changing, so other calls are not held back) then `grid_load` attaches it in a moment (`logatlas/api/endpoints_grid.py`, `project.loadGrid()`); "grid loading" chip in the filter bar; one name, *Load grid*, in Map / 3D / Grid QC / Modelling; Modelling says "A saved model with N steps is rebuilt after the grid loads". Without xtgeo or a declared grid nothing starts. e2e chain waits for the grid instead of clicking. Test `test_declared_grid_is_read_ahead_without_changing_the_project`. |
| UX-11 | fixed | The fit takes the wells with a value in the mapped zone (and only their zone paths); *Fit* again shows every well (Volve: the 7 logged wells fill the frame). |
| UX-12 | fixed (locator deferred) | *Log* panel in the dock (`lib/link/LogPanel.svelte`): focus well's zone track and the automatic tracks that fit, marking bands with flags, exclusions hatched, filter veil, via the log viewer's `drawSingle`; follows the well clicked on the map / in 3D; opens it in the Log viewer. Deferred: the locator map in the correlation header (not cheap: a second map renderer in a header; the Log panel answers the higher-rated question). |
| UX-13 | fixed (changed) | *Run all zones* (`Workspace.svelte`): the zone shown with its parameters as edited, then each other zone as it opens (its stored recipe, else its own proposal) - not literally "the same parameters", since distributions and variograms are proposed per zone from that zone's data; one stored run per zone, one chain update at the end. Used by the e2e chain scenario. |
| UX-14 | fixed | Escape cancels a brush being dragged, else clears the marking (not in fields or menus) (`marking.cancelLive`, `MarkingBar`). |
| UX-15 | fixed | The interval of the open exclusion form is drawn hatched and follows its MD fields. |
| UX-16 / B-06 | fixed | Map notes name the rule ("incl. ≤ 60° removes every PHIT sample here"); Statistics subtitles count contributing wells ("8 of 9 wells", from `filter_intervals` with the curve); the filter-rule recap on every card is gone (it is in the filter bar). |
| UX-17 / B-05 | fixed | Grid QC counts samples with a value of the blocked curve - the filter bar's units (`logatlas/grid/wells.py`); the log header says "631 depth rows in view" with the well's sample count in its tooltip. |
| UX-18 | fixed | Warning, grid chip and counts share one right-hand group that shrinks but never adds a row; the dominance chip reads "79 % from 55_33-A-4 · TVD weight". |
| UX-19 | fixed | Popovers capped to the room below them (`use:keepInViewport`), Data quality's *Done* sticky. |
| UX-20 | fixed (partly) | Track headers keep the curve name and shorten the unit (°, Ω·m); pick labels ellipsize inside the last track. Not done: the toolbar wrapping "as one group". |
| UX-21 | fixed | 3D frames the zone part of the paths in *Context* mode and anchors labels where the path enters the selected zones. |
| UX-22 | fixed (changed) | Instead of merging the two strips, the second (FWL · function · RMSE · grid Sw · STOIIP) is removed: the stepper beside the content already shows each step's state; the model strip's numbers sit on its chip row; the report line is an icon with the text on hover. Not done: stat-tile detail truncation and the contacts table's Rs column at 1100 px. |
| UX-23 | fixed | Changed-since uses the panel's words ("Target distribution: declustered → normal", `paramLabel`); contacts / checks name the UI path, not `simready_derive`. |
| UX-24 / B-07 | fixed | Output range refused with the parameter named: min ≥ max, outside the physical range ([0, 1] for porosity, Sw, Vsh, N/G; > 0 for permeability), or beyond all data (`_check_output_range`, `logatlas/modeling/transform.py`); test `test_an_impossible_output_range_names_the_parameter`. |
| UX-25 / B-03 | fixed | Without an FWL steps 1 and 2 say "needs an FWL" (todo); step 2 says "not fitted" / "fit failed" instead of "fitting…" forever. |
| UX-26 / B-04 | fixed | Wells without a location are not drawn at NaN; the map says "2 wells without location · add wellheads.csv" (format on hover) and keeps a ≥ 1 km frame; their table rows stay; the crossing note says "no location: crossing angle unknown"; load warnings end with their fix; the path-only chooser always shows the format line with the conventions on hover. Wire type `WellInfo.x/y` is now `number | null` (it was null in practice). |
| UX-27 | fixed | Keep-only chips name what was kept ("PHIT 0.24–0.37 × KLOGH 8.2–2,828 (3 wells)"); pointing at a chip draws its map area on the map. |
| UX-28 | fixed | Empty states name the rule with a remove button (`lib/ui/FilterRules.svelte`); the map says "PHIT ≥ 0.9 leaves no Mean PHIT in Valysar" (no lower-casing). |
| UX-29 | fixed | "Map zone" select first; the chips are titled "Filter: zones" with their explanation on hover. |
| UX-30 | fixed | Zone chips in the Statistics header row. |
| UX-31 | fixed | Grip: double-click resets; Home / End; arrows 8 px, Page up / down 48 px. |
| UX-32 / B-09 | fixed | "Valysar · 8 of 9 wells" when the filter leaves 8 (wells with a value). |
| UX-33 | fixed | Contour labels rotated along their line with a halo, no box, spread apart; well labels keep their collision placement. |
| UX-34 | fixed | "1 well here has"; whole-metre depths in the Overview table; *Max incl.* "0 (assumed)" for wells assumed vertical; "mean phit" no longer lower-cased. |
| UX-35 | fixed | Zone labels drop "Fm." / "Gp." before cutting ("Hugin", not "Hugi…"); white labels on light fills get a dark halo. |
| UX-36 | fixed | The sill label moves below the line or to the left end when a point is under it. |
| UX-37 / B-08 | fixed | The dependent count is every step downstream (3), with their names on hover. |
| UX-38 | fixed | The report is an icon on the strip (text on hover) and disappears when a step it did not touch goes out of date. |
| B-02 | fixed | The coverage matrix leaves out INCL / TVDUNC (computed from the path for every sample; the subtitle says so). |

**Timings (the reviewer's note).** Measured in the e2e chain scenario: rebuild of the three-zone
Drogon model 12.8 s (facies 1.0, porosity 2.1, co-simulated permeability 8.9 = ~3 s per zone, N/G
0.1, Sw 0.7 s); the update after a porosity edit 9-10 s. Per zone this is the documented 2.5-3 s;
the docs' "about 5 s" was a one-zone model. Not a regression; `docs/model-chain.md` now says what
each figure covers.

**Missed by the review (found while fixing).**
1. *Engine deadlock (fixed, `f0b1733`).* Grid QC's parallel reading calls could freeze the Python
   engine for good: two threads inside xtgeo's compiled core deadlocked (one holding the GIL,
   waiting for xtgeo's mutex). Hit twice while taking screenshots. Every xtgeo call now goes
   through one lock (`XTGEO_LOCK`); test `test_concurrent_grid_calls_do_not_deadlock`.
2. *Per-facies porosity with one target distribution (not changed, for the modelling owner).*
   With porosity modelled per facies, a target "Normal 0.26 / 0.07" applies to every facies: coal
   goes 0.02 → 0.21 and floodplain 0.11 → 0.22, while the net channels stay at 0.27. This is why the
   volumes move only ~2 % for a +16 % cell-mean change, and it is probably not what a geomodeller
   means by "raise the target mean". The per-facies overrides exist (`docs/modeling.md` 7.7); the
   UI could say which facies a target applies to.
3. The hand-over roles (PORO / PERMX / NTG) had the same imported-property default as UX-01 (fixed with it).
4. The Simulation model's second status strip duplicated the stepper (removed, UX-22).
5. `WellInfo.x / y` were typed `number` but arrive as `null` for wells without a location
   (the correlation ordering assumed numbers; fixed with the type).

**Text diet, per view (what was removed or folded).**
* Map: help sentences under "Zones shown", "Colour paths along hole", "Selected zones only", grid
  map type and the manual variogram → hover; the 3-4-line warning banner → one chip; warnings in
  the results panel → *Notes (n)*; data-quality notes → folded; "Load 3D grid" + its sentence gone
  (auto-load).
* Plot dock / marking bar: "drag in a plot, or Shift-click wells here, to mark samples in every
  view" → tooltip on "Nothing marked".
* Log viewer: "click a band to zoom", "Hover the tracks", the empty "Excluded: nothing in this well
  – use …" line removed (tooltips).
* Statistics: the filter recap on six card subtitles → "8 of 9 wells"; raincloud key (two lines)
  → "How to read ⓘ"; private weighting switch gone; empty states name the rule instead of a
  paragraph.
* Spatial analysis: warnings under each variogram fold to one line (first warning + "+2").
* 3D view: three panel sentences → hover.
* Modelling: the proposal's notes → *Notes (n)*; truncation and fractions explanations → hover;
  the dependent-steps clause shortened.
* Simulation model: the second strip removed; the report line → icon; "Where these numbers come
  from" → first line + *Sources (n)*; the volumes' counting rule → hover (an outdated Sw stays visible).
* Overview, Grid QC: unchanged apart from the coverage subtitle and counts; Grid QC's chart is the
  largest element at both sizes.

The largest element of every analysis view at 1480x940 and 1100x700 is now the visualisation
(`P-*.png`); at 1100x700 the Map keeps ≥ 320 px with the dock open.

**Deferred.** The correlation locator map (UX-12, see above); UX-20's toolbar wrapping; UX-22's
tile truncation and Rs column; finding 2 above (modelling semantics, outside the UX scope).

**After the merge (final pass against "less text, visualisations first").** Looking at the page
screenshots once more turned up one wrong default and some remaining prose:

* *Net facies of zones modelled later (bug, fixed).* The N/G step guessed its net facies once, from
  the facies the model property had at that moment - the first zone's. A zone modelled afterwards
  with other facies (Drogon: Therys, upper shoreface) silently got N/G = 0 and no volume. A facies
  code that was not on offer before now gets its name-based default as it appears
  (`views/modeling/Workspace.svelte`, `netCodesSeen`); a choice the user made is kept.
* *Simulation model.* Contacts: one full-width card (the Rs column no longer clips, UX-22), help on
  hover, the sourcing folded into the card; Volumes: the simulator comparison in one line, notes
  folded.
* *Modelling.* The status line reads "PHIT_model · Valysar as run · seed 1 · current" (the reason of
  an out-of-date step on hover); the N/G result is a few numbers with the per-zone comparison on
  hover; the facies background rule and the slice caption are shortened.
* *Map.* How the surface was made is folded under one line ("Ordinary kriging · spherical, range
  3,198 m"), the grid outline is drawn quietly, the results panel is narrower.
* *Grid QC.* The statistics legend is a few words with the rule on hover.
