# Integrating apps with DashAtlas

DashAtlas never runs another app's interface. An app contributes **data** (datasets) and
**visuals** (ready-made plot specs on those datasets). DashAtlas draws the visuals with its own
plot library, so they:

- link: marking and filters;
- follow the dashboard's theme;
- resize like any tile;
- can be found and placed by an agent. Reusing an app's visual is step 1 of the agent's order
  reuse → template → new.

## The contract

A source (a LogAtlas project, a SimAtlas run, a sub-app of the Windows host) answers two
questions.

**1. Which datasets do you have?** A list of dataset metas, each with its columns:

```json
{"id": "sim_synthetic_wells", "name": "Synthetic · wells", "rows": 2400, "kind": "table",
 "columns": [{"name": "date", "kind": "date"}, {"name": "well", "kind": "cat", "labels": ["P001", "P002"]},
             {"name": "WOPR", "kind": "num", "unit": "Sm3/d", "min": 0, "max": 31000}]}
```

- Column kinds are `num`, `cat` (with `labels`) and `date` (epoch ms).
- A column may carry a `title`, the name people read on axes, legends, tooltips, filters and
  tables. Without one the UI makes it from the name (`oil_rate` → "Oil rate", `wct` → "Water cut",
  `cum_oil` → "Cumulative oil"; names with a capital such as `GR` or `WOPR` stay as they are). Give a
  title where the name alone would be read wrongly. Bindings, formulas and filters use `name`.
- If the rows repeat for several cases, such as the runs of a simulation project, name that category
  column in `"case": "run"`. A tile that does not use the column then shows one case and says which, so
  runs are never added together. Leave it out when the rows can be added up.
- Values are served column by column (`dash_columns` below). Nothing is copied into the dashboard
  file.

**2. Which visuals do you offer?** A list of plot specs:

```json
{"id": "well_wopr", "name": "Well oil rates", "plot": "line", "dataset": "sim_synthetic_wells",
 "bind": {"x": "date", "y": ["WOPR"], "series": "well"}, "opts": {}, "w": 12, "h": 9}
```

- `plot` is a library plot id (`dashatlas/plots.json` lists them with their roles), or `custom`
  with `opts.spec`.
- `bind` maps each role to column names.
- `dataset2` / `bind2` give a second dataset, for example formation tops under log tracks.
- `w` / `h` are the suggested size in grid cells (24 columns; a row is 30 px).
- Name visuals the way the app's users would say them ("Well oil rates", "Oil saturation map").
  The agent's `find` matches on the name first.

## Where the contract lives today

| Host | Datasets | Visuals |
|---|---|---|
| Python, in process (LogAtlas, SimAtlas) | `endpoints_sources._simatlas` / `_logatlas` build `Dataset` objects | `_sim_visuals` / `_log_visuals` |
| Engine API | `source_open(app, sample \| path)` returns the metas | `source_visuals(app, sample \| path)` returns `{source, datasets, visuals}` |
| Agent (CLI and assistant) | `list_app_sources`, `list_app_visuals` | `find`, `add_app_visual` |
| Windows host (C#) | `IDashSource.OpenAsync`: in code, or by calls (below) | the same answer |

**The contract as calls.** A sub-app that is reached by calls (its web page, another process, a Python package)
answers three, each with the usual envelope:

| Call | Result |
|---|---|
| `dash_info()` | `{name, description, samples: [{id, name}]}`: the projects to choose from |
| `dash_manifest(sample \| path)` | `{datasets: [meta], visuals: [spec]}`: no values |
| `dash_columns(dataset, columns, sample \| path)` | `{rows, columns: {name: {"$nd": ...}}}` |

`python -m dashatlas --stdio` answers them for LogAtlas and SimAtlas (with `app`). `subapp/dashSource.js` answers them for a
web sub-app. The C# side is in `CSHARP.md`, "Let sub-apps feed it".

A dashboard records the sources it uses in `doc.sources`, for example
`[{"app": "simatlas", "sample": "synthetic"}]`.

- The engine reopens them on `dashboard_load`.
- A source that fails to open is listed in `missingSources`. Its tiles show why instead of
  breaking the dashboard.

## Adding a new app (Python)

1. Write a function that returns `Dataset` objects for a project path. Use `store.num`, `cat`
   and `date` columns.
2. Write a function that returns visual specs for those datasets. Use `_V(id, name, plot,
   dataset, bind, ...)`.
3. Register the app in `endpoints_data.SOURCE_APPS` (module, name, description). List its
   samples or projects in `_app_samples`.
4. Check the visuals with the agent CLI:

   ```
   .venv/bin/dashatlas canvas /tmp/w.json list_app_visuals '{"app": "<app>", "sample": "<id>"}'
   .venv/bin/dashatlas canvas /tmp/w.json find '{"need": "<what a user would ask for>"}'
   ```

   Every visual must bind, and `find` should rank it first for the need it answers.
