# Linked views: filter, marking and the plot dock

How a selection made in one display (a histogram, a crossplot, the map, the 3D scene, a log
track) shows up in all the others, and how such a selection is turned into something that
lasts. This note is the design; the code is `logatlas/marking.py`, `logatlas/api/endpoints_marking.py`,
`frontend/src/lib/state/marking.svelte.ts`, `frontend/src/lib/plots/` and `frontend/src/lib/link/`.

## 1. Two concepts, kept apart

| | **Filter** | **Marking** |
|---|---|---|
| What it is | the *scope* of the analysis | a *selection inside* that scope |
| Lifetime | until changed (reset per project) | transient: one click clears it |
| Effect on numbers | every statistic, map and variogram is computed from it | none - numbers do not change |
| Effect on displays | what it removes is still drawn, demoted | marked data are emphasised, the rest recede |
| Where it lives | filter bar (top) | marking bar (bottom), with the plot dock |

This is the split that tools built for exploring tables converged on - Spotfire's *marking* versus
*filtering* (marked rows are "indicated by other visualisations in their own graphics", with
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

interface MarkGroup { key: string; label?: string; include: MarkClause[]; exclude: MarkClause[] }
interface Marking   { groups: MarkGroup[]; invert?: boolean }
```

* `curve`, `x`, `y` name a project curve or one of the position columns `MD`, `TVDSS`, `X`, `Y`.
  A lasso on the map is simply a polygon over (`X`, `Y`); a depth plot brushes (`PHIT`, `TVDSS`).
* Polygon vertices are in data units; its edges are straight **in the plot's own space**, i.e.
  after log10 on an axis flagged `logX` / `logY` (a lasso drawn on a log permeability axis means
  what was drawn). Values <= 0 are outside on a log axis.
* A clause is false where its value is missing. Ranges are closed.

**Combination rule.** One *group* per place a brush was made (`range:PHIT`, `xy:PHIT|KLOGH`,
`wells`, `map`, `depth`):

    marked  =  filter  AND  [NOT]  AND over groups ( (include_1 OR include_2 ...) AND NOT (exclude_1 OR ...) )

* a plain brush **replaces** that plot's group; **Shift** adds to it (union); **Alt** subtracts;
* brushes in *different* plots **intersect** ("high porosity" AND "in these wells") - the
  crossfilter rule, and the reading users expect from two selections on screen at once;
* **Invert** flips the whole selection inside the filter (so marked + inverted = filtered;
  samples without a value therefore belong to the inverted set);
* a click on empty plot area clears that plot's group; *Clear* clears everything.

A marking is always evaluated **within the filter**: what the filter removed cannot be marked.

## 3. What the engine offers

One mechanism does all the work: **`Filter.selections`** - rules of the form
`{mode: 'keep' | 'exclude', marking}` applied by `Project.samples`, the single place where
samples are selected. From that follow:

* `marking_intervals({filter, marking, wells?, resolution?})` - per well, the measured-depth
  runs of marked samples (plus counts and metres, per well and in total). Runs are exact and
  independent of display resolution; `resolution` (metres) merges runs separated by less than
  that for coarse displays. This one result drives every display: the map and 3D split their
  paths by it, the log viewer bands its rows by it, crossplot points and raincloud dots (which
  carry well and MD) are flagged by it.
* **Marked subset of any analysis**: call the existing endpoint with the filter plus a keep
  rule, e.g. `histogram({..., filter: {...filter, selections: [{mode: 'keep', marking}]}, bins, range})`
  gives the marked part on the same bins. No statistics endpoint needed a new parameter, and
  views built later (Modelling, Simulation model) get the marked subset the same way.
* **Keep only / Exclude** as a filter: the same rule, stored in the filter - exact for any
  marking, shown as a chip in the filter bar, removed with one click.
* **Exclude as intervals**: the marked runs become manual exclude-intervals with a reason
  (`set_exclusions`, saved beside the project) - the durable form, tied to the data-quality
  workflow for horizontal wells.

## 4. Where plots and spatial displays meet: the marking bar and the plot dock

Considered: (a) a collapsible panel inside the Map and the 3D view (the user's suggestion);
(b) one dock that belongs to the shell and is available in every view that shows wells in
space or depth; (c) a free split layout.

Chosen: **(b), as a bottom dock** - which is (a) for the user (a collapsible plot panel in the
2D and 3D views) without two copies of it.

* The plots are the *same instances* in Map, 3D view, Log viewer and Spatial analysis: brush
  once, then flip between map and 3D with the brush, curve choice and zoom intact.
* The bottom edge is the only one free in all of them (Map and 3D have their panels left and
  right); at 1100 x 700 a side dock would leave the map 300 px wide.
* (c) was rejected: a window manager is a lot of mechanism for one workflow, and every pane
  arrangement would need its own narrow-window behaviour.

The dock's header is the **marking bar**: always present at the bottom of the views that take
part (no layout jump when a marking appears), quiet when nothing is marked.

    [^ Plots]  Distribution  Crossplot  Depth      * 1,240 samples in 6 wells marked - 318 m (8.7 %)
               [PHIT 0.25-0.36 x] [3 wells x]                Invert | Keep only | Exclude v | Clear

Dock plots: **Distribution** (histogram or raincloud; brush a value range), **Crossplot**
(lasso or box), **Depth** (a curve against TVDSS; box or lasso - "where in the column"). As many
as fit side by side (one below ~760 px); the dock height is draggable and remembered.
Statistics has the same charts as cards, so it shows the bar without the dock.

## 5. Interaction rules

| Where | Gesture | Result |
|---|---|---|
| Histogram, raincloud | drag along the value axis | mark that value range |
| Crossplot, depth plot | drag | lasso (or box) the points |
| any plot | Shift-drag / Alt-drag | add to / subtract from that plot's brush |
| any plot | click empty area | clear that plot's brush |
| any plot | click a point or a well row | focus that well (as before) |
| Proportion bars (facies) | click a segment | mark that code |
| Map, 3D | click a well | focus that well (as before) |
| Map, 3D | Shift-click a well | add / remove the well from the marking |
| Map | Shift-drag (or *Mark* tool, then drag) | lasso: mark the samples inside that map area |
| 3D | Shift-drag (or *Mark* tool, then drag) | lasso: mark the wells whose drawn path it touches |
| Map, 3D | Alt-drag | subtract a lasso |
| Log viewer | *Mark interval*, then drag | mark that depth interval of the well |
| Log viewer | Shift-drag | exclude interval (unchanged) |
| Marking bar | chip x / Clear / Invert | edit the marking |
| Marking bar | Keep only / Exclude / Exclude as intervals | make it durable (section 6), each with *Undo* |

Shift always means "add", Alt "subtract"; a plain drag marks only where a plain drag is not
already navigation (in plots), otherwise it needs Shift or the armed *Mark* tool.

Brushing is live: the marking updates while the pointer moves (throttled), requests are
"latest wins", and every display holds its frame until the new runs arrive.

## 6. From marking to something durable

| Action | Becomes | Undo |
|---|---|---|
| **Keep only** | wells only -> the filter's well selection; anything else -> a filter rule "keep" | chip x in the filter bar, or *Undo* in the marking bar |
| **Exclude** | wells only -> removed from the well selection; anything else -> a filter rule "exclude" | same |
| **Exclude as intervals...** | manual exclude-intervals (all curves) with a reason, saved in `logatlas.edits.json` | *Undo*; or remove them in the Log viewer / Data quality panel |

Value-range markings are *not* converted into cutoffs although they could be: cutoffs double
as the net definition in the Map and the zone table, and a rule that reads "PHIT 0.25-0.36"
in the filter bar is just as clear without changing what "net" means.

After a conversion the marking is cleared (it has been consumed); *Undo* restores both.

## 7. One visual language

| State | Plots | Map | 3D | Logs |
|---|---|---|---|---|
| in the filter, nothing marked | as today | as today | as today | as today |
| **marked** | own colour at full strength; brush shape in the marking colour | own colour, heavier line inside a marking-colour casing; marker ring shows the marked share of the well | own colour, thicker tube with a marking-colour silhouette | marking-colour band across the tracks and a flag strip |
| in the filter, not marked (while a marking exists) | washed | thinner, washed | thinner, washed | unchanged |
| removed by the filter | absent | dashed | thin, transparent | veiled / hatched |
| focus well | ink | ink | ink | the well shown |

Rules behind the table:

* **Colour follows the entity.** Marked data keep their zone / curve / value colour; nothing is
  repainted in a "selected" colour. The marking colour is only ever the *marker pen*: brush
  shapes, casings, bands, flags, the status swatch.
* **The marking colour is not a data colour.** All eight categorical hues and ink are taken
  (zones, curves, facies, focus well), so marking gets its own token (`--mark`), the hue furthest
  from what dominates the spatial displays (the blue value ramp and the first zone slots) and
  never used for status.
* **Receding is not removing.** "Not marked" is lighter but solid; "removed by the filter" keeps
  its own treatments (dash, veil, hatch), so the two are never confused.
* Wells are still told apart by position and label, never by hue.

## 8. Horizontal wells and zones

* Runs are in measured depth, so a marking on a lateral is exact wherever the well goes; a zone
  entered three times gives three sets of runs.
* The map draws marked runs only on the path parts it draws (in zones-only mode: inside the
  selected zones); vertical wells, which have no length on a map, show the marked share on
  their marker.
* The map lasso marks *samples inside the area*, not whole wells, so one lasso can take the toe
  of a lateral and leave the heel.
* In the log viewer on a TVDSS axis a marked MD run may fold into several screen bands, like
  exclusions do.

## 9. Architecture change

* **Kit, new**: `lib/state/marking.svelte.ts` (the store: groups, mutations, the shared
  `marking_intervals` query, conversions and undo); `lib/plots/` (`Histogram`, `Raincloud`,
  `Crossplot` charts with brushing built in, their scales and brush helpers); `lib/link/`
  (`MarkingBar`, `PlotDock` and its panels, `runs.ts` - run lookup and merging shared by map,
  3D, logs and plots).
* **Shell**: `AppShell` gains the bottom bar / dock; `views/index.ts` says which views take
  part (`linked: 'dock' | 'bar'`).
* **Statistics view**: its distribution, raincloud and crossplot cards are now thin wrappers
  (controls, table, export) around the kit charts - the same components the dock uses.
* **Map, 3D, Log viewer**: draw the marking and make well / area / depth selections.
* **Engine**: `Filter.selections`; `logatlas/marking.py` (pure); `marking_intervals`.

For a new view to take part: read `marking.runs` (or call an analysis endpoint with
`marking.keepFilter(filter.value)` for the marked subset), and call `marking.brush(...)` from
its own selections.

## 10. Decided against

* **Marking as a list of sample ids** (the Spotfire model): exact but meaningless after a
  filter change, large, and useless to a view that draws at another resolution.
* **A click on a well marks it**: it would make inspecting a well destructive to a brush.
* **Replace-everything on each new brush** (Spotfire's default): with a dock holding two plots
  the intersection of their brushes is the more useful default, and each brush has its own
  chip to remove.
* **Recolouring marked data** in a selection colour: loses zone / value identity exactly where
  the user is trying to read it.
* **Variograms / kriging of the marked subset on the fly**: geostatistics on a transient
  selection invites over-reading; *Keep only* makes it an explicit filter first.
* **Per-plot filters inside the dock**: the dock plots obey the one global filter.
