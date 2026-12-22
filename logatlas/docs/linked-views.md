# Linked views: filter, marking and the plot dock

How a selection made in one display (a histogram, a crossplot, the map, the 3D scene, a log
track) shows up in all the others, and how such a selection is turned into something that
lasts. This note is the design and what was built from it; the code is `logatlas/marking.py`,
`logatlas/api/endpoints_marking.py`, `frontend/src/lib/state/marking.svelte.ts`,
`frontend/src/lib/plots/` and `frontend/src/lib/link/`.

## 1. Two concepts, kept apart

| | **Filter** | **Marking** |
|---|---|---|
| What it is | the *scope* of the analysis | a *selection inside* that scope |
| Lifetime | until changed (reset per project) | transient: one click clears it |
| Effect on numbers | every statistic, map and variogram is computed from it | none - numbers do not change |
| Effect on displays | what it removes is still drawn, demoted | marked data are emphasised, the rest recede |
| Where it lives | filter bar (top) | marking bar (bottom), with the plot dock |

This is the split that tools built for exploring tables converged on - Spotfire's *marking* versus
*filtering* (marked rows are indicated by the other visualisations "in their own graphics", with
*Marked rows > Filter to / Filter out* to promote them), the highlight and filter modes of
crossfilter-style dashboards, the live cross-plot selection of petrophysics suites that lights
up in the log view. The reason to keep the two apart is honesty: while a user is still
*looking* (which wells does this cluster come from? where along the lateral?) the statistics
must not silently move. Only an explicit action changes what the analysis uses.

A third, older link stays as it is: the **focus well** (`ui.highlightedWell`): one well, drawn in
ink, that the Log viewer follows. Clicking a well focuses it; it does not mark it (otherwise
looking at a well would shrink a marking made in a plot).

## 2. What a marking is

A marking is a **query, not a list of rows**: a small set of predicates on log samples that
the engine can evaluate for any well, at any resolution, under any filter. It therefore stays
meaningful when the filter changes, when another zone is selected, or when a view asks for it
at a different level of detail.

```ts
type MarkClause =
  | { kind: 'range';   curve: string; min?: number; max?: number }            // histogram / raincloud brush
  | { kind: 'polygon'; x: string; y: string; logX?: boolean; logY?: boolean;
      points: [number, number][] }                                             // crossplot lasso or box, map lasso
  | { kind: 'wells';   wells: string[] }                                       // wells picked on the map / in 3D
  | { kind: 'zones';   zones: string[] }
  | { kind: 'codes';   curve: string; codes: number[] }                        // facies clicked in a proportion bar
  | { kind: 'intervals'; intervals: { well: string; mdMin: number; mdMax: number }[] };  // depth selection in the log viewer

interface MarkGroup { key: string; include: MarkClause[]; exclude: MarkClause[] }
interface Marking   { groups: MarkGroup[]; invert?: boolean }
```

* `curve`, `x`, `y` name a project curve or one of the position columns `MD`, `TVDSS`, `X`, `Y`.
  A lasso on the map is simply a polygon over (`X`, `Y`); the depth plot brushes (`PHIT`, `TVDSS`).
* Polygon vertices are in data units; its edges are straight **in the plot's own space**, i.e.
  after log10 on an axis flagged `logX` / `logY` (a lasso drawn on a log permeability axis means
  what was drawn). Values <= 0 are outside on a log axis.
* A clause is false where its value is missing. Ranges are closed; a histogram brush dragged to
  the end of the axis is open on that side, so it also takes the trimmed tail.

**Combination rule.** One *group* per place a brush was made (`range:PHIT`, `xy:PHIT|KLOGH`,
`wells`, `map`, `depth`, `codes:FACIES`):

    marked  =  filter  AND  [NOT]  AND over groups ( (include_1 OR include_2 ...) AND NOT (exclude_1 OR ...) )

* a plain brush **replaces** that plot's group; **Shift** adds to it (union); **Alt** subtracts;
* brushes in *different* plots **intersect** ("high porosity" AND "in these wells") - the
  crossfilter rule, and the reading users expect from two selections on screen at once;
* the histogram and the raincloud of one curve share a group (the same value brush);
* **Invert** flips the whole selection inside the filter (so marked + inverted = filtered;
  samples without a value therefore belong to the inverted set);
* a click on empty plot area clears that plot's group; each group is a chip in the marking bar
  with its own remove button; *Clear* clears everything.

A marking is always evaluated **within the filter**: what the filter removed cannot be marked.

## 3. What the engine offers

One mechanism does all the work: **`Filter.selections`** - rules of the form
`{mode: 'keep' | 'exclude', marking}` applied by `Project.samples`, the single place where
samples are selected (after the manual exclusions, so a blanked curve cannot be "in range").
From that follow:

* `marking_intervals({marking, filter, wells?, resolution?})` - per well, the measured-depth
  runs of marked samples, plus counts and metres per well and in total. Runs are exact and
  independent of display resolution (`resolution`, metres, merges runs closer than that for a
  caller that wants fewer). A run ends halfway to the neighbouring sample, so any display can
  test its own samples against it whatever its float precision. This one result - requested
  once, by the marking store - drives every display: the map and 3D split their paths by it,
  the log viewer bands its rows, crossplot points and raincloud dots (which carry well and MD)
  are flagged from it without a request of their own.
* **Marked subset of any analysis**: call the existing endpoint with the filter plus a keep
  rule, e.g. `histogram({..., filter: {...filter, selections: [{mode: 'keep', marking}]}, bins, range})`
  gives the marked part on the same bins. No statistics endpoint needed a new parameter, the
  whole chart never refetches when the brush moves, and views built later get the marked
  subset the same way (`marking.keepFilter(filter.value)`).
* **Keep only / Exclude** as a filter: the same rule, stored in the filter - exact for any
  marking, shown as a chip in the filter bar, removed with one click.
* **Exclude as intervals**: the marked runs become manual exclude-intervals with a reason
  (`set_exclusions`, saved beside the project) - the durable form, tied to the data-quality
  workflow for horizontal wells.
* `crossplot` accepts `TVDSS` / `MD` as an axis (the depth plot).

Typical cost of one evaluation: ~20 ms on Drogon (14 k samples), ~100 ms on Volve (130 k).

## 4. Where plots and spatial displays meet: the marking bar and the plot dock

Considered: (a) a collapsible panel inside the Map and the 3D view (the user's suggestion);
(b) one dock that belongs to the shell and is available in every view that shows wells in
space or depth; (c) a free split layout.

Built: **(b)** - which is (a) for the user (a collapsible plot panel in the 2D and 3D views)
without two copies of it.

* The plots are the *same instances* in Map, 3D view, Log viewer and Spatial analysis: brush
  once, then flip between map and 3D with the brush, curve choice and plot settings intact.
* (c) was rejected: a window manager is a lot of mechanism for one workflow, and every pane
  arrangement would need its own narrow-window behaviour.

The **marking bar** is always present at the bottom of the views that take part (no layout
jump when a marking appears), quiet when nothing is marked:

    [^ Plots]  Distribution  Crossplot  Depth  Log | 1,240 samples in 6 wells marked · 318 m of hole
               [PHIT 0.25 – 0.36 x] [3 wells x]            Invert  Keep only  Exclude v  Clear

**Plots** opens the dock; the four names switch plots on and off:

* **Distribution** - histogram, CDF or raincloud of a curve (proportion bars for a discrete
  one), all samples or by zone; brush a value range, click a facies.
* **Crossplot** - two curves, coloured by zone or a discrete curve; lasso or box.
* **Depth** - a curve against TVDSS or MD, depth downward: "where in the column".
* **Log** - the focus well's tracks (zone track and the automatic tracks that fit), drawn by the
  log viewer's own drawing: marked samples as bands with flags, manual exclusions hatched,
  samples outside the filter veiled. The focus well is the one clicked on the map or in 3D
  (else the one picked in the panel); the icon opens it in the Log viewer. Not offered beside
  the Log viewer itself.

With a marking and a single histogram, **vs rest** compares the marked samples with the rest of
the filter, each normalised to 100 % (the marked one as an outline in the curve's colour, the
rest as receding gray bars). It switches on by itself when the marked share is under 20 % - a
lasso round four wells is otherwise a sliver at the foot of bars dominated by a lateral - and
off for larger shares, where the marked share of every bar reads well; the chip overrides it.

Placement follows the shape of the view:

* **Map, 3D view, Spatial analysis: under the view.** The bottom edge is the free one (both
  have panels left and right). As many plots as fit side by side at 380 px each; the dock is a
  third of the window high until its top edge is dragged. A dragged height is kept as a share of
  the window and never leaves the view above it less than 320 px; below 230 px of plot height
  one plot is shown at a time (the plot names in the bar switch it). Double-click on the edge
  resets the height; with the edge focused, arrows move it 8 px, Page up / down 48 px, Home /
  End to the smallest / tallest.
* **Log viewer: beside the view.** Log tracks are tall; a dock under them leaves nothing to
  look at. The plots stack on the right; in a window too narrow to share (under ~1240 px of
  view width) they lie *over* the right edge of the tracks, below the log toolbar, instead of
  squeezing them, like the Map's results panel does.
* **Statistics: the bar only** - it has the same charts as cards.

At 1100 x 700 with the dock open the Map and 3D keep at least 320 px of height. The Map fits
its data into the part of the canvas that its top bar and legend leave free, and follows the
canvas size (dock opened, window resized) until the user pans or zooms; *Fit* returns to it, and
*Fit* again shows every well. Its legend keeps to the colour bar and the keys the picture needs
when it is low, and its notice is always one chip ("assumed variogram · std not calibrated")
whose full text opens on a click and is listed under *Notes* in the results panel.

## 5. Interaction rules

| Where | Gesture | Result |
|---|---|---|
| Histogram, raincloud | drag along the value axis | mark that value range |
| Crossplot, depth plot | drag | lasso (or box) the points |
| any plot | Shift-drag / Alt-drag | add to / subtract from that plot's brush |
| any plot | click empty area | clear that plot's brush |
| anywhere (not in a field) | Escape | cancel a brush being dragged; else clear the marking (Undo stays for conversions) |
| any plot | click a point or a well row | focus that well (as before) |
| Proportion bars (facies) | click a segment (Shift: several) | mark that code |
| Map, 3D | click a well | focus that well (as before) |
| Map, 3D | Shift-click a well | add / remove the well from the marking |
| Map | Shift-drag | lasso: add the samples inside that map area |
| 3D | Shift-drag | lasso: add the wells whose drawn path it touches |
| Map, 3D | Alt-drag | subtract a lasso |
| Map, 3D | *Mark* tool, then drag / click | the same without a modifier; a plain drag then replaces, a click on nothing clears |
| Log viewer | *Mark* in the bar, then drag | add that depth interval of the well (Alt-drag takes one out) |
| Log viewer | Shift-drag | exclude interval (unchanged) |
| Marking bar | chip x / Clear / Invert | edit the marking |
| Marking bar | Keep only / Exclude / Exclude as intervals | make it durable (section 6), each with *Undo* |

Shift always means "add", Alt "subtract"; a plain drag marks only where a plain drag is not
already navigation (in plots), otherwise it needs Shift or the armed *Mark* tool. Depth
intervals accumulate by default, because they are picked one stretch and one well at a time.

Brushing is live: the marking follows the pointer (updated at most every 140 ms), requests
are "latest wins", the brushed plot shows its own brush at once and every display holds its
frame until the new runs arrive.

## 6. From marking to something durable

| Action | Becomes | Undo |
|---|---|---|
| **Keep only** | wells only -> the filter's well selection; anything else -> a filter rule "Only ..." named by what it kept (a crossplot area by its axis extents, "(3 wells)"); pointing at the chip draws a map area on the map | chip x in the filter bar, or *Undo* in the marking bar |
| **Exclude > Exclude from the filter** | wells only -> removed from the well selection; anything else -> a filter rule "Without ..." | same |
| **Exclude > Exclude as intervals...** | manual exclude-intervals (all curves) with a reason, saved in `logatlas.edits.json` | *Undo*; or remove them in the Log viewer / Data quality panel |

Value-range markings are *not* converted into cutoffs although they could be: cutoffs double
as the net definition in the Map and the zone table, and a rule that reads "Only PHIT ≥ 0.25"
in the filter bar is just as clear without changing what "net" means.

Exclude-intervals are meant for stretches one can name: a marking of more than 400 separate
runs is refused with that explanation (the filter rule is the right tool for scattered samples).

After a conversion the marking is cleared (it has been consumed); *Undo* restores both.

## 7. One visual language

| State | Plots | Map | 3D | Logs |
|---|---|---|---|---|
| in the filter, nothing marked | as before | as before | as before | as before |
| **marked** | own colour at full strength (the marked share of each histogram bar solid; marked points and rain dots full); the brush shape in the marking colour | own colour, heavier line inside a marking-colour casing; a ring around each well shows the marked share of its samples | own colour, thicker tube inside a marking-colour collar | marking-colour band across the tracks with a flag strip; ticks on the depth bar; marked counts in the well list |
| in the filter, not marked (while a marking exists) | washed | thinner, washed; markers veiled | thinner, half-desaturated, still solid | unchanged |
| removed by the filter | absent | dashed | thin, transparent | veiled / hatched |
| focus well | ink | ink | ink | the well shown |

Rules behind the table:

* **Colour follows the entity.** Marked data keep their zone / curve / value colour; nothing is
  repainted in a "selected" colour. The marking colour is only ever the *marker pen*: brush
  shapes, casings, collars, bands, flags, the status swatch.
* **The marking colour is not a data colour.** All eight categorical hues and ink are taken
  (zones, curves, facies, focus well), so marking has its own token `--mark` (`theme.mark`): hue
  340 stepped *outside* the categorical lightness band (`#901674` on light, `#ffa3e2` on dark).
  Measured with the palette validator against every categorical slot: OKLab dE >= 18 for normal
  vision and >= 12 under simulated protan / deutan in both themes; it is never used for status.
* **Receding is not removing.** "Not marked" is lighter but solid; "removed by the filter" keeps
  its own treatments (dash, veil, hatch), so the two are never confused.
* **Marked against the whole, not instead of it.** A histogram bar keeps its full height washed
  and carries the marked share solid; the CDF draws the marked subset as a heavier line; the
  summary table gains a "Marked samples" row; the plot foot says "marked: n, share, mean (all ...)".
  A small marked share in the dock's histogram is compared with the rest instead ("vs rest"
  above). In the dark theme the washed bars are a little stronger (they recede against a dark
  surface, not into it).
* Wells are still told apart by position and label, never by hue.

## 8. Horizontal wells and zones

* Runs are in measured depth, so a marking on a lateral is exact wherever the well goes; a zone
  entered three times gives three sets of runs.
* The map draws marked runs on the path parts it draws (in zones-only mode: inside the selected
  zones) and, when paths are painted with along-hole values, on those; vertical wells, which
  have no length on a map, show the marked share on their ring.
* The map lasso marks *samples inside the area*, not whole wells, so one lasso can take the toe
  of a lateral and leave the heel.
* In 3D a marked stretch is never drawn shorter than two tube radii and close runs are merged,
  both measured as a vertical hole shows them: a single outlier stays visible, a scattered
  marking does not become thousands of tube pieces.
* In the log viewer the bands follow the rows drawn: on a TVDSS axis a marked MD run may fold
  into several bands, on a "selected zones only" axis rows outside the zones are not drawn.
  The correlation view bands every well shown.

## 9. Architecture

* **Engine**: `logatlas/marking.py` (pure: clauses, groups, `Marking`, `Selection`, `md_runs`,
  point-in-polygon); `Filter.selections` in `model.py` (a field and one loop in `Project.samples`); `endpoints_marking.py`
  (`marking_intervals`); depth axes for `crossplot`. Tests: `tests/test_marking.py`.
* **Kit state**: `lib/state/marking.svelte.ts` - groups, brush / live brush / wells / invert,
  the one shared `marking_intervals` query (`runsOf`, `well`, `totals`), `keepFilter`, the three
  conversions and `undo`. `filter.selections` in `filter.svelte.ts`.
* **Kit plots** `lib/plots/`: `Histogram`, `Proportions`, `Raincloud`, `Crossplot` - charts with
  brushing built in - with `scale.ts`, `curves.ts`, `lasso.ts`, `queries.svelte.ts`
  (`histogramQueries`: the histogram and its marked subset). The Statistics cards are now thin
  wrappers (controls, notes, table, export) around them; the dock uses the same components.
* **Kit link** `lib/link/`: `MarkingBar`, `PlotDock` (bar + grip), `PlotPanels` (under or
  beside a view), `DistributionPanel`, `CrossplotPanel` (also the depth plot), `dock.svelte.ts`
  (which plots, their settings, height), `SelectionChips` (filter-bar chips), `runs.ts` (run
  lookup, masks, splitting, merging, padding - shared by map, 3D, logs and plots).
* **Shell**: `AppShell` hosts the bar and the dock; `views/index.ts` says which views take part
  (`linked: 'dock' | 'dock-right' | 'bar'`).
* **Views**: Map (`MapCanvas` casing, rings, areas, lasso, *Mark* tool; `MapView` clauses),
  3D (`builders.ts` collar, `View3dView` runs, lasso, *Mark*), Log viewer (`draw.ts` bands,
  `SingleWell` depth bar, list counts, the *Pan / Mark / Exclude* switch; `Correlation` bands), Statistics
  (marked subset in every chart and the summary table).
* **Tests**: `tests/e2e/linked.mjs` drives all of it with real pointer gestures on a temporary
  copy of a sample; `window.__logatlas` gained `setMarking`, `markAction`, `setDock` and the
  marking in `state()`.

**For a view to take part** (Grid QC, Modelling, Simulation model do not yet):

1. set `linked` in `views/index.ts` - the bar (and dock) appear;
2. draw the marking: `marking.runsOf(well)` + `lib/link/runs.ts` for anything that has well and
   MD; `marking.keepFilter(filter.value)` as the `filter` of any analysis endpoint for the
   marked subset of a statistic;
3. make selections: `marking.brush(key, clause, brushMode(event))`, or `beginBrush` while
   dragging; `toggleWell` / `setWells` for wells.

## 10. Decided against, and not done

* **Marking as a list of sample ids** (the Spotfire model): exact but meaningless after a
  filter change, large, and useless to a view that draws at another resolution.
* **A click on a well marks it**: it would make inspecting a well destructive to a brush.
* **Replace-everything on each new brush** (Spotfire's default): with a dock holding two plots
  the intersection of their brushes is the more useful default, and each brush has its own chip.
* **Recolouring marked data** in a selection colour: loses zone / value identity exactly where
  the user is trying to read it.
* **Variograms / kriging / trends of the marked subset on the fly**: geostatistics on a
  transient selection invites over-reading; *Keep only* makes it an explicit filter first. In
  Spatial analysis the marked subset is therefore shown in the docked plots, not in the
  variogram and trend cards.
* **Per-plot filters inside the dock**: the dock plots obey the one global filter.

Not done (known gaps):

* the 3D lasso marks whole wells, not the samples inside the lasso (a screen lasso has no depth);
* a polygon keeps the axis type it was drawn on; after switching a plot between linear and log
  its outline is drawn with straight edges, slightly off the true shape (the marking itself is right);
* the raincloud flags its rain dots but draws no second cloud for the marked subset;
* Grid QC, Modelling and Simulation model show the marking bar nowhere and ignore the marking
  (filter rules made from one reach them through the filter like any other rule; grid cells are
  not selected by them);
* brushing has no keyboard path (every value stays reachable through the table views);
* small windows (1100 x 700) with the dock open: in the Log viewer the plots lie over the right
  half of the tracks, and the Map's legend still covers its lower right corner;
* a marking lives in memory only: it is not saved with the project, filter rules made from it
  last for the session, exclude-intervals are the saved form.
