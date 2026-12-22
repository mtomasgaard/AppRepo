# UI/UX review of LogAtlas, SimAtlas and DashAtlas

2026-12-22, on commit `7c3838a` (after the plot redesign of all three apps).

**Method.** The real UI bundles in headless Chromium over the stdio bridge, driven with real clicks,
drags and keys: open a project, map, wells, logs, compare, build and edit a dashboard. Every page
also at 1560x960 light and 1100x700 dark, with an in-page audit of names, target sizes, text
contrast, clipped text and page overflow. Samples: Drogon and Volve, SimAtlas `synthetic`, the
DashAtlas examples. No console errors and no failed calls in any session.

**Limits.** One reviewer, no real users, no screen reader, no touch. LogAtlas had an earlier, deeper
review of its workflows (`logatlas/docs/review/ux.md`, 2026-11-26); this one looks at what its new
layout and colours changed, and at SimAtlas and DashAtlas, which had none.

## Verdict

All findings below are fixed (same day); the texts describe the apps before the fixes.

- **LogAtlas** is the most complete. It breaks at small window sizes, and Esc does not close things.
- **SimAtlas** is fast and visual. It leaves out who is who: which line is which run, which run is B.
- **DashAtlas** has the strongest canvas but unfinished edges: the Data page was empty, own data could
  not be imported from the UI, and unsaved work could be lost without a question.

| Severity | Count | Meaning |
|---|---|---|
| blocker | 2 | a promised task cannot be done |
| major | 12 | work is lost, misread or hard to find |
| minor | 17 | slows down or looks unfinished |

What already works: every control has a name, the keyboard focus ring is visible, tab order follows
the screen, no page overflows, and views open in 0.2-1.5 s.

## Findings

Status: `fixed`, or `open` with the reason. IDs: X = all apps, D = DashAtlas, S = SimAtlas, L = LogAtlas.

### Blockers

| ID | Where | What happens | Change | Status |
|---|---|---|---|---|
| D-1 | Data and sources (`views/data/DataView.svelte`) | The rail item opens an empty page with the word "Data" | A real page: datasets, their columns, a preview | fixed |
| D-2 | DashAtlas, own data | The engine can import CSV / Parquet (`dataset_import`), but no button calls it | Import and remove on the Data page | fixed |

### Majors

| ID | Where | What happens | Change | Status |
|---|---|---|---|---|
| D-3 | Open menu | Opening another dashboard, or a new blank one, drops unsaved edits without asking | Ask: save, discard, cancel | fixed |
| D-4 | Edit mode, undo | The Undo button stays grey after an edit (Ctrl+Z works); Redo is always enabled | Both follow the history | fixed |
| D-5 | Edit mode at 1100 px | The two side panels take 500 px, tiles shrink until names and values are cut | Panels fold away; the canvas keeps a usable width | fixed |
| D-6 | "Marked wells" and other marked-only tiles | An empty table. Nothing says how to mark; on a map a drag pans and only Shift+drag marks | Say how in the empty tile and in the tile's tooltip | fixed |
| S-1 | Overview | Three coloured lines per chart and no key to which run is which | A run legend with the colours, one row | fixed |
| S-2 | Compare runs | "A - B" is plotted but B is not marked in the table; B is set only by an unwritten Shift+click | Always mark B; A and B buttons on the row | fixed |
| S-3 | Compare runs | Regions use the run colours on the same page: teal is both "Base case" and "Main" | Regions take the palette colours no run uses | fixed |
| L-1 | Filter bar at 1100 px | The dominance warning is drawn over the well count; neither can be read | The warning shrinks to its icon, counts give way first | fixed |
| L-2 | Facies in the dark theme | Floodplain, coal and offshore are three near-equal greys | Coal gets its own dark brown | fixed |
| X-1 | SimAtlas and LogAtlas panels, DashAtlas open menu | Esc does not close the map options, the cell inspector, the map settings or the menu | Esc closes the topmost open panel | fixed |

Found while fixing (both lose work):

| ID | Where | What happens | Change | Status |
|---|---|---|---|---|
| D-10 | Dashboards on imported files | Imported data lived in memory only: a saved dashboard would open empty the next day | The file is recorded with the dashboard and read again; a moved file is named in a bar | fixed |
| D-11 | Save | A second "Untitled dashboard" silently replaced the first | A new dashboard gets its own id | fixed |

### Minors

| ID | Where | What happens | Change | Status |
|---|---|---|---|---|
| X-2 | All, muted text | Units, counts and hints in `--ink-3` have contrast 3.5-3.7 (4.5 needed) | Darker / lighter `--ink-3` | fixed |
| X-3 | All, dark theme | White on the accent button is 3.4 | Dark text on the accent in the dark theme | fixed |
| X-4 | Brand marks | LogAtlas has a globe, SimAtlas a blue-purple gradient, DashAtlas a petrol square | One shape and the petrol accent | fixed |
| D-7 | Edit mode, tile titles | "Field oil r...", "W...": hidden tool buttons reserve the space | Buttons lie over the title, on hover only | fixed |
| D-8 | Dragging a plot in | Undo first moves the tile, a second undo removes it | One undo step | fixed |
| D-12 | Plot options, reference lines | A raw JSON box with a stray circle drawn round it | Rows: axis, value, label | fixed |
| D-13 | Tables | Years read "2,025"; number headers sit left, their values right | Plain years, aligned headers | fixed |
| D-9 | Dashboard properties | "Domain colours (gas red, oil green, wat" is cut at the panel edge | Shorter label, the rest in a tooltip | fixed |
| S-4 | Map at 1100 px | All well names disappear | Place the names that fit | fixed |
| S-5 | Time bar in Δt | "40/40 · ref 2010-01-01" breaks over three lines | One line | fixed |
| S-6 | Wells | The number on each tile is not explained; injectors give empty tiles for oil rate | Tooltip; show only wells that have the vector | fixed |
| S-7 | Layer slider | Jammed against the top edge of the bar | Value beside the slider | fixed |
| S-8 | Overview, history | The history dots used a CSS variable the canvas cannot read, so they kept the last colour set | A real colour from the theme | fixed |
| S-9 | Wells and Overview | The lower half of the window stayed empty | Charts and tiles grow to fill it | fixed |
| L-3 | Simulation model, FWL scan | The depth axis has no numbers and the dots are cut at the left | Depth labels and a margin | fixed |
| L-4 | Simulation model, contacts | The two depth plots share an axis but start 17 px apart | Shared rows, so a level can be followed across | fixed |
| L-5 | Assistant panel (off by default) | On a busy machine the Undo button of a view change can be missing | Reactive undo state | fixed |

## Choices, done on the user's go-ahead (2026-12-22)

1. **LogAtlas log viewer:** the rows of controls above the tracks are one bar. What is drawn sits in a
   *Show* menu, and *Pan / Mark / Exclude* says what a drag does. Measured gain in track height: 72 px at
   1480x940, 45 px at 1280x800, 79 px at 1100x700.
2. **LogAtlas overview:** the coverage card opens on *Gaps*: only curves that some wells lack or have in
   part, with the wells named. *All* shows the full matrix.
3. **Dropdowns** in SimAtlas and DashAtlas share one style (the `select` rule in each `app.css`).
4. **Axis names** in DashAtlas are readable: "Oil rate (Sm3/d)" for `oil_rate`. Legends, tooltips, tables,
   filters and the pickers follow. SimAtlas vectors come with their titles ("Cumulative oil" for `FOPT`).
