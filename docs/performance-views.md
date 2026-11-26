# Performance of the views (drawing, interaction, request traffic)

The engine side is in `docs/performance.md`; this note is the UI side: what the user waits for
and what janks in every view of a large field, measured with the GPU **off** first (the target is
a Windows remote desktop whose GPU is unreliable). It is written for the coding agent that will
re-run these measurements on the user's machine and data and choose settings there: every
number says how it was measured, why, and where its raw file is.

Status of this file: **baseline** (section 4 - 6, committed before any UI change). The changes,
the before / after table, the settings table and the test records follow in sections 7 - 12.

## 1. The benchmark - `tests/e2e/perf.mjs`

The real UI bundle (`logatlas/web/index.html` from `file://`) in headless Chromium, the real
Python engine over stdio (`tests/e2e/harness.mjs`), no port. For every view: navigation to the
settled frame, then the interactions a user makes there, each timed to the settled frame.

    node tests/e2e/perf.mjs --project <folder> [--label L] [--gpu off|on|both] [--size 1480x940]
         [--views map,logs,...] [--interactions zone,pan,...] [--switches 20]
         [--out result.json] [--md result.md] [--shots <dir>]
    node tests/e2e/perf.mjs --sample drogon                      # a bundled sample
    node tests/e2e/perf.mjs --compare before.json after.json     # table with ratios

* **Settled frame**: no API call in flight, none started or answered for 300 ms (500 ms after a
  navigation; the UI debounces a changed request by 120 ms), then the *second* animation frame
  after the last answer or the last input event - i.e. the frame that shows the result. The time
  is from the start of the action (`settled`) in page time (`performance.now()`).
* **Frame times**: a `requestAnimationFrame` loop runs while an action is measured; a frame is
  the interval between two callbacks. Reported: frames, frames over 50 ms, the worst frame. A
  long frame is the main thread blocked (drawing, parsing, layout) - what the user feels as jank.
* **Requests**: every bridge call (method, bytes of the answer, start / end); `superseded` = the
  answers `createQuery` threw away because a newer request of the same query had been made
  (counters in `lib/api/query.svelte.ts`, read through the test hook).
* **DOM nodes** (live in the document after the action; at a navigation also Chromium's `Nodes`
  metric, which counts detached nodes not yet collected), **JS heap** (`JSHeapUsedSize`), and the
  heap after N view switches with a forced garbage collection before reading (leak check).
* Each scenario's definition (the gesture, what the user is doing, its budget) is in
  `SCENARIOS` at the top of the script and written into every result JSON (`scenarios`), with
  the machine (OS, cores, RAM), the git commit, Chromium's version and flags, the WebGL
  renderer actually obtained and whether it is software, the viewport and device scale factor,
  the project's facts (wells, samples, zones, grid cells) and the UI's performance settings
  (`lib/perf.ts`).

Scenarios (gesture -> what the user does; budget at tier L, GPU off):

| scenario | gesture | user | budget |
|---|---|---|---|
| open | `setView` (as a sidebar click) | opens the view | settled < 1 s |
| zone / rule / wellToggle | global filter: zones 4-6; max inclination 60; all wells but one | changes the filter | settled < 300 ms (where the engine answers in that time) |
| curve | the view's curve setting to another continuous curve | changes the property | < 300 ms |
| pan / zoom | drag 3 legs x 15 steps / 8 wheel steps | moves the map, tracks | no frame > 100 ms, 30 fps |
| hover | pointer across the canvas, 40 steps | reads tooltips | no frame > 50 ms |
| lasso | Shift-drag a square on the map | marks wells by area | settled < 500 ms |
| dockOpen, brush | open the plot dock; drag on the docked histogram, 4 legs x 10 steps | brushes a range (linked views) | settled < 500 ms after mouse-up |
| switchWell | log viewer: next well, 5 times | steps through wells | < 300 ms |
| wellList, search, scroll | wheel over the well list; type a well name; wheel over the page | finds a well | no frame > 100 ms |
| wellPicker | filter bar Wells: open, type 3 characters, tick a well | picks wells | no frame > 100 ms |
| correlation | log viewer correlation mode | compares wells | < 1 s |
| rotate | drag on the 3D canvas, 3 legs x 20 steps | orbits | 15 fps under software rendering |

GPU configurations (Chromium flags):

* `off` (primary): `--disable-gpu --use-angle=swiftshader --enable-unsafe-swiftshader`. Canvas 2D
  and compositing on the CPU; WebGL on SwiftShader (a CPU implementation). Renderer string
  obtained: `ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero)), SwiftShader driver)`.
* `on`: Chromium's default headless flags. **This container has no GPU**: "on" means Chromium's
  GPU process and GPU raster path on top of SwiftShader again, so it measures the GPU *code path*
  (compositing, GPU rasterisation of canvases), not a GPU. The renderer string is in each JSON.

### Running it elsewhere

* **Any project folder**: `--project <folder>` opens it through the UI as a user would (the first
  open of a large folder parses it and fills the project cache - see `docs/performance.md`;
  set `LOGATLAS_CACHE_DIR` to keep runs apart). The interactions pick wells, zones and curves from
  the project's own summary, so nothing is specific to the synthetic field.
* **Windows**: Node 22 and the Playwright Chromium (`npx playwright install chromium`) run the same
  script; `LOGATLAS_PYTHON` points at the environment's `python.exe`. Run it twice: `--gpu off`
  (what the VDI does on a bad day) and `--gpu on` (its real GPU, if any). Headless Chromium is
  not WebView2 - see 1.1.
* **One heavy job at a time**: timings taken while another process computes are worthless. Here
  every run was wrapped in `flock <scratch>/heavy.lock`; on the VDI close other work.

### 1.1 The real desktop window

`tests/desktop_smoke.py` drives the real pywebview window (QtWebEngine offscreen here). The key
numbers in the desktop window come from the same kind of in-page timing - see section 10 for the
run and what could not be measured there (no Playwright / CDP, so no frame recorder over a real
pointer gesture, no heap metric).

## 2. Test machine and target - what differs

| | this machine | the user's target |
|---|---|---|
| OS / webview | Linux; headless Chromium (Playwright 1243) and QtWebEngine 6 offscreen | Windows; WebView2 (Edge Chromium) in pywebview |
| GPU | none; WebGL on SwiftShader | a GPU that "comes and goes"; WebGL may be hardware, WARP / SwiftShader, or lost mid-session |
| display | offscreen, no transport | a remote display: changed screen regions are sent over the network |
| CPU / RAM | 4 cores, 15 GB shared with the engine and another agent | "high capacity": more cores and memory |
| pointer | synthetic Playwright events | a real mouse through the remote-desktop client (coalesced, latency) |

Not tested here, therefore: WebView2 itself (the `--no-gpu` switch for it is implemented from its
documentation only), a real GPU, a GPU reset during use (simulated with `WEBGL_lose_context`), the
cost of repainting over a remote-display protocol (we can only count long frames and keep repaint
areas small), high-DPI scaling on the VDI (all runs at device scale factor 1), and the user's data.

## 3. The fields

Synthetic fields from `scripts/make_synthetic_field.py` (`docs/performance.md` section 1): tier M
150 wells, 2.0 M samples, 20 zones, 1 M grid cells; tier L 600 wells (574 in the default filter),
12 M samples, 30 zones, 10 M grid cells (250 x 200 x 200). Plus Drogon (9 wells) and Volve (33)
for "small projects must not get worse".

## 4. Baseline at tier L, GPU off

Commit `3992ed8` (the UI as before this work plus the benchmark's counters). Single run (each
action once), 1480 x 940. Raw: `docs/perf-results/views/L-gpu-off-before.json` / `.md`; tier M:
`M-gpu-off-before.*`. The project was opened through the UI first (62.8 s: first parse of the
folder with an empty project cache, then the declared grid; engine side, `docs/performance.md`).

| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame |
|---|---|---|---|---|---|---|
| **overview** open | 31 ms | 0 | 0 | 0 | 0 / 30 | 17 ms |
| **map** open | 14.9 s | 9 | 10.1 MB | 0 | 7 / 460 | **1.63 s** |
| map zone / rule / well toggle / curve | 4.3 / 3.3 / 5.2 / 5.8 s | 6 / 7 / 6 / 3 | 2.4 - 8.4 MB | 0 | 4 - 5 | 0.87 - 1.37 s |
| map pan (one drag) | **36.8 s** | 0 | | | 46 / 121 | 967 ms |
| map zoom (8 wheel steps) | 5.5 s | 0 | | | 9 / 44 | 817 ms |
| map hover (40 moves) | **23.1 s** | 0 | | | 29 / 121 | 883 ms |
| map lasso | 1.2 s | 0 | | | 1 / 43 | 733 ms |
| map well picker: open / type / tick a well | 135 ms / 229 ms / 4.9 s | 0 / 0 / 6 | | | 0 | 33 ms |
| map dock open | 0.9 s | 2 | 0.2 MB | 0 | 1 | 800 ms |
| map brush (docked histogram) | **25.1 s** | **60** | 11.2 MB | **58** | 32 / 70 | 1.18 s |
| **logs** open | 314 ms | 2 | 0.2 MB | 0 | 0 | 33 ms |
| logs switch well / list scroll / search / pan / zoom / zone | 352 / 619 / 489 / 813 / 455 / 176 ms | | | | 0 | 17 ms |
| logs correlation | 242 ms | 8 | 1.0 MB | 0 | 0 | 33 ms |
| **statistics** open | 2.4 s | 7 | 2.0 MB | 0 | 1 | 383 ms |
| statistics zone / curve / rule / well toggle | 1.3 / 0.7 / 1.0 / 1.7 s | 8 / 4 / 8 / 8 | 1.9 MB | 0 | 1 | 150 - 417 ms |
| **spatial** open / zone / curve | 5.8 / 1.6 / 6.9 s | 4 / 5 / 4 | 0.4 MB | 0 | 0 - 2 | 83 ms |
| **view3d** open | 7.5 s | 5 | **49.6 MB** | 0 | 7 | 783 ms |
| view3d rotate | 23.8 s | 0 | | | **181 / 183** | 200 ms (about 7 fps) |
| view3d zoom / zone / dock / brush | 3.9 / 1.9 / 1.1 / 4.9 s | | 11.9 MB (zone) | 6 (brush) | | 0.2 - 1.1 s |
| **gridqc** open / zone | **76.5 s** / 32.6 s | 13 / 12 | 14.8 / 3.4 MB | 0 | 4 / 3 | 750 / 383 ms |
| **modeling** open | **264.5 s** | 8 | 3.4 MB | 0 | 5 | **12.1 s** |
| **simready** open | 20.3 s | 9 | 20 KB | 0 | 0 | 17 ms |

JS heap over 20 view switches (overview, map, logs, statistics, spatial, view3d; garbage
collected before each reading): 15.7 -> 30.5 MB; DOM nodes 5,067 -> 14,251.

Tier M for scale (same build): map pan 12.8 s with 46 frames over 50 ms (worst 317 ms), hover
10.5 s, brush 8.1 s with 58 of 60 answers superseded, 3D rotate 77 of 189 frames over 50 ms,
modelling open 7.1 s with a 550 ms frame. Every other view settles in 0.2 - 1.5 s.

## 5. What the baseline shows

**Freezes (the main thread blocked for seconds)**

* *Modelling at L: a 12.1 s frame.* CPU profile (tier M, `Profiler` over CDP): 400 ms of the open
  in one function, the K-layer map's `drawQuads` (`views/modeling/sliceDraw.ts`): all 50,000 cells
  of a 250 x 200 layer of one colour in ONE Canvas path, filled and stroked. A micro benchmark on
  the CPU rasteriser (section 11) puts one path of 50,000 quads at 5.5 - 5.9 s and the same quads
  in paths of 100 - 500 at 0.07 - 0.16 s: Skia's path filling is far worse than linear in the
  sub-paths of one path. The map's grid background (`MapCanvas.drawGrid`) has the same pattern.
* *Map at L: every frame 0.8 - 1.6 s.* The whole map (surface raster, contours, 600
  trajectories, curve values painted along the zone part of every path, markers, label layout)
  is redrawn for every pointer move, pan or zoom step and hover. The along-hole colours were one
  `stroke()` per segment (hundreds of thousands at L). A single drag took 37 s to play out;
  hovering 23 s.

**Request pile-up**

* *Brush drag: 60 calls, 58 thrown away, 25 s* (8 s at M). Every throttled brush update sent a
  new request for each linked query (marking, docked histogram, ...); the UI dropped the stale
  answers but the engine computed all of them in order, so the last answer came 25 s after
  mouse-up. Same pattern, smaller, in the 3D brush (6 superseded).
* The statistics view fires 7 - 8 calls at once (1.3 - 2.4 s at L).

**Slow but responsive (engine time, a running state is shown)**: Grid QC 76 s first open (cell
location), the modelling preview 243 s at L (Gibbs sampler; the next agent's), spatial 5.8 s,
simulation model 20 s, the 3D view 7.5 s with 50 MB of answers (two `wells_curve` of 17 - 18 MB
and the grid shell).

**Janky under software rendering**: the 3D view rotates at about 7 fps (every frame over 100 ms)
with antialiasing (MSAA) and the device pixel ratio on SwiftShader.

**Fine at L**: the log viewer (all interactions 0.2 - 0.8 s, no frame over 33 ms - curves are
already decimated per pixel by the engine), the overview, page scrolling, the well list and
searches (no long frame while typing), the well picker (open and search under 0.25 s).

**Wrong rather than slow, found by the screenshots**

* The content pane keeps its scroll position across views: after scrolling the overview, the
  map opened scrolled down, half of it blank (`shots/before` L map). Not size-specific.

**Legibility (screenshots at L, 1480 x 940 and 1100 x 700)**

* Map: labels are collision-free already (only the labels that fit are drawn), markers overplot
  in the dense platform clusters.
* Modelling slice: every conditioning well is labelled, the labels pile on top of each other in
  an unreadable band (no collision handling there).
* 3D: well labels already cluster ("NX7-33 +18"), still crowded in the centre.
* Grid QC "blocked vs grid": 10,687 points overplot into a solid block.

**Memory**: heap doubles over 20 view switches (15.7 -> 30.5 MB) and DOM nodes almost triple -
growth, not yet a proven leak (module-level stores keep the last answers of each view).

## 6. Ranked plan (by measured value)

| # | change | measured problem | expected | risk |
|---|---|---|---|---|
| 1 | Canvas paths in chunks of ~128 sub-paths (grid cells, along-hole colours) | 12 s modelling freeze, map grid | 12 s -> < 0.5 s | none (same pixels) |
| 2 | Map: content drawn once into an offscreen layer; hover / lasso / frame on top; while the view moves the layer is moved / scaled, redrawn when it rests; along-hole colours one path per colour | 0.8 - 1.6 s per frame, 37 s drag | frames < 50 ms while moving | a moved bitmap is briefly blurred while zooming (only where a full draw is slow) |
| 3 | `createQuery`: one request in flight per query, newer ones coalesced (only the newest waits) | brush 60 calls / 25 s | brush settles < 1 s after mouse-up | a query answers one round trip later in the worst case |
| 4 | 3D under software rendering: no MSAA, pixel ratio 1, half resolution while the camera moves; a "Software 3D" chip; context-loss e2e check | 7 fps rotate | >= 15 fps | coarser picture while moving |
| 5 | Content pane scrolled to the top on every view change | wrong view position | - | none |
| 6 | Bounded 3D payloads (`wells_curve` total point budget, shell cell stride) | 50 MB on open | 5 - 10x less | engine change |
| 7 | Statistics: one batch call vs visible-first | 1.3 - 2.4 s | measure | wire change |
| 8 | Modelling slice label thinning, Grid QC scatter density | legibility | - | - |
| 9 | Long jobs (modelling preview, Grid QC first open): elapsed time and cancel | 76 - 264 s | never looks frozen | wire change for progress |
