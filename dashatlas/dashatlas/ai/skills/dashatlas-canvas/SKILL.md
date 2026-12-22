---
name: dashatlas-canvas
description: Build or change DashAtlas dashboards (wells, logs, production, simulation results) by running validated canvas operations from a shell. Use when asked to create a dashboard, add or rearrange plots, text, KPIs, tables or filters, or to visualise data from LogAtlas / SimAtlas projects.
---

# Building DashAtlas dashboards

A dashboard is a JSON file: pages of tiles on a 24-column grid. You change it only through
validated operations. A refused operation says why and lists the valid choices: read the
message, correct the call, try again.

## The command

```
dashatlas canvas FILE OP 'JSON-ARGS'
```

`dashatlas` is the command of the Python environment where DashAtlas is installed (in this
repository: `.venv/bin/dashatlas`; it works from any folder). `python -m dashatlas canvas ...`
does the same, but not from the repository root, where the `dashatlas/` folder hides the
package. FILE is your working dashboard; it is created on the first change. Every call prints
`{"ok": true, "result": ...}` or `{"ok": false, "error": "..."}` (exit code 1).

In a Windows host without Python the same command is `DashAtlas.Stdio canvas FILE OP 'JSON-ARGS'`; it has everything
below but `render`.

| Command | What it does |
|---|---|
| `ops` | every operation with its arguments |
| `OP '{...}'` | run one operation |
| `batch '[{"op": ..., "args": {...}}, ...]'` | several operations in one call, all or nothing: at the first failure nothing is saved and the error names the step. `--keep-going` saves the steps that work |
| `render out.png [--page N]` | screenshot the dashboard as the app draws it. Look at it. `empty_tiles` lists tiles that drew "No rows", "Bind ..." or "No dataset" instead of data. |
| `new "Name"` | start a blank dashboard file |
| `install` | save the dashboard into the app's dashboard list; again after a change updates it |

Arguments can be read from a file (`@args.json`) or stdin (`-`). An op's first required
argument can also be given as a bare word: `describe_plot kpi`, `describe_dataset logs`,
`find "oil rate per well"`. Ops that take `page` act on the current page when you leave it out:
the last page added or shown (`rename_page '{"name": "Field"}'` renames it).

## The rule: reuse, then template, then new

For every visual the dashboard needs, take the first of these that shows it:

1. **Reuse** a ready-made visual of an app (LogAtlas, SimAtlas). These are the apps' own views of
   their data, already bound and titled: `add_app_visual`.
2. **Template**: a plot of the library (58 types: bar, line, scatter, map, decline curve, log
   tracks, S-curve, tornado, ...) bound to the columns you choose: `add_widget` with `kind: "plot"`.
3. **New**: a custom plot from a spec, only when neither of the above shows what is needed:
   `add_custom_plot`.

`find` does the search in that order:

```
find '{"need": "oil rate per well over time"}'
```

It returns `1_reuse`, `2_template` and `3_new` candidates, each with the exact `call` to
make. Pick the first candidate that really shows the need. Check its plot, dataset and
columns, not just its score. Adapt the call when needed: title, size, binding, options.

- To restrict the search to one project, pass `app` and `sample`. Pass `dataset` to bind
  templates to that dataset.
- `list_app_sources` lists the apps and their projects (samples).
- `list_app_visuals '{"app": "simatlas", "sample": "synthetic"}'` lists every visual of a project.
  It also opens the project: its datasets (for example `sim_synthetic_wells`) can be bound from
  then on, in later commands too. A tile on one of them records the project in the dashboard.
- `list_plots` and `describe_plot '{"plot": "decline"}'` describe the library plots. Beyond the usual
  charts there are domain plots: `pareto` (the few that make most), `bullet` (actual vs plan),
  `dumbbell` (before vs after), `ridgeline` (a distribution per group), `cashflow` (payback),
  `typewell` (P10/P50/P90 type curve), `daysdepth` (drilling vs offsets), `vpc` (facies with depth),
  `shf` (saturation-height) and `section` (gun barrel);
  `describe_plot '{"plot": "kpi"}'` describes a tile kind (kpi, table, crosstab, filter, text, ...).
  `list_datasets` and `describe_dataset '{"dataset": "logs"}'` give each dataset's columns
  (num / cat / date, units, labels; calculated columns too).
- `find` also proposes KPI tiles for headline needs ("total oil", "how many wells") and sorts
  bars high to low for rankings ("largest producers").

## Custom plots (step 3)

```
add_custom_plot '{"dataset": "logs", "title": "Mean porosity by zone",
  "spec": {"mark": "bar", "x": {"field": "zone", "sort": "desc"}, "y": {"field": "PHIE", "agg": "mean"}}}'
```

- **Marks:**
  - `point`, `line`, `area`;
  - `bar`: needs a category or binned axis; the other axis aggregates;
  - `rect`: heat-map cells; x and y are categories or bins; color aggregates;
  - `text`;
  - `rule`: a line at each x or y.
- **Encodings:** `x`, `y`, `color`, `size`, `text`, `series`. Each is
  `{field, agg, bin, scale, sort, zero, title}` or a constant `{value}` (a colour hue name, or a
  size).
- **Aggregation and binning:**
  - aggregates: `sum mean count min max median p10 p90 first last`;
  - `bin: 20` groups a numeric x or y into 20 bins (histograms, binned trends);
    `bin: {"step": 15}` makes bins 15 wide with edges on multiples of 15 and the axis ticks on
    the edges; add `"anchor": 1` for blocks of a 1-based cell index (1-15, 16-30, ...);
  - rows group by the plain fields whenever an encoding aggregates or bins.
- **Layers:** `layers: [...]` overlays several marks; each layer inherits the top-level
  encodings.
- **Rules and stacking:** `rules: [{"x": 0.08, "label": "Cut-off"}]` draws dashed reference lines.
  `stack: true` stacks bars or areas.
- **Help and checks:** `spec_help` gives the full reference with examples. `check_spec` validates
  a spec without adding it.
- **Derived values:** to plot one, first add a calculated column:
  `add_calculated_column '{"dataset": "...", "name": "dsoil", "expression": "[SOIL_first] - [SOIL_last]"}'`.
  An expression that yields text (`if([PHIE] > 0.1, 'pay', 'non-pay')`) makes a category column;
  its labels are in natural order (P2 before P10).
- **Axis titles and legend:** plots write column names the way people read them, with the unit:
  `oil_rate` shows as "Oil rate (Sm3/d)", `wct` as "Water cut". So set the options `xtitle` /
  `ytitle` only to say something else (your text; `"none"` hides the title), for example
  `"options": {"xtitle": "Oil rate, all producers"}`. `legend: "off"` hides the legend. On
  `add_custom_plot` pass them in `options`; a spec encoding's `title` works as well. Bindings,
  filters and formulas always take the column's own name (`oil_rate`).
- **Trellis:** every 2D plot takes `"options": {"trellis": "zone"}` (a category column of its
  dataset): the plot once per category, small multiples with one shared legend, up to 24 panels.
  Each panel scales to its own data.
- **Tables that read at a glance:** a table's `"options": {"bars": ["cum_oil"]}` draws those numeric
  columns as in-cell bars; `"spark": {"dataset": "production", "key": "well", "x": "date", "y": "oil_rate"}`
  adds a trend column per row (joined on a category column both datasets have). One table like
  this often beats a row of KPI tiles.
- **Subtitle:** `subtitle` on any tile but an image is a short line after the title in lighter ink:
  the measure, unit or filter (`"subtitle": "Sm3/d · producers"`). Keep the title short and put
  that detail here rather than in the title; `update_widget` with `"subtitle": ""` removes it.
- **Highlight (focus + context):** `"options": {"highlight": "A-03, A-07"}` brings those categories
  forward and greys the rest: labels of a category column the tile binds (series, colour, label,
  the bar category; on a line without series, y column names). Highlighted lines and bars are
  named or valued directly, so the legend goes. Use it when the story is about a few wells among
  many, rather than a separate chart per well. A line chart's `"endvalues": true` writes each
  named series' last value at its end.
- **Reference lines and bands:** every plot with x / y axes takes `"options": {"refs": [...]}`, each
  `{"y" or "x": value, "label"?, "color"?}`. The value is a number, a date on a time axis
  (`"2030-01-01"`), a statistic of what the axis shows (`mean`, `median`, `p10`, `p50`, `p90`,
  `min`, `max`; P10 is the high case) or a `[from, to]` band. Use them for cut-offs, targets,
  plans and events: `[{"y": 2600, "label": "Target"}, {"y": "mean"}, {"x": ["2030-01-01", "2032-01-01"], "label": "Plateau"}]`.
  Values must be in the axis's units (`describe_dataset` gives them): a value far off the data
  is only flagged at the edge with an arrow.
- **Well symbols:** `map`, `section` and `scene3d` take a `symbol` role, a well-type column (`type`
  or `status`): oil producers filled dots, gas with rays, injectors down triangles, dry / P&A
  crossed circles, exploration open circles, in their fluid colours unless `color` is bound.
  Prefer it to colouring wells by type.

## Tiles and layout

- **Grid:** 24 columns; a row is 30 px.
  - `x`, `y`, `w` and `h` are in cells. Leave out `x` and `y` to take the first free spot.
  - Plot tiles: 8 to 12 wide, 8 to 12 high. KPI tiles: 4x4. Headings: 24x2 or 24x3.
- **Tile kinds** (`add_widget kind`):
  - `plot`;
  - `text`: markdown. Live values such as `{{sum(cum_oil)}}`, `{{count()}}`, `{{last(date)}}` or
    `{{mean(PHIE)}}` need `dataset`. Options `size` (s / m / l / xl), `align`, `valign`.
    A live value aggregates every row in view: `sum` of a cumulative column adds up all its
    time steps. Use `last(...)` for "to date" values;
    check the number with `peek`. A format after a bar, the KPI format names:
    `{{mean(PHIE) | pct}}`, `{{sum(cum_oil) | compact}}`, `int`, `dec1`, `dec2`. `where` works on
    text tiles too (`"where": {"platform": "A"}`: the live values of platform A only);
  - `kpi`: a hero number. `bind: {value, x}`. Options:
    - `agg`: sum, mean, max, min, count, `distinct` (on a category column: how many wells), median, last;
    - `at`: `last` (latest step of x) or `all`;
    - `format`: auto, int, dec1, dec2, `pct` (a fraction shown as %), compact;
    - `unit` and `caption` replace the column's unit and the "sum of column" line;
    - with `x` and `at: last`, a chip shows the change from the previous step (a percentage;
      for count / distinct the difference); `delta: "off"` hides it;
  - `table`, `crosstab`;
  - `filter`: checklists and sliders, shared by column name across datasets;
  - `image`: a data URI, URL or file path;
  - `section`: a background panel grouping the tiles on it.
- **Shortcuts:** `add_heading` (big text, no card; 2 rows high, 3 with a subtitle: keep it so,
  or the subtitle is cut) and `add_section`.
- **Look:** `frame` is card, flat or none; also `hide_title` and `locked`.
- **A tile's own filter:** `where` on `add_widget`, `add_app_visual`, `add_custom_plot` and
  `update_widget` keeps only some rows in that tile, on top of the shared filters:
  `{"run": "base"}`, `{"well": ["A-01", "A-02"]}`, `{"PHIE": {"min": 0.1}}`. Use it for one run of
  a multi-run simulation, one well, or a cut-off. The visuals of a multi-run project already
  show its first run this way; pass `"where": {"run": "..."}` for another.
  `update_widget '{"id": "...", "where": {}}'` removes it.
- **Several simulation runs:** every run holds a full set of rows (`describe_dataset` says so under
  `case`), so runs are never added together: a tile that does not use the run column shows the
  first run and names it beside its title. To compare runs, give the run column a role (`series`,
  `color`, `realization`, a table column) or `trellis`; for another run, use `where` or `set_filter`.
- **Reading a tile back:** `describe_widget '{"id": "..."}'` shows one tile in full (a custom
  spec included) with what it can bind and set. An option set to `null` goes back to its default.
- **Many series:** a line or bar coloured by a column with more than 8 labels colours the first 8
  and draws the rest grey as "Other". Narrow the tile with `where` (one run, the producers, a
  few wells), or colour the wells that matter with `set_category_color` (the others fall back).
- **Checking a number:** `peek` computes what a KPI or a live value shows, over the dashboard's
  filters and a `where`: `peek '{"dataset": "...", "value": "well", "agg": "distinct", "x": "date",
  "where": {"run": "base"}}'`; with `by` a category, one number per label (largest first).
- **Page layout:** `set_page_layout`. Its `layout` is one of:
  - `free` (default): tiles stay where you put them; gaps stay; tiles in the way move down;
  - `packed`: tiles float up;
  - `layered`: tiles may overlap (`order_widget` front / back).

  `fit: true` scales the page to the window height, for a one-screen dashboard.
- **Arranging:** `align_widgets` (left, right, top, bottom, width, height, size, hspread),
  `arrange` (tidy rows of n columns), `move_widget`, `resize_widget`, `update_widget`,
  `remove_widget`.
- **Pages:** `add_page`, `rename_page`, `show_page`, `remove_page`.
- **Data and look:**
  - data: `set_filter`, `add_calculated_column`;
  - look: `set_theme` (one palette per dashboard: `basin`, the default, warm and earthy; `jewel`, cool; `atlas`, the old neutral look; plus re-orders `ember`, `forest`, `lagoon`, `dusk`, `bloom`; `domain_colors` on by default gives gas red, oil green, water blue, producer / injector and lithology colours to facies / lithology / rock-type columns), `set_category_color`;
  - colour maps: leave `colormap` on `auto` and a plot colours depth in the depth ramp, porosity in viridis, Sw / water cut in the water ramp, oil and gas in theirs, perm and pressure in magma;
  - name and description: `set_dashboard_info`.

## Good dashboards

- Visuals carry the message: little text, short titles, one heading per page, and a live
  sentence where a number matters.
- Put the most important view top-left. Put KPIs in a band under the heading, and a live
  sentence right under the KPIs or the heading, not at the bottom.
- A page meant for one screen: `set_page_layout '{"fit": true}'` scales it to the window, so
  size the tiles to fill about 30 rows and leave no empty band at the bottom.
- Use equal heights within a row and fill all 24 columns.
- Give every tile a title that says what it shows, not the plot type.

## Finish

1. Run `validate`: it lists bad bindings, broken specs, live text on missing columns, bad tile
   filters and overlapping tiles. Check the headline numbers with `peek`.
2. Run `render out.png` and look at the picture: empty tiles (also listed in `empty_tiles`), unreadable plots, wrong sizes.
3. Fix what you see, then render again.
4. Run `get_dashboard` to review the whole document.
