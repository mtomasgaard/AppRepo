# Porting DashAtlas into another host app or subapp library

For the agent who will refit these pieces into the user's own Windows host app and its library of
Svelte subapps. Read this, then `HANDOFF.md` (state of work), then `INTEGRATION.md` (how apps
offer data and visuals). Keep this file current when you change a contract.

## The pieces, from most portable to most host-specific

| Layer | Where | Depends on | Notes for a port |
|---|---|---|---|
| 1. Plot library | `frontend/src/lib/plots/` (kit, basic, compare, petro, production, spatial, subsurface, uncertainty, custom, trellis, registry) | `lib/charts/colors.ts` (theme), `lib/data/types.ts` (Column) | Pure TS on canvas 2D. No fetching, no Svelte, except `PlotView.svelte`. The most reusable part. |
| 2. Plot host | `lib/plots/PlotView.svelte` | layer 1, `lib/data/store.svelte.ts` | Canvas sizing, hover tooltip, marking (rect / lasso), pan-zoom, orbit. |
| 3. Data engine (browser) | `lib/data/` (store, expr, stats, types) | `lib/api/client.ts` | Loads columns on demand, shared filters, linked marking, calculated columns. |
| 4. Transport | `lib/api/client.ts` | a bridge object | pywebview `call(method, json)`, or WebView2 `postMessage`. The only file that knows the host. |
| 5. Canvas editor | `lib/dash/model.svelte.ts`, `views/dashboard/*`, `lib/widgets/*` | layers 1-4 | The dashboard document, grid layout, drag / resize, undo, widgets (text, KPI, table, crosstab, filter, image, section). |
| 6. Engine (Python) | `dashatlas/api/`, `store.py`, `dashboards.py`, `encoding.py` | numpy | Endpoint registry, column store, dashboard files, app sources. |
| 7. Agent layer (Python) | `dashatlas/ai/` (canvas.py ops, cli.py, skill, providers) | engine, `plots.json` | Validated canvas ops, `find`, custom plot specs, `render`, AI provider interface. |
| 8. Desktop shell | `dashatlas/app.py` (pywebview), `bridge_stdio.py` (tests) | engine | Replace with the host's own window. |

A port can stop at any layer. Typical cuts:

- **Plots only, inside a subapp**: take layers 1-2, and feed `PlotView` from the subapp's own
  data (see "Using a plot without the data engine" below).
- **Dashboard inside the WPF host**: take layers 1-5 (the single-file `web/index.html`) and
  answer the endpoints of layer 6 from C#. This exists: `csharp/`, described in `CSHARP.md`.
- **Python subapp with a Dashboard view**: embed the `dashatlas` package and register its
  endpoints in the subapp's own endpoint registry (both use `@endpoint` and the same envelope).

## Contracts (keep these stable)

**Envelope.** Every call returns `{"ok": true, "ms": .., "result": ..}` or
`{"ok": false, "error": {"kind": "user"|"internal"|"protocol", "message", "trace"}}`. A message
of kind `user` is shown as is.

**Binary arrays.** `{"$nd": {"dtype", "shape", "b64"}}` (little-endian, row-major). In WebView2 large ones come in a shared
buffer, with `at` (byte offset) in place of `b64`. `client.ts` decodes both into typed arrays. Float NaN means missing. Category codes arrive as u1 or i2 and
become Int32, with -1 for missing.

**Endpoints the UI calls** (`dashatlas/api/`): `app_info`, `datasets`,
`dataset_columns(id, columns)`, `dataset_import`, `dataset_remove`, `dashboards_list`,
`dashboard_load`, `dashboard_save`, `dashboard_delete`, `pick_path`,
`source_apps(app?)` (the projects of an app), `source_open(app, sample|path)`, `source_visuals(app, sample|path)`, and `ai_status`, `ai_ask`,
`ai_reset` (assistant, behind a flag), `canvas_ops(doc, ops, page, keep_going)` (the agent operations without a model). A C# or subapp host must answer these. `datasets` and
`dataset_columns` are the minimum for plots.

**Dataset meta** (`lib/data/types.ts` `DatasetMeta`): `{id, name, description, kind: table|grid,
rows, grid, source, case?, columns: [{name, title?, kind: num|cat|date, unit, labels, min, max}]}`. Dates
are epoch ms. Set `case` to the category column whose every label holds a full set of rows, such as the
simulation run: a tile that does not use that column then shows one run (the first that the shared filters
leave) and names it beside its title, so runs are never added together (`data.oneCase`, `Tile.svelte`;
`peek` in the agent layer does the same). `title` is what people read; when the host gives none, `lib/data/names.ts` makes one from
the name. Plot code writes `column.title` (or `label(column)`, with the unit) and uses `column.name`
only as a key: fixed colours, calculated columns, agent operations and saved documents.

**Dashboard document** (`lib/dash/model.svelte.ts` `DashDoc`; files in `samples/dashboards/`):
`{name, pages: [{id, name, layout: free|packed|layered, fit, widgets: [Widget]}], calc, filters,
palette, semantic, colors, sources}`. A widget is `{id, kind, x, y, w, h, title, subtitle, plot,
dataset, bind, opts, dataset2, bind2, where, limit, text, image, frame, hideTitle, locked, z,
origin}` on a 24-column grid, with rows of 30 px. This JSON is the unit the agent edits, so treat
its shape as an API.

**Axis domains.** Plots pad their data range with kit `padRange` (never across 0, fractions stay
in 0..1), and the linear scale rounds it with d3 `nice`. A host that draws its own axes next to
DashAtlas plots should follow the same rule so the two look alike.

**Plot definition** (`lib/plots/types.ts` `PlotDef`): `{id, name, group, glyph, blurb, roles,
second?, options?, interaction?, sample, build(ctx) -> Model}`. `Model` is
`{draw(g, w, h, view), hit?(x, y), pick?(selection), empty?, badge?}` (`badge`: a short reading that trellis
prints after a panel's title). A plot never fetches data. It gets
`ctx.col(role)`, `ctx.rows` (filtered rows) and `ctx.marked`.

**File sources**: `doc.sources` also lists imported files as `{app: "file", path, id, name}`. The
engine reads them under `id` when the dashboard opens (`ensure_file`); a dataset's `path` in its
metadata marks an import. What cannot be opened is listed in `missingSources`. Both engines do this.

**App sources** (`INTEGRATION.md`): a subapp offers `{datasets, visuals}`, where each visual is
`{id, name, plot, dataset, bind, opts, w, h}`. Reached by calls, it answers `dash_info`, `dash_manifest` and
`dash_columns`.

## Logic that exists twice (keep both copies in step)

The engine exists in Python and C#: `tests/test_csharp_parity.py` asks both the same questions. Table import rules are
in `dashatlas/tabletext.py` and `csharp/DashAtlas.Core/Import/`.

The agent layer (Python and C#) checks what the UI (TS) will draw. These must match:

| What | TS | Python | Guard |
|---|---|---|---|
| Plot roles and options | `lib/plots/*` registry | `dashatlas/plots.json` (GENERATED: `npm run catalog`) | regenerate after any plot change |
| Layout modes (free / packed / layered) | `model.svelte.ts` `arrangeList` / `settleList` | `canvas.py` `arrange_list` | `test_layout_modes_match_the_ui` |
| Live text `{{fn(col) \| fmt}}` | `widgets/common.ts` `LIVE`, `NUM_FORMATS`, `formatNum` | `canvas.py` `LIVE_RE`, `NUM_FORMATS`, `LIVE_FUNCS` | `test_live_text_formats` |
| Highlight / reference-line options | `registry.ts` `lookOf` | `canvas.py` `_check_column_opts` | `test_round3_highlight_refs_and_symbols` |
| Expressions (calculated columns) | `data/expr.ts` | `canvas.py` `EXPR_WORDS` | `test_filters_calc_and_colours` |
| Colour hues and aggregations | `charts/colors.ts` `HUES` | `canvas.py` `HUES`, `AGGS` | none: check by hand |

And between Python and C#:

| What | Python | C# | Guard |
|---|---|---|---|
| Tool names, descriptions, schemas, system prompt, word lists, options of tile kinds | `ai/*.py`, exported to `dashatlas/agent.json` (GENERATED: `python -m dashatlas.ai.export`) | reads `agent.json` | `test_agent_json_is_current` |
| What each operation does and says | `ai/canvas.py` | `DashAtlas.Core/Agent/Canvas*.cs` | `tests/test_csharp_parity.py`, "alike" tests |
| Copilot set-up | `ai/providers/copilot.py` | `DashAtlas.Copilot/CopilotAssistant.cs` | `test_copilot.py`, `CopilotTests.cs` |

## Seams to cut when refitting

- **Theme.** `chartTheme()` (`charts/colors.ts`) reads CSS variables (`--page`, `--surface`,
  `--ink`, `--ink-2/3`, `--grid`, `--axis`, `--border`, `--accent`, `--cat-1..8`, `--cat-other`,
  `--mark`, `--div-neg/mid/pos`, `--font-sans`) from `app.css`. Map the host's design tokens onto
  these names and every plot follows. Palettes (Basin, Jewel, Atlas), the domain colours
  (fluids, lithology, well type) and the colour maps are in the same file.
- **Domain conventions.** Plots carry their domain's drawing conventions in code, e.g. the log track's
  mnemonic table (`FAMS`, `LOG_TRACKS` in petro.ts), curve colours (`curveColor`, also the pressure keys
  pp / fg / mw / ob / hyd that `ppfgKey` in production.ts picks by curve name), lithology and fluid
  colours (`lithoColor`, `fluidColor`, `domainColors` in colors.ts). A host with its own mnemonics or
  colour standards changes these tables, not the plots.
- **Readings.** A plot says its result once, in its empty corner, in one of two kit forms: `callout` for a
  single line (Pickett's a · m · n · Rw, Hall's one-well reading) and `readings(g, th, box, title, rows, corner)`
  for a ranked list with line swatches (Lorenz coefficient, crossover Sw, Hall late / early slope, rate-cum EUR).
  The caller ranks the rows and picks the corner its curves leave free. A host restyling the readings changes
  these two functions.
- **App state.** `lib/state/app.svelte.ts` holds the theme mode, tint and view. The host can
  drive these.
- **Transport.** Swap or extend `client.ts` only. Nothing else calls the bridge directly.
- **Data.** `DataStore` (`store.svelte.ts`) is a singleton `data`. For a host with its own data
  layer, keep the `Column` shape (`types.ts`) and have `ensure(id, names)` load through the host.
- **AI provider.** `dashatlas/ai/providers/__init__.py` `Provider`
  (`turn(prompt, system, tools, execute)`, `reset`, `close`). `copilot.py` is one implementation
  and `scripted.py` is for tests. The tools the model sees come from the canvas ops
  (`ai/tools.py`; in C# `IAssistant` and `AgentTools`), so the provider can change without touching the ops. BYOK keys are named by
  env var only (`DASHATLAS_AI_BYOK_KEY_ENV`); never write a key to a file.
- **Skill.** `ai/skills/dashatlas-canvas/SKILL.md` is the agent's manual for the CLI ops. If the
  op names or the document shape change, update it; blind tests showed agents follow it closely. Keep its header plain
  YAML: with a colon and a space inside an unquoted value the runtime drops the skill without a word.

## Using a plot without the data engine

`PlotView.svelte` loads data through `data.ensure`. For a subapp that already holds its arrays,
build the context yourself and call the plot directly:

```ts
import { PLOTS, lookOf } from '$lib/plots/registry';
import { chartTheme } from '$lib/charts/colors';
import { drawModel } from '$lib/plots/kit';
const def = PLOTS['line'];
const cols = { x: dateColumn, y: [rateColumn], series: wellColumn };  // Column objects (types.ts)
const all = Int32Array.from({ length: n }, (_, i) => i);
const side = { ds: 'mine', rows: all, marked: null,
  col: (r) => [].concat(cols[r] ?? [])[0], cols: (r) => [].concat(cols[r] ?? []) };
const dflt = Object.fromEntries((def.options ?? []).map((o) => [o.key, o.default]));
const theme = { ...chartTheme(), look: lookOf(myOpts) };  // look: highlight and reference lines
const model = def.build({ ...side, second: null, theme, opt: (k) => myOpts[k] ?? dflt[k] });
const msg = drawModel(model, ctx2d, width, height, { zoom: 1, px: 0, py: 0, yaw: 0, pitch: 0 });
// msg: the empty-state text the plot drew, if any
```

`PlotView.svelte` does the same with more care (palette via `themed()`, fixed category colours,
`refData` for statistical reference lines, device pixel ratio): copy from it when in doubt. Hover
and marking come from `model.hit` and `model.pick`.

## Checklist for a port

1. Build and test as is first: `HANDOFF.md` "Commands" (svelte-check, build, pytest, e2e).
2. Choose the cut (above). Copy the layers whole; do not cherry-pick files from inside a layer.
3. Map the theme tokens. Run `node tests/e2e/shot.mjs --view library` in light and dark to see
   all 58 plots.
4. Answer the endpoints from the new host. Point the e2e harness at it
   (`--backend` / `--bridge` exist for a .NET backend over WebView2-style messages).
5. Keep the TS and Python copies in the table above in step, and regenerate `plots.json`.
6. Keep the standing rules: no port and no localhost, no GPU, large-field performance, little
   text on pages.
