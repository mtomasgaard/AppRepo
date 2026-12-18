# LogAtlas frontend

Svelte 5 (runes, TypeScript) + Vite, built into ONE self-contained
`../logatlas/web/index.html` that runs from `file://` inside pywebview. No dev
server, no port: build, then look at it through the e2e harness.

```sh
npm install
npm run build                       # -> ../logatlas/web/index.html  (~3 s)
npm run check                       # svelte-check, must stay at 0 errors / 0 warnings
npm run e2e                         # smoke test (real backend; --fake fallback)
node ../tests/e2e/shot.mjs --sample drogon --view map --theme dark --size 1480x940 --out /tmp/map.png
```

`shot.mjs` options: `--sample --view --theme --size --out --well <name>` (highlight),
`--eval "<js>"` (run in page), `--hover x,y` (tooltips), `--wait ms`, `--full`
(unroll the scrolling content pane), `--fake` (in-memory bridge), `--scale n`.
Any console / page / API error is printed and the exit code is 1.
The harness exposes `window.__logatlas` (`setView`, `setTheme`, `openSample`,
`highlight`, `setFilter`, `setMarking`, `markAction`, `setDock`, `pending()`, `idle()`, `state()`).
`node ../tests/e2e/linked.mjs [--sample --theme --size --shots <dir>]` runs the linked-views
scenario with real pointer gestures, `node ../tests/e2e/chain.mjs [--theme --size --shots <dir>]` the
model-chain scenario on Drogon (both part of `npm run e2e`).

## Adding a view

Replace `src/views/<id>/<Name>View.svelte` - that is all. The component takes no
props, is mounted in the scrolling content area when its sidebar entry is active
(unmounted when you leave - keep state that must survive navigation in a
module-level `$state`), and can assume `project.summary` is non-null. Use
`<div class="view-page">` for a padded column of cards (`.view-grid` + `.span-N`
for a 12-column grid), or a `height: 100%` root for full-bleed canvas views.
Put sub-components next to it in the same folder. Registry: `src/views/index.ts`
(`linked: 'dock' | 'dock-right' | 'bar'` puts the marking bar, and the plot dock under or beside
the view, below it - see "Linked views").

## Data layer (`$lib/api`)

```ts
import { call, ApiCallError, shapeOf } from '$lib/api/client';
import { createQuery } from '$lib/api/query.svelte';
import { filter } from '$lib/state/filter.svelte';

const logs = await call<WellLogs>('well_logs', { well: 'A-1' }); // throws ApiCallError {kind, message, trace}

// in a component: re-runs when inputs change, latest wins, keeps old data while loading
let curve = $state('PHIT');
const h = createQuery<Histogram>(() => ({ method: 'histogram', params: { curve, filter: filter.value } }));
// h.data  h.loading  h.stale (loading with old data shown)  h.error  h.refetch()
// return null from the spec to pause the query.
```

`$nd` arrays arrive as typed arrays (`f4` Float32Array, `f8` Float64Array, `i4`,
`i2`, `u1`, `u4`); NaN = missing. Multi-dimensional arrays stay flat, row-major:
`const [nrow, ncol] = shapeOf(a); a[i * ncol + j]`. Query data is `$state.raw` -
never mutate it.

## State (`$lib/state`)

```ts
project.summary / project.info / project.well(name) / project.curve(name) / project.zone(name)
project.has('variogram')          // backend method available?
project.primaryZone               // zone a single-zone view should open on (the reservoir)
await project.loadGrid()          // the declared grid ("Load grid"); also runs by itself after opening
project.gridBusy / project.gridError
await project.refreshSummary()    // after loading a grid / computing a property: keeps filter and view state
filter.value                      // API-ready Filter {wells?, zones?, cutoffs?}; spread to add keys
filter.activeWells / filter.activeZones   // names in scope (project order)
// data quality (horizontal wells): filter.wellTypes, .maxInclination, .maxTvdUncertainty,
// .weighting, .applyExclusions all travel inside filter.value - views need do nothing.
quality.exclusions / quality.wellType(name) / quality.addExclusion({well, mdMin, mdMax, reason, curves})
// `filter_intervals` (types.quality.ts) returns, per well, the MD runs that pass the filter:
// draw those solid and the rest dimmed.
ui.view, ui.theme ('light'|'dark'), ui.highlightedWell (string | null)
// filter.selections: markings made part of the filter (keep / exclude rules) - in filter.value
```

## Linked views (`$lib/state/marking.svelte`, `$lib/link`, `$lib/plots`)

Concept, rules and visual language: `docs/linked-views.md`. In short: the **filter** is the scope
of the analysis; the **marking** is a transient selection inside it that every view highlights
and that never changes a number until the user says so.

```ts
import { marking, brushMode, rangeKey, xyKey, WELLS_KEY } from '$lib/state/marking.svelte';
import { inRuns, maskByRuns, mergeRuns, padRuns, splitByRuns } from '$lib/link/runs';

marking.active                       // is anything marked?
marking.runsOf(well)                 // marked MD runs, flat [start0, end0, ...] | null   (exact; one shared request)
marking.well(well)                   // { nMarked, nPass, mdMarked, ... } | undefined
marking.totals / .stale / .label     // counts, "a newer marking is being evaluated", what is marked in words
marking.keepFilter(filter.value)     // pass as `filter` to ANY analysis endpoint -> that analysis for the marked subset

marking.brush(rangeKey('PHIT'), { kind: 'range', curve: 'PHIT', min: 0.25 }, brushMode(event));  // replace / Shift add / Alt subtract
const live = marking.beginBrush(xyKey('PHIT', 'KLOGH'), brushMode(event));   // while dragging:
live.update(clause); live.end(clause /* or null = cancelled */);
marking.toggleWell(name); marking.setWells(names, mode); marking.clearGroup(key); marking.clear();
marking.keepOnly(); marking.exclude(); await marking.excludeAsIntervals(reason); await marking.undo();
```

One group per place a brush is made (the key); groups intersect; clause kinds are in
`lib/api/types.marking.ts`. A view shows the marking by testing its own samples against
`runsOf(well)` (`maskByRuns(md, runs)` for rows, `splitByRuns(m0, m1, runs)` for path segments).

Kit plots with brushing built in (used by Statistics and by the dock - do not fork them):

| Component | Use |
|---|---|
| `plots/Histogram` | `data marked? mode layout plotHeight compact` - `histogram` result; drag = value range. Get both results from `histogramQueries(() => ({curve, groupBy, weighted, log?, filter}))` |
| `plots/Proportions` | `data compact` - discrete `histogram` result; click a segment = its code |
| `plots/Raincloud` | `data mode rain scaling compact` - `raincloud` result; drag = value range; `measure(w)` / `render(ctx, w)` for export |
| `plots/Crossplot` | `data cloud tool height compact reverseY fits hoverFit oncolors` - `crossplot` result (an axis may be `TVDSS` / `MD`); drag = lasso or box |
| `plots/scale.ts`, `curves.ts`, `lasso.ts` | `makeScale`, `barPath`, `tidy`; `axisLabel`, `val`, `groupColor`, `isLogCurve`; `simplify`, `pointInPolygon` |
| `link/MarkingBar`, `PlotDock`, `PlotPanels` | the shell's bottom bar and dock; `link/dock.svelte.ts` holds which plots are on and their settings (Distribution, Crossplot, Depth, Log = `LogPanel`, the focus well's tracks via the log viewer's `drawSingle`) |

Colours: marked data keep their own colour, the rest recede; `theme.mark` / `var(--mark)` /
`var(--mark-wash)` are for the brush shapes, casings, bands and flags only - never a data colour.

## Model chain (`$lib/workflow`)

`chain` (chain.svelte.ts) reads the stored model chain (`workflow_status`) and drives updates one
step per call; `ModelStrip` is the summary strip both modelling views show (`zone`, `onopen`).
After a view runs a step itself: `chain.ran(property, 'what happened')` - with "Update downstream"
on, everything that depends on it is re-run. `chain.revision` bumps after an update re-ran something.
Concept and rules: `docs/model-chain.md`.

## UI kit (`$lib/ui`)

| Component | Use |
|---|---|
| `Card` | `title subtitle stale fill flush` + snippets `actions`, `table` (adds chart/table toggle) |
| `Button` / `IconButton` | `variant: default|primary|ghost`, `icon`; IconButton needs `label`, `pressed` for toggles |
| `Select` | `label bind:value options` (strings or `{value,label}`), `hideLabel` |
| `MultiSelect` | `label noun items=[{value,label?,color?,hint?}] value onchange` (search, All/None, only) |
| `Segmented` | `label bind:value options=[{value,label,icon?,iconOnly?}]` |
| `Toggle` / `NumberField` / `RangeSlider` | switch; numeric input committing on blur/Enter (`null` = empty); two-thumb range |
| `ZoneChips` | `zones? label compact` - zone colour chips that toggle the GLOBAL zone filter from inside a view (Alt-click / double-click = only that zone) |
| `Tooltip` | `open x y title rows=[{label,value,color,key:'line'|'dot'|'rect'}]` inside a `position:relative` box |
| `Legend` / `Colorbar` | categorical swatches (`shape`), continuous scale (`domain interpolator label unit scale`) |
| `StatTile` | `label value detail` (value pre-formatted) |
| `DataTable` | `rows columns rowKey maxHeight onrowclick selectedKey exportName` - sortable, sticky header |
| `EmptyState` / `ErrorNotice` / `LoadingVeil` | why-empty; ApiCallError display (+trace); first-load veil |
| `FilterRules` | inside an `EmptyState`: the filter rules that can empty a result, each with a remove button |
| `Info` | `text` - an "i" with the explanation on hover / focus: for help sentences, so controls keep only their labels |
| `Icon` | `name` from `PATHS` in Icon.svelte (add yours there) |

```svelte
<Card title="Porosity by zone" subtitle="n = {fmt.int(q.data?.n)}" stale={q.stale}>
  {#snippet actions()}<Select label="Curve" hideLabel bind:value={curve} options={curves} />{/snippet}
  {#if q.error}<ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if q.data}<PlotFigure height={280} plot={(ctx) => spec(ctx, q.data)} />{/if}
  <LoadingVeil show={q.loading && !q.data} />
  {#snippet table()}<DataTable rows={rows} columns={cols} exportName="porosity-by-zone" />{/snippet}
</Card>
```

## Charts (`$lib/charts`)

* `PlotFigure` - Observable Plot in house style: `plot={(ctx) => PlotOptions}`, `height`
  (total, incl. axes, or `'fill'`), `stale`, `onvalue`. `ctx = {width, height, theme,
  color: {categorical(domain), sequential({domain, hue, type}), diverging({domain, pivot})}}`.
  Plot's own colour schemes are not ours: always go through `ctx.color` / `ctx.theme`.
  Tooltips: `Plot.tip(data, Plot.pointer({..., title}))` or `tip: true` (styled in app.css).
  Example: `src/views/overview/CoverageMatrix.svelte`.
* Custom SVG / canvas: `src/views/overview/ZoneSummary.svelte` is the pattern
  (measure, d3-scale, house marks, row hit targets, `Tooltip`, table twin).
* `colors.ts`: `chartTheme()` (resolved tokens), `categorical(i)`, `zoneColor(name)`,
  `zoneColorByCode(code)`, `colouredZones()`, `curveColor(name|info)`, `familyColor(f)`,
  `codeColor(curve, code)`, `sequential('blue'|'orange')`, `diverging()`, `ramp(interp, n)`,
  `colorLUT(interp)` (256x RGBA for canvas/WebGL), `labelInk(fill)`, `withAlpha(c, a)`.
  All read `ui.theme`, so use them inside `$derived` / `$effect` / templates.
* `fmt.ts`: `fmt.num int compact fixed pct depth metres coord deg unit value range plural`, `tickFormat(max)`.
* `canvas.ts`: `setupCanvas(canvas, w, h)` (HiDPI), `crisp(x)`, `strokeGappedLine`, `ringedDot`.
* `resize.ts`: `use:resize={(s) => size = s}`.

## Charting rules (non-negotiable)

1. Colours only from `colors.ts` / CSS tokens; both themes must look right.
2. Categorical: fixed slot order, max 8 hues, the rest neutral gray. Colour follows the entity - filtering never repaints survivors.
3. Zones: focus zones (else all zones if <= 8, else the first 8 selected) get slots in stratigraphic order; others gray; same colour in every view. Zone bands in log tracks carry text labels.
4. Wells are told apart by labels/position, not hue; `ui.highlightedWell` is drawn in `theme.highlight` (ink), the rest recede.
   Marked samples (linked views) keep their own colour inside a `theme.mark` outline; unmarked ones recede but stay solid.
5. Curves use `curveColor` (GR green, porosity/neutron blue, Sw aqua, Vsh yellow, perm violet, density red, resistivity orange, sonic magenta).
6. Magnitude: `sequential()` one-hue (orange for a 2nd simultaneous scale); residuals/anomalies: `diverging()` with gray midpoint. Never rainbow. Always a `Colorbar`.
7. Marks: 2px lines, bars <= 24px with 4px rounded data-end, markers >= 8px with a 2px surface ring, area fills ~10% alpha, solid hairline grid.
8. Legend for >= 2 series; text is ink, never series-coloured; label selectively.
9. Every chart: hover tooltip with generous hit targets (>= 24px / nearest point), and its data as a table (Card `table`). Show `n`.
10. Refetch holds the frame (`stale` fades it) - no skeleton flash. No dual axes, except the density/neutron overlay in a log track, each curve with its own scale header.
