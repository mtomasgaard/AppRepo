# UX review: LogAtlas, driven through the real UI

Reviewer: UI/UX (independent), 2026-11-26. Build: `f5adbb6` (UI bundle rebuilt from the worktree).
Method: the real bundle in headless Chromium through `tests/e2e/harness.mjs`, real clicks, drags,
keys and hover; the test hook only to open a sample, set the viewport / theme and wait for idle.
Screenshots and driver scripts: `$S/ux/` with
`S=/tmp/claude-0/-home-user-AppRepo/ab4da0a4-63c8-5c3e-896f-1a2a85463057/scratchpad`
(screenshots in `$S/ux/shots/`). Data: a scratch copy of `data/` (`LOGATLAS_DATA=$S/ux/data`),
saved model recipes moved aside so the first contact is a first contact.

*Status: in progress - sections are filled scenario by scenario.*

## 1. Verdict

(written at the end)

## 2. Findings

(being collected; see the walk-throughs in section 3)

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
