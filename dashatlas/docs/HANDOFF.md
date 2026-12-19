# DashAtlas: handoff

State of the work and how to pick it up. Read this first in a new session.

## What DashAtlas is

An interactive subsurface dashboard (Spotfire-like): a large plot library, a blank canvas you fill
with plots, text, KPIs, tables, cross tables and filters, with data binding, shared filters and
linked marking. Visuals and data from LogAtlas and SimAtlas are drawn as native plots. Two
hosts are planned:

- **Python + Svelte** (`python -m dashatlas`; pywebview desktop, stdio bridge for tests). Also
  meant to be usable directly inside a subapp (a SimAtlas "Dashboard" view).
- **Windows C# module** inside the user's own WPF host app, which hosts other Svelte subapps.
  DashAtlas pulls data and visual specs from those subapps. Not started yet.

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
| 4b | Whole-app tiles removed. **Visuals from apps**: `source_visuals(app, sample)` opens a SimAtlas / LogAtlas project once and returns plot specs on its datasets; palette "From apps"; `doc.sources` reopened by `dashboard_load`; example `from-apps` | (DashAtlas 5) |

## In progress / next, in order

1. **AI layer (task 14): PARKED.** On 2026-12-19 the user said "Just leave the ai stuff for now". Do not work on it until they ask again. What exists:
   - `dashatlas/ai/canvas.py`: validated canvas ops, tested, not wired to anything.
   - `views/dashboard/AiPanel.svelte`: a stub behind the Assistant button.

   The notes below are for when it resumes.
   - It holds the validated canvas operations: list/describe datasets and plots, get_dashboard,
     add/update/move/resize/remove widget, arrange, pages, filters, calculated columns, theme,
     category colours.
   - Tested in `tests/test_canvas_ops.py`; the whole-app widget kind has been removed.
   - Still to add: `list_app_visuals` / `add_app_visual` ops wrapping `source_visuals`. They
     belong in the service, which has the api; they should add `doc.sources` as
     `dash.addVisual` does.
   - Still to write:
     - `ai/tools.py`: provider-neutral `ToolSpec(name, description, JSON schema, fn, mutates)`.
     - `ai/providers/`:
       - `AiProvider` base and registry.
       - `copilot.py`, the ONLY module importing `copilot`. Package `github-copilot-sdk` 1.0.35
         is installed in `/home/user/AppRepo/.venv` for reference:
         - Connection: `CopilotClient(mode="empty", connection=RuntimeConnection.for_stdio(path=...))`.
           Stdio, never TCP.
         - Session: `create_session(on_permission_request=PermissionHandler.approve_all, tools=[Tool(name, description, handler, parameters, skip_permission)], system_message={"mode": "append", "content": ...}, skill_directories=[...], available_tools=["custom:*", "builtin:skill"], model=..., provider=ProviderConfig BYOK)`.
         - Sending: `await session.send_and_wait(prompt, timeout=...)` returns an event whose
           `.data.content` is the reply.
         - Tool handler: `handler(inv: ToolInvocation) -> ToolResult(text_result_for_llm, result_type)`.
         - Run its asyncio loop in a background thread.
         - Set `COPILOT_SKIP_CLI_DOWNLOAD=1` unless allowed; the runtime path comes from
           `DASHATLAS_COPILOT_CLI` or `COPILOT_CLI_PATH`.
         - Reference: LogAtlas's `logatlas/assistant/backends/copilot_sdk.py` (written for a
           newer SDK API).
       - `scripted.py`: offline keyword provider for tests and demos.
     - `ai/config.py`: env `DASHATLAS_AI` = off|auto|copilot|scripted, `DASHATLAS_AI_MODEL`, and
       BYOK settings. Keys are given by env-var name only; no secrets in files.
     - `ai/service.py`: `ask(prompt, doc, page)` returns `{doc, ops, reply}`; prepend
       `Canvas.summary()` to each turn.
     - Skill `ai/skills/dashatlas-canvas/SKILL.md`: how to build dashboards, the tools, layout
       conventions, and the CLI.
     - `api/endpoints_ai.py`: `ai_status`, `ai_ask`, `ai_reset` (with `lock=False`).
     - CLI `python -m dashatlas canvas <file.json> <op> '<json args>'`, so any external agent
       can edit dashboards using the skill.
     - Frontend `views/dashboard/AiPanel.svelte` (currently a stub): chat, op chips, suggestion
       chips, and `dash.replace(doc)` (one undo step).
     - Tests.
2. **Design review of all plots (task 16).** The user said the plots feel generic and asked for
   a more modern, professional look.
   - Screenshot the library (`node tests/e2e/shot.mjs --view library --size 1560x6400 --out tests/e2e/out/lib-all.png`).
   - Define a refreshed visual language in `lib/plots/kit.ts`: typography scale, axis and grid
     treatment, tick density, mark styling, legends, tooltips, tile chrome, empty states. Apply
     it across all 47 plots.
   - Keep the dataviz-skill rules: one y scale, categorical hues in fixed order, a sequential
     ramp for magnitude, a diverging ramp for polarity, the reserved `--mark` colour, a legend
     plus direct labels for ≤4 series, and no label collisions.
   - Findings so far (from `tests/e2e/out/dash-from-apps.png` and the example dashboards):
     - Simulation grid-cell maps draw as dense dots. They should be filled cells (a raster or
       polygons from `gridOf`) when the points form a grid.
     - A line plot with many series (well oil rates, 26 wells) lists every well in the legend.
       Fold to 8 and "Other" as `ratecum` does.
     - Line end labels stack at the right edge (base / hm2 / lowaq, A / B). Give the labels a
       reserved right gutter.
     - The mud-weight window's top axis title overlaps its tick labels.
     - The look is generic overall: consider lighter frames, fewer gridlines, a title and
       subtitle hierarchy, rounded marks, and an emphasised current value.
3. **C# version (task 11).** `dashatlas/csharp`:
   - `DashAtlas.Core`: the same API and envelopes. `IDashSource` implemented by Folder,
     JsonApi and a StdioProcess subapp. Dashboards, CSV and nd encoding.
   - `DashAtlas.Stdio`: the harness already expects `csharp/DashAtlas.Stdio/bin/Release/net8.0/DashAtlas.Stdio.dll`.
   - `DashAtlas.Wpf`: `DashboardControl` and `DashHost.Attach(CoreWebView2)`.
   - xunit tests.
   - An `IAiProvider` mirroring the Python one (NuGet `GitHub.Copilot.SDK`).
   - .NET 8 SDK is at `/root/.dotnet`.
4. **Integration docs and wiring.**
   - `docs/INTEGRATION.md`: the subapp contract is `dash_manifest` returning
     `{datasets, visuals: [plot specs]}` plus `dash_columns`. No subapp UI is loaded.
   - Matching endpoints in simatlas and logatlas.
   - A SimAtlas Dashboard view hosting DashAtlas in-process.
5. README, root README app table, final screenshots.

## Layout

```
dashatlas/
  dashatlas/            Python package
    api/                core.py (endpoint registry), endpoints_data.py, endpoints_sources.py
    ai/canvas.py        validated canvas ops (AI layer, in progress)
    store.py synth.py dashboards.py encoding.py bridge_stdio.py app.py __main__.py
    plots.json          GENERATED from the TS registry: cd frontend && npm run catalog
    samples/datasets/   19 synthetic datasets (column store)
    samples/dashboards/ example dashboards (field-overview, petrophysics, uncertainty, subsurface, from-apps)
    web/index.html      GENERATED single-file UI: cd frontend && npm run build
  frontend/src/
    lib/plots/          kit.ts (shared drawing), basic/uncertainty/petro/production/spatial.ts, registry.ts, PlotView.svelte
    lib/dash/model.svelte.ts   dashboard document + editing ops (grid, settle, preview, undo)
    lib/data/store.svelte.ts   datasets, filters, marking, calculated columns (expr.ts)
    lib/widgets/        Text, Kpi, Table, Crosstab, Filter widgets + common.ts
    views/dashboard/    DashboardView, Canvas (drag/resize), Tile, Palette, WidgetProps, DashProps, AiPanel (stub)
  tests/                pytest (python API); e2e/ harness.mjs, smoke.mjs, shot.mjs
  docs/                 plot-library.md (research), HANDOFF.md (this)
```

## Commands

Run Python from `/tmp` or `dashatlas/`, not the repo root (the logatlas namespace shadows it).
The shared venv is `/home/user/AppRepo/.venv`, with dashatlas, simatlas and logatlas installed
editable.

```
cd dashatlas/frontend && npm run check && npm run build     # svelte-check --fail-on-warnings, single-file build
cd dashatlas/frontend && npm run catalog                     # regenerate dashatlas/plots.json after plot changes
cd /tmp && /home/user/AppRepo/.venv/bin/python -m pytest -q /home/user/AppRepo/dashatlas/tests
cd dashatlas && node tests/e2e/smoke.mjs                     # examples render, drag/resize, palette, undo, marking
cd dashatlas && node tests/e2e/shot.mjs --dashboard field-overview --size 1600x1000 --out tests/e2e/out/x.png
                 # --view library|data  --page n  --eval js  --theme dark  --backend dotnet --bridge webview2
```

Test hook `window.__dashatlas`: `load`, `newBlank`, `addPlot`, `addKind`, `setEdit`, `page`,
`mark`, `filter`, `undo`, `resize`, `move`, `replace`, `doc`, `cell`, `state`, `idle`.

## Conventions

- Commit and push often to **both** `main` and `claude/wizardly-cori-3mkmwk`.
- Commit trailer:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_011HrgAA777jc1fbDrboPe2G
  ```
- No model names in repo files.
- No PRs unless asked.
- Subagents only when the user asks.
- Gotchas:
  - In Svelte, never assign `$state` inside `$derived`.
  - Wrap `data.ensure` calls in `untrack`.
  - `all: unset` on a draggable button kills HTML drag in Chromium/WebView2; add
    `-webkit-user-drag: element`.
