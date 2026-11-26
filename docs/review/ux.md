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
