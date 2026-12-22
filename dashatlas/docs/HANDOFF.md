# DashAtlas: handoff

State of the work and how to pick it up. Read this first in a new session.

The user plans to refit these pieces into their own host app and subapp library (2026-12-19).
`PORTING.md` maps the layers, the contracts, the logic that exists in both TS and Python, and
the seams to cut. Keep it current with every change to a contract.

## What DashAtlas is

An interactive subsurface dashboard (Spotfire-like): a large plot library, a blank canvas you fill
with plots, text, KPIs, tables, cross tables and filters, with data binding, shared filters and
linked marking. Visuals and data from LogAtlas and SimAtlas are drawn as native plots. Two
hosts are planned:

- **Python + Svelte** (`python -m dashatlas`; pywebview desktop, stdio bridge for tests). Also
  meant to be usable directly inside a subapp (a SimAtlas "Dashboard" view).
- **Windows C# module** inside the user's own WPF host app, which hosts other Svelte subapps.
  DashAtlas pulls data and visual specs from those subapps. Built in `csharp/`; see `CSHARP.md`.

Standing rules:

- No port and no localhost: JS bridge and stdio only.
- Performance at large-field scale.
- Little text on pages; visuals first.
- Nothing may need a GPU (all canvas 2D; 3D is CPU-projected).
- One palette theme per dashboard.
- Never run whole apps inside DashAtlas, only their data and visuals (user decision, 2026-12-19).

## Done

| Step | What | Commit |
|---|---|---|
| 1 | Python engine (`@endpoint` registry, nd encoding, envelopes), column store, 19 synthetic sample datasets | 89483ef |
| 2 | Frontend shell, data engine (filters, marking via link columns, calculated columns), plot kit, basic and uncertainty plots, e2e harness | 48f7c9e |
| 3 | Petrophysics, production, spatial and 3D plots (47 in all); 6 validated palette themes, per-plot colour map, fixed category colours | f23ae61 |
| 4 | Canvas editor: 24-column grid, drag to move, edge and corner resize with live reflow, palette (click or drag), properties panel, dashboard settings, pages, undo/redo, save; widgets; example dashboards; `plots.json`; smoke test | (DashAtlas 4) |
| 4c | Plot design review: refreshed visual language in `kit.ts` (axis titles, grid rules, direct labels, marker density, filled cell maps) | dca730f |
| 4d | Canvas freedom: page layouts free / packed / layered (+ fit to window), sections that carry tiles, headings, live text `{{sum(col)}}`, images, tile frames / title bars / locks, multi-select, align, nudge, copy / paste, right-click menu; `tests/e2e/canvas.mjs` | c94edc7 |
| 4e | Agent layer: canvas ops for all of the above, `find` (reuse -> template -> new), app visuals, custom plot type (spec of point/line/area/bar/rect/text/rule layers), CLI `python -m dashatlas canvas`, skill, render; assistant providers (Copilot SDK, scripted), service, endpoints | ff91b59, 6d69fa3, 71610f4 |
| 6a | UI/UX review fixes (`../docs/ui-ux-review.md`, ids D-1 to D-13): **Data page** (`views/data/DataView.svelte`: list, columns, rows, import, reload, remove), imported files recorded in `doc.sources` as `{app: "file", path, id, name}`, undo / redo buttons and a dropped tile as one step (`dash.asOne`), a question before unsaved work is replaced, panels that fold on a narrow window, a marking mode on maps and 3D, reference-line rows (`RefsEditor.svelte`), quiet text and accent buttons at 4.5:1 or better (`--ink-3`, `--on-accent`). Test: `tests/e2e/workflow.mjs` | this commit |
| 5e | Plot round 2, focus and annotation: **highlight** on every plot with a category role (`options.highlight`: labels, comma separated; `colorer` greys the rest and reports `focus`; line draws grey context under the named series and names them at their ends, bar values the highlighted bars, scatter / map / section draw context first and label only the highlighted); line `endvalues`; **reference lines and bands** on every plot with axes (`options.refs`: value, date, mean / median / P10 / P50 / P90 / min / max, or a [from, to] band; `frame()` resolves them from `AxisSpec.vals` or the bound column the axis is titled by, draws bands under the data and lines / labels over it through `drawModel`; a value up to 60 % past the data widens the axis, further off it is flagged at the edge); **well symbols** (`symbol` role on map, section, 3D scene: oil, gas, oil+gas, water, injectors, dry / P&A, shut in, exploration, planned; `wellKind`, `wellSymbol`, `wellSymbols`; legends beside a colour ramp); trajectories sample gets `type`; `add_widget` fills only the *required* roles from a plot's sample (no colour nobody asked for); `LOOK_HELP` in `describe_plot`; tests | 02e030d |
| 5d | Plot round 2, trellis and tables: **trellis for every 2D plot** (`options.trellis`: a category column; `lib/plots/trellis.ts` builds the plot per category, one shared legend through `theme.legendSink`, hover and marking per panel, up to 24 panels, each panel on its own scales); **tables** with `bars` (in-cell bars) and `spark` (trend column joined on a shared category column); option type `column` (props select); validation in `canvas.py` (`_check_column_opts`, `_check_table`, `TABLE_HELP`); tests | 723c0cd |
| 5c | Plot round 2, ten tier-1 plots: `pareto`, `bullet`, `dumbbell`, `ridgeline`, `cashflow` (`lib/plots/compare.ts`) and `typewell`, `daysdepth`, `vpc`, `shf`, `section` (`lib/plots/subsurface.ts`); sample datasets `plan` and `cashflow`; stacked panels share x through `minLeft` / `yAxisWidth`; `find` tries each plot's own sample dataset with its curated binding, new synonyms, ranking needs favour sorted bars; CLI `new` takes `{"name"}` | d8bc580 |
| 5b | Plot round 2, marks and tile anatomy: stacked areas translucent with a solid top line, thinner bars (64 % of the band, at most 44 px; 28 px each in a group), tile title 13 px / 600 with an optional **subtitle** (props panel; `subtitle` on add / update ops), tabular numerals in tiles, soft card shadow (none in dark), quieter grid; `render --theme dark` | 5cfdf65 |
| 5a | Plot round 2, colours: palettes v2 (**Basin** default, Jewel, Atlas + re-orders; each with its own warm / cool / neutral tint of page and inks), **domain colours** (gas red, oil green, water blue, injection light blue, condensate orange, neutral grey for unknown / exploration; lithology shades for facies columns) with a dashboard toggle and `set_theme(domain_colors=)`, **auto colour maps** by property (depth, water, gas, oil, porosity, perm / pressure), label ink picked from the fill's luminance, heat-map labels with one shared precision | ceabe17 |
| 4h | Template sweep fixes (part of run 3): probability plot clipped to its area and reaching the data's tails, category labels on two staggered rows when they do not fit, formation-top labels spaced wider, many-series line legend folds to "Other", `DASHATLAS_INDEX` env for e2e/render against a side bundle | 0be989e |
| 4g | Blind-test run 2 fixes: `peek`, bins by width / anchor, bare-word args, KPI change chip, filter marker, producer / injector type, assistant opens sources | 1f1db8e |
| 4f | Blind-test run 1 fixes: per-tile `where` filters, KPI formats and distinct, axis titles and legend off on every plot, persistent sources, atomic batch, `describe_widget`, calc kinds and natural labels, bin centres, bar colours, assistant panel | 7945c73 |
| 4b | Whole-app tiles removed. **Visuals from apps**: `source_visuals(app, sample)` opens a SimAtlas / LogAtlas project once and returns plot specs on its datasets; palette "From apps"; `doc.sources` reopened by `dashboard_load`; example `from-apps` | (DashAtlas 5) |

## Next, asked 2026-12-19 (user's words: "The design review we recently did may be applied to the other apps as well? And there are still some improvements to be made - the log track looks super generic for example")

1. **Log track redesign: DONE.** `logtrack` (petro.ts) is a composite log:
   - Curves are grouped into tracks by mnemonic (`FAMS`, `LOG_TRACKS`): GR / SP / caliper, then depth (with the facies
     strip), resistivity on a log grid (deep solid, medium dashed, shallow dotted), RHOB + NPHI with a crossover fill,
     sonic, VSH, PHIE with bulk volume water (oil between PHIE and BVW, water below), SW (hydrocarbon 1-SW, water),
     permeability; other curves get a track each.
   - Each curve has a header row: name, unit, a scale bar in its colour and dash, and the scale ends.
   - The depth column has major and minor ticks. The tracks touch; header cells sit on surface-2.
   - Tops run across all tracks, with names in a "Tops" column that tints each zone.
   - Fills use the lithology and fluid domain colours (neutral when those are off), pre-blended with the surface so
     dense logs do not stack. Curve colours: `curveColor` and `lithoColor` in colors.ts (the resistivity trio and the
     density/neutron pair pass the palette validator in both modes).
   - Option `layout: separate` gives one curve per track.
   The user then said (their words): "Nice! This type of plot-specific design should probably be done for all of
   them!" -> the plot-by-plot pass below.
2. **Plot-by-plot domain design pass (all 58 plots): DONE.** Each plot drawn the way its domain draws it, with the
   log track as the bar. In order (domain plots first; one commit per plot or small group; render light and dark;
   update `describe_plot` help and the skill when options change):
   - `correlation`: DONE. Header cell per well (name, curve, scale bar), GR lithology ramp fill, depth minor and
     major ticks, zones tinted from each top to the next inside the wells and across the gaps, a dashed "Datum" line
     when flattened, TD under each well, top names in a right column (inside the last well that has a top otherwise).
   - `ndx`: DONE (CP-1 lines and p.u. ticks were there): gas and shale direction arrows in the empty lower left.
   - `pickett`: DONE: iso-SW lines were there; a chip with a, m, n, Rw top right.
   - `poroperm`: DONE (Winland lines were there): the fit's equation as `log k = a + b φ` with r², lower right; a
     fit per facies reads as a ranked readings block. In every scatter now (`buildScatter`): a fit per colour group
     spans only that group's data, fit lines are haloed so they read over their own points, the reading goes in
     `eqCorner` with the symbols `eqNames`. Sample turns the exponential fit on.
   - `mn`, `buckles` already drew and named their mineral points / BVW hyperbolas. `ternary`: DONE: the small
     quartz-rich Folk fields Q, SA, SL named just outside the edges (Ar, LA, FL, Li were inside).
   - `pressuredepth`: DONE: each fluid's zone (contact to contact) tinted, its gradient solid there and dashed
     beyond, labelled with the density it means (g/cc), a hydrostatic line from sea level (sea water 1.025 g/cc;
     option `hydro`, for bar/m, psi/ft, kPa/m, MPa/m only).
   - `relperm`: DONE. One rock type: curves in phase colours (krw water, kro oil, krg gas), Swc and 1-Sor lines,
     the mobile range shaded, the crossover marked with a wettability reading (Craig: Sw > 0.5 water-wet). Several
     rock types: rock-type colours, phase by dash, crossover dots and a ranked "Crossover Sw" block.
   - DONE on the way: `probit` y labels no longer clipped (`minLeft`); `chan` small multiples put the verdict
     after the panel title (new `Model.badge`, printed by trellis); `where` accepts `in` / `value` / `eq` /
     `labels` for `values`, and names unknown keys (an agent's `{"col", "in": [...]}` was refused misleadingly).
   - `decline`: DONE: EUR = Np (history, trapezoids) + remaining (the fit from the last month to the limit or the
     horizon; before, it integrated the fit from the peak), a bold EUR reading top right with Np, remaining and the
     Arps type (exponential b < 0.05, harmonic b > 0.95), a History | Forecast divide, the economic limit line and
     the abandonment date where the forecast meets it (sample: limit 10). `ratecum`: DONE: the rate limit line, an
     EUR point where each extrapolation meets it, a top-right EUR reading for one well, a ranked EUR block for
     several. `typewell` already had P10/P50/P90 over faint wells. `pz`: DONE: an `abandon` option (Abandonment
     P/Z, sample 60) with the recoverable gas and RF, Pi/Zi at the intercept, produced so far as % of GIIP.
     New kit helper `readings()` (the ranked block); Lorenz, relperm and Hall now use it.
   - `hall`: DONE: early vs late slope (first / last 40 %) read as plugging (> 1.15), fracturing (< 0.87) or steady;
     one well draws both slopes and a callout, several wells a ranked block lower right.
     `wctcum`: DONE: a "WCT limit 95 %" line unless the tile sets its own refs (95 when the column is in %).
     `spider`: DONE: up to 8 parameters named at their line ends (`buildLine(ctx, area, nameUpTo)`).
   - `depthprofile`: DONE: pressure curves by name in drilling colours (pore pressure red, fracture blue, mud weight
     orange, overburden near-ink dashed, hydrostatic grey dashed; `ppfgKey`, CURVE keys pp / fg / mw / ob / hyd),
     x titled "Equivalent mud weight" for sg / ppg, the window grey and named "Mud window" where widest, a half
     casing schematic right of the plot with shoes where the mud weight steps (option `shoes`: depths, or none).
     `daysdepth`: DONE: the subject's flat time (< 10 m/d) shaded, a shoe and "section · depth" at each phase end,
     a lower-left reading (days to depth, flat time %, offsets' P50 days to that depth, ahead / behind).
   - `contour`: DONE: ink isolines over the bands, index contours (every 5th, or 2nd with few levels) heavier and
     labelled. `stereonet`: DONE: Schmidt net, 10° great and small circles (30° stronger); pole density by the
     exponential Kamb method (Vollmer 1995, as mplstereonet: σ units, uniform reads 3σ), grey bands from 4σ every
     2σ (wider with dense data; option `density`, 30+ poles); density maxima (≥ 6σ and 12 % of the peak, 15° apart,
     up to 6) crossed and named by their plane, dip/dip direction; a set's mean plane (great circle and square
     pole in its colour) only when the set is concentrated (resultant length ≥ 0.9), so two conjugate clusters in
     one set get no false mean. `rose`: DONE: ring values in % of the azimuths, along the emptiest sector; n and
     the peak sector lower left. `variogram`: DONE (points were sized by pairs): sill line and range drop named
     where they are, nugget marked when > 0; a range at the search limit reads "Range ≥" (still rising: a trend
     or a range beyond the lags).
   - `map`, `section`, `scene3d` already had north arrow, scale bar, labelled contours, filled section and the
     vertical exaggeration; no change.
   - `cdf`: DONE (P90 / P50 / P10 drop lines were there): the mean as a ▲ on the axis and a "Mean · P10/P90" reading
     in the free top corner (right for exceedance, left for cumulative). `fan`, `tornado`, `tornadomc`, `cashflow`,
     `waterfall` already had their bands, end labels, base line, payback and maximum exposure; no change.
   - `probit`: DONE: dashed P90 / P50 / P10 lines (at 10 / 50 / 90 % cumulative) named at the right; one series reads
     its three values lower right, several a ranked P50 block there. `timeline`: DONE: zero-length activities are
     milestone diamonds named to their right; a "Today" line when today is in range (option `today`: a date, or none).
   - Basic plots: DONE, reviewed on a board of all 15 from their samples (bar, line, area, histogram, box, violin,
     heatmap, pareto, bullet, dumbbell, ridgeline, parallel, corrmatrix, splom, treemap); the marks pass already
     covers them. One fix in the kit: band names that do not fit even on two staggered rows are set upright (up to
     70 px, at most 30 % of the tile height), so 20 wells read "A-01" ... and not "A-…".
   - The pass is complete. Every reading uses `callout` or `readings` (PORTING.md "Readings").
3. **Apply the plot design review to LogAtlas and SimAtlas (first pass DONE in both: simatlas HANDOFF step 13, logatlas HANDOFF "Plot design like DashAtlas")** (`plot-review-proposal.md` steps 1 and 3: Basin palette,
   domain colours for fluids / lithology / well type, lighter marks, tile anatomy, highlight, reference lines, well
   symbols). Each app has its own chart code (`logatlas/frontend`, `simatlas/frontend`); port the ideas, not the
   DashAtlas files, unless the apps move to the shared kit. Check each app's own HANDOFF first.

## In progress / next, in order

0. **Plot round 2: APPROVED, DONE (steps 1-3)** (user, 2026-12-19: "Go with your recommendation. Colors could also be an option?").
   - Plan and research: `docs/plot-review-proposal.md` (tier 1–3 new plots, look review, L1–L9).
   - Order of work, as approved:
     1. Restyle the existing plots. Done: L1 domain colours, L2 auto colour maps, L8 palettes (row 5a).
        Done: L4 marks, L5 tile anatomy, L6 chrome (row 5b). Left from L5: a compact legend on the header line when it fits.
     2. Tier-1 new plots. Done: the ten plots (row 5c), catalog, `find`, skill, `plot-library.md`.
        Done too: trellis for every plot, table bars / sparklines (row 5d).
        Open: shared scales across trellis panels (each plot computes its domain from its rows; it would need a
        `domainRows` on the context).
     3. Done: L3 highlight, L7 annotations (reference lines / bands, last values, one callout style), L9 well symbols (row 5e).
        Open: highlight on box / violin categories (they colour through `colorer` only when a colour column is bound).
   - Colours stay a user choice: palette per dashboard (Basin / Jewel / Atlas and re-orders) and the domain-colours toggle.
     System font with tabular numerals.
   - Look test: `look.json` mock of 12 tiles, rendered with `dashatlas canvas look.json render`; compare before and after each step.

1. **AI / agent layer (task 14): ACTIVE again** (user, 2026-12-19: "its key that all this is exposed to the agent").
   The user wants agents to follow the order **reuse an app's visual -> use a library plot as a template -> make a new custom plot**.
   - `ai/canvas.py`: every op, validated; errors list the valid choices.
     - `find(need)` returns `1_reuse`, `2_template` and `3_new`, each candidate with the exact call.
     - Matching is by terms, synonyms (`_SYN`) and role meaning (`_ROLE_SYN`, `_role_terms`).
     - `add_app_visual` records `doc.sources`; `origin` on a tile is `app:<app>/<sample>/<visual>`, `library` or `custom`.
     - `check_spec` / `add_custom_plot` mirror `lib/plots/custom.ts`. Keep the two in step.
   - `ai/cli.py`: `dashatlas canvas FILE OP 'json'` (the venv's console script; `python -m` works except from the repo root), plus `ops`, `batch` (all or nothing), `render out.png [--page N]`
     (runs `tests/e2e/shot.mjs` with a temp `DASHATLAS_HOME`), `new` and `install`. The current page is kept in `doc.page`.
   - `ai/sources.py`: a disk cache of each source's listing (`<home>/cache/sources`).
   - The skill is `ai/skills/dashatlas-canvas/SKILL.md`, the only guide the blind-test agents get.
   - In-app assistant:
     - `ai/tools.py` (op -> tool schema).
     - `ai/providers/copilot.py` and `scripted.py`. The Copilot one is tested with the real SDK and runtime and a scripted stand-in
       for the model (`tests/test_copilot.py`); no real model has answered it yet. The SDK is `microsoft-copilot-sdk` 2.0.x (extra
       `assistant`). Never install `github-copilot-sdk` beside it: the old package overwrites the same `copilot` folder.
     - `ai/service.py`, `api/endpoints_ai.py`, and `views/dashboard/AiPanel.svelte` (chat, op chips, one undo step).
     - Env: `DASHATLAS_AI=off|auto|copilot|scripted`, `DASHATLAS_AI_MODEL`, `DASHATLAS_COPILOT_CLI`, BYOK `DASHATLAS_AI_BYOK_*`.
   - Blind tests: an agent gets only the skill and a task, builds a dashboard, and reports. Two runs on two different models, one at a time.
     Work dirs: `/tmp/claude-0/s/658808543028/scratchpad/blind-*` (temporary). Findings and fixes are in "Blind tests" below.
2. **C# version (task 11).** Built 2026-12-22, see `docs/CSHARP.md`: Core, Copilot, Stdio, Wpf, Demo, Tests in `dashatlas/csharp`.
   - Done and tested here: the engine (parity test against Python), the page on it (all e2e suites), sub-app adapters,
     host events, shared buffers; the agent operations (`Core/Agent`, `canvas_ops`, the `canvas` command line) and the
     assistant over the Copilot SDK (`DashAtlas.Copilot`, real runtime, stand-in model).
   - Not in C#: `render` on the command line (it needs a browser; a WPF host could use `CapturePreviewAsync`).
   - Compiled but never run: `DashAtlas.Wpf` and `DashAtlas.Demo` (Windows only). The checklist is at the end of `CSHARP.md`.
   - The user has not said how their host talks to its sub-apps. The adapters are generic; ask before tailoring them.
   - .NET 8 SDK is at `/root/.dotnet` (in this container; otherwise `apt-get install dotnet-sdk-8.0`).
3. **Integration docs and wiring.**
   - `docs/INTEGRATION.md`: the subapp contract is `dash_manifest` returning
     `{datasets, visuals: [plot specs]}` plus `dash_columns`. No subapp UI is loaded.
   - Matching endpoints in simatlas and logatlas.
   - A SimAtlas Dashboard view hosting DashAtlas in-process.
4. README, root README app table, final screenshots.

## Blind tests (agent builds a dashboard from the skill alone)

Task given to each agent: "Synthetic field – history review", built from the SimAtlas sample `synthetic`.
- Page Field: a heading, KPIs, field oil rate and water cut by run, a SOIL map and a live sentence.
- Page Wells: rates per well, water cut vs cumulative, wells ranked by cumulative oil, and a binned i/j heat map of the oil-saturation drop.

The heat map needs a calculated column plus a custom `rect` spec, so all three steps get exercised.

- **Run 1 (larger model): passed.** About 80 commands. It followed the order:
  - reuse: field rate and water cut by run, the SOIL map, well rates, water cut vs cumulative;
  - template: a sorted horizontal bar ranking;
  - new: a custom rect + text heat map (the template heat map could not sort the calculated categories).

  Both pages fit one screen and read well. Gaps it reported, and their fixes:

  | Gap | Fix |
  |---|---|
  | `python -m dashatlas` fails from the repo root (the folder hides the package) | the skill uses the console script `.venv/bin/dashatlas canvas`, which works anywhere |
  | datasets opened by `list_app_visuals` unknown in the next command | `ApiSources.opened()`: cached listings are loaded by `canvas_for`; a tile on a source dataset records the source |
  | `batch --keep-going @file` took the flag as the JSON; batch not atomic | `_flags()`: the JSON is the first non-flag word; a failing batch saves nothing and names the step |
  | well visuals of a multi-run store mix the runs; no per-tile filter | `Widget.where` (a tile's own filters, on top of the shared ones): store `rowsWhere`, PlotView / widgets, the tile header chip, the "This tile only" editor; `where` on every add / update op; multi-run well visuals bring `run = <first>` |
  | calc column with `if(..., 'a', 'b')` typed wrongly; no labels | `calc_kind()` follows the evaluator; literal labels listed; the app orders calculated labels naturally |
  | axes show technical names; legends cannot be hidden | common options `xtitle`, `ytitle` (`none` hides) and `legend: off` on every plot, through `ChartTheme.look` in `frame()` |
  | KPI: no format, no count of wells, no describe op | KPI `format` (int / dec1 / dec2 / pct / compact), `unit`, `caption`, agg `distinct` on category columns; `describe_plot` takes a tile kind |
  | `find` ignores app/sample for templates; no ranking; no KPIs | templates bound to that app's datasets; ranking words sort bars desc (horizontal); headline needs propose KPI tiles |
  | binned text / points drawn at the bin's lower edge | bin centres; value labels sit above bars (right of horizontal ones); `{agg: count}` text needs no field |
  | library bar coloured by its own category draws hairlines, ignores fixed colours | one bar per category in its colour (colourer slots, fixed colours) |
  | `describe_widget` missing; `get_dashboard` dropped x = 0 and the page layout | `describe_widget` added; positions always shown; pages carry layout, fit, rows, and the dashboard its sources |
  | heading subtitle cut at 24x2 | the skill says: 2 rows, 3 with a subtitle |

- **Run 2 (smaller model): passed, in about 15 commands** (run 1 took about 80): the fixes above
  removed most of the friction. Reuse for the field-by-run lines, the SOIL map and both well
  plots; templates for the three KPIs (`distinct` wells, `where run = base`) and the sorted bar
  ranking; new for the binned `rect` heat map on a calculated column. Gaps it reported, and fixes:

  | Gap | Fix |
  |---|---|
  | `describe_plot kpi` (no JSON) refused | a bare word fills an op's first required argument |
  | `rename_page` needed `page` | `rename_page(name, page=None)`: the current page |
  | `bin` is a count only, so "blocks of 15 cells" had to be computed | `bin: {"step": 15}` (edges on multiples, last bin closed) and `"anchor": 1` for 1-based indices; ticks on the edges |
  | KPI chip "▲ 0.0%" unexplained | tooltip "change from the previous step (date)"; the difference for count / distinct; option `delta: off` |
  | filter text in tile titles noisy ("WOPR 0.001–11,252") | a small filter marker with the filters in its tooltip; open range ends stay open (≥ / ≤) |
  | live `sum()` of a cumulative column adds every step | the skill explains `last()` with `where`; `peek` computes a KPI's or live value's number to check it |
  | injectors take the colour slots in well oil plots | SimAtlas well data has a `type` column (producer / injector); oil visuals keep producers |
  | no way to verify a KPI | `peek(dataset, value, agg, x, at, where, by)` on the engine's data |
  | page 1 not filled, live sentence at the bottom | the skill: `fit: true` for one-screen pages, the sentence under the KPIs |

  Also found while checking: the in-app assistant's app visuals said `No dataset ...` (the
  agent knows sources from cached listings): `ai_ask` now opens the doc's sources in the engine
  and the panel refreshes the dataset list; the e2e test checks the tile draws.

### Run 3 (smaller model, templates): open fixes, do these next

**Progress (2026-12-19, commit after 0d7148d): items 1-5 DONE.**
- 1: `find` domain synonyms (injector, coning, fracture, lithology, composition, relative, contact / rft, giip,
  schedule, mud window, sensitivity, bridge, archie, heterogeneity, water -> wor); a plot the need names (score >= 2)
  tries every dataset; datasets and app sources the dashboard already uses rank first; reuse candidates from another
  source carry a `note`; `validate` returns `notes` for a page mixing sources.
- 2: field / total needs propose `scope: "all"` (without the sample's `well`); add / update of a one-well decline
  titled as the field or a total returns a `note`.
- 3: `chan` with no well chosen and none marked shows the wells with most water as small multiples (`top`, default 6),
  each with a verdict (WOR' rising: channelling / falling: coning); sample no longer fixes a well.
- 4: bar coloured by a per-category property (well -> platform) colours whole bars (no grouped gaps); rank needs
  propose `top` (15, or the number in "top 10").
- 5: CLI `help OP` (a plot id gives its description), no traceback when piped into `head`.
- 6: live text formats `{{mean(PHIE) | pct}}` (the KPI format names; `formatNum` in `widgets/common.ts` is shared with the KPI);
  the skill says `where` works on text tiles.
- 7: KPI caption wraps to two lines; no change shows a plain "=".
- 8: `render` returns `empty_tiles` [{id, title, message}] (+ a `note`) for tiles that drew an empty state. How: kit
  `message()` records the text, `drawModel()` returns it (trellis panels pass `report=false`, so one empty panel does
  not flag the tile), PlotView sets `canvas[data-msg]`; Tile / Crosstab placeholders carry `data-msg` too; `shot.mjs`
  prints `EMPTY id<TAB>title<TAB>msg` lines on stdout and `cli._render` parses them. Test `test_render_lists_empty_tiles`
  (skipped without node).
- 9: kit `padRange(lo, hi, pad)` (used by `extent`, `extentOf` and custom-spec axes): padding never crosses 0, and
  data inside 0..1 stays inside 0..1 (SW no longer runs to 1.5). The scatter clip reaches a marker past the plot edge,
  so points on those limits draw whole.
- 10: `correlation` takes its depth range from the logs (tops only when no logs) and leaves out tops outside it;
  `logtrack` and `correlation` size the depth gutter to the widest tick label (`depthGutter` in petro.ts), so the
  rotated title no longer collides.
- 11: Lorenz: the coefficient is said once, in a ranked block lower right (the curves lie above the diagonal), with
  swatches; the legend is left out when that block names every curve.
**Run 3 fixes all done.** Next: the user's two asks below ("Next, asked 2026-12-19").

Task: a two-page "Subsurface technical review" (petrophysics; production and pressure) that has to use many
library templates. Result: validated, about 80 commands, the order reuse -> template -> custom was followed,
and the renders are good overall. Its dashboard and renders are in the session scratchpad (`blind-sonnet2/`); the
task prompt is the run 2 prompt with that task. Only the plot fixes in row 4h are done. **Still open, in order:**

1. `find`:
   - datasets are ranked by the need words alone, so "lorenz flow capacity heterogeneity" finds no dataset that binds. Also try each plot whose name matches (score >= 2) on its sample dataset and every pool dataset;
   - `_SYN` needs domain words: injector / injectivity / injection -> hall, inj; coning / channelling -> chan, wor; fracture / orientation / strike -> rose, stereonet; lithology -> ndx, mn; composition / thin section -> ternary; relative -> relperm; contact / rft / gradient -> pressuredepth; giip / material -> pz; schedule / rig / gantt -> timeline; window / mud -> depthprofile; sensitivity -> tornado, spider; bridge -> waterfall; archie -> pickett; heterogeneity -> lorenz;
   - boost datasets and sources the dashboard already uses, and mark reuse candidates from another source (Volve logs next to synthetic engine KPIs mixed two fields with no warning); `validate` could note a page that mixes sources.
2. `decline` "field" need: propose `options.scope: "all"` when the need says field / total, and title the tile with the well when the scope is one well (the agent's "field" tile showed well A-03).
3. `chan` shows one well: support several wells (small multiples, or the top N by water) so "do any wells show coning" can be answered.
4. `bar`, colour by a per-category property (platform of a well): colour whole bars, not grouped slots with gaps. A rank need should propose `top: 15`, horizontal, sort desc.
5. CLI:
   - `help OP` (the args and doc of one op; for plots, point to `describe_plot`);
   - catch `BrokenPipeError` (piping to `head`).
6. Live text:
   - number formats (`{{mean(PHIE) | pct}}`; the same names as the KPI `format`);
   - the skill should say that `where` applies to text tiles too.
7. KPI: the caption plus date is clipped (wrap it to 2 lines); the "= 0" chip on a count reads oddly (show "=" only).
8. `render` problems: report tiles that draw a message ("No rows", "Bind ...", "No dataset") so agents see empty tiles.
   Idea: `message()` / `need()` in kit set `data-msg` on the canvas, and shot.mjs lists them.
9. Custom point plot axes pad too far (-500..3,500 for 0..3,000; 0..1.2 for 0..1): do not pad below 0 for data that starts at 0.
   The generic scatter shows SW 0..1.5 too.
10. LogAtlas visuals:
    - `correlation` spends its depth range on shallow tops (0..2,500 m with logs at 2,700..3,000): use the log depth range and leave out tops outside it;
    - the `logtrack` y title "md (m)" collides with the tick labels.
11. Lorenz legend "Lc 0.70": say "Lorenz coefficient" once.

## Layout

```
dashatlas/
  dashatlas/            Python package
    api/                core.py (endpoint registry), endpoints_data.py, endpoints_sources.py
    ai/                 canvas.py (validated ops, find, custom specs), cli.py (dashatlas canvas), sources.py,
                        tools.py, config.py, service.py, providers/ (copilot.py, scripted.py), skills/dashatlas-canvas/SKILL.md
    api/endpoints_ai.py ai_status, ai_ask, ai_reset, canvas_ops
    agent.json          GENERATED: python -m dashatlas.ai.export (texts, tables and tool schemas the C# engine reads)
    store.py synth.py dashboards.py encoding.py bridge_stdio.py app.py __main__.py
    plots.json          GENERATED from the TS registry: cd frontend && npm run catalog
    samples/datasets/   19 synthetic datasets (column store)
    samples/dashboards/ example dashboards (field-overview, petrophysics, uncertainty, subsurface, from-apps)
    web/index.html      GENERATED single-file UI: cd frontend && npm run build
  frontend/src/
    lib/plots/          kit.ts (shared drawing), basic/uncertainty/petro/production/spatial.ts, custom.ts (spec plot), registry.ts, PlotView.svelte
    lib/dash/model.svelte.ts   dashboard document + editing ops (grid, settle, preview, undo)
    lib/data/store.svelte.ts   datasets, filters, marking, calculated columns (expr.ts)
    lib/widgets/        Text, Kpi, Table, Crosstab, Filter widgets + common.ts
    views/dashboard/    DashboardView, Canvas (drag/resize), Tile, Palette, WidgetProps, DashProps, GroupProps, AiPanel
  tests/                pytest (python API); e2e/ harness.mjs, smoke.mjs, shot.mjs
  docs/                 HANDOFF.md (this), PORTING.md (refit into another host), INTEGRATION.md (app sources), plot-library.md (research)
```

## Column names people read (2026-12-22)

- `lib/data/names.ts` turns a column name into a title: `oil_rate` → "Oil rate", `cum_oil` → "Cumulative
  oil", `hcpv` → "HCPV". Names with a capital (`GR`, `WOPR`) stay. Add words to `WHOLE`, `WORD` or `LEAD`.
- A dataset can set its own: `Column.title` in `store.py` (`num(..., title=)`), `title` in the metadata.
  The SimAtlas source does this from SimAtlas's own vector labels and also writes units as `Sm3/d`.
- In plot code write `column.title` or `label(column)`; inside a sentence use `midTitle(column)`.
  `column.name` is only a key. The options `xtitle` / `ytitle` still win.
- Plain `<select>`s take their look from the `select` rule in `app.css`.

## Several simulation runs in one dataset (2026-12-22)

- A decline curve of a SimAtlas well used to add its three runs together. A dataset now names its run
  column as `case` (`Dataset.case` in `store.py` and `Dataset.cs`; the SimAtlas source sets it).
- A tile that neither uses nor filters that column shows the first run and names it beside its title
  (`data-case`). A table without chosen columns still lists all runs. `peek` and `describe_dataset` follow.
- A second dataset on a plot (`dataset2`) is not reduced to one run by its own `case`.
- `decline`: the axis covers the producing life; a well with three or more idle dates at the end reads
  "Stopped" with no forecast; the reading takes the corner with the fewest marks.
- Legends: items that do not fit beside a colour bar go under it (`underRamp` in `kit.ts`).

## Commands

Run Python from `/tmp` or `dashatlas/`, not the repo root (the logatlas namespace shadows it).
The shared venv is `/home/user/AppRepo/.venv`, with dashatlas, simatlas and logatlas installed
editable.

```
cd dashatlas/frontend && npm run check && npm run build     # svelte-check --fail-on-warnings, single-file build
cd dashatlas/frontend && npm run catalog                     # regenerate dashatlas/plots.json after plot changes
cd /tmp && /home/user/AppRepo/.venv/bin/python -m pytest -q /home/user/AppRepo/dashatlas/tests
cd dashatlas && node tests/e2e/smoke.mjs                     # examples render, drag/resize, palette, undo, marking
cd dashatlas && node tests/e2e/canvas.mjs                    # layouts, multi-select, align, copy/paste, sections, live text, images
cd dashatlas && node tests/e2e/workflow.mjs                  # everyday work with real clicks: data, undo, unsaved, marking, narrow window
.venv/bin/dashatlas canvas /tmp/w.json find '{"need": "oil rate per well"}'   # agent CLI (see the skill); works from any folder
.venv/bin/dashatlas canvas /tmp/w.json render /tmp/w.png
cd dashatlas && node tests/e2e/shot.mjs --dashboard field-overview --size 1600x1000 --out tests/e2e/out/x.png
                 # --view library|data  --page n  --eval js  --theme dark  --backend dotnet --bridge webview2
```

Test hook `window.__dashatlas`: `load`, `newBlank`, `addPlot`, `addKind`, `setEdit`, `page`,
`mark`, `filter`, `undo`, `resize`, `move`, `replace`, `doc`, `cell`, `state`, `idle`, `selectMany`, `setPage`,
`align`, `copy`, `paste`, `order`, `update`, `addHeading`, `addDynamicText`, `tidy`, `tile`.

## Conventions

- Commit and push often to **both** `main` and `claude/wizardly-cori-3mkmwk`.
- Commit trailer: the attribution lines the session gives (Co-Authored-By and Claude-Session).
- No model names in repo files.
- No PRs unless asked.
- Subagents only when the user asks, one at a time. The user asked for the two blind-test agents (two models).
- Gotchas:
  - In Svelte, never assign `$state` inside `$derived`.
  - Wrap `data.ensure` calls in `untrack`.
  - `all: unset` on a draggable button kills HTML drag in Chromium/WebView2; add
    `-webkit-user-drag: element`.
