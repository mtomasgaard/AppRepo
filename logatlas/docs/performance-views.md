# Performance of the views (drawing, interaction, request traffic)

The engine side is in `docs/performance.md`; this note is the UI side: what the user waits for
and what janks in every view of a large field, measured with the GPU **off** first (the target is
a Windows remote desktop whose GPU is unreliable). It is written for the coding agent that will
re-run these measurements on the user's machine and data and choose settings there: every
number says how it was measured, why, and where its raw file is.

Sections 4 - 6 are the baseline, committed before any UI change (commit `ce4ffe5`); 7 - 13 are
what was changed, the before / after numbers, the settings, the test records and what is left.

**In short (tier L, 600 wells, GPU off).** Panning the map took 37 s for one drag (every frame
redrew everything, ~1 s on the CPU); now 0.8 s with no frame over 33 ms. Hovering 23 s -> 0.7 s. A
brush on the docked histogram fired 60 requests (58 thrown away) and settled 25 s later; now 10
requests, 2.2 s. The modelling view froze the window for 12 s (one Canvas path of 50,000 cells);
the worst frame is now 167 ms. The 3D view rotates at ~15 fps under software rendering (7 fps
before). What is still slow is engine time: the map's first open (13 s), Grid QC's first open
(74 s), the modelling preview (4 min), the spatial view (6 s).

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
numbers in the desktop window come from the same kind of in-page timing - `tests/desktop_perf.py <folder> [--no-gpu] [--out r.json]`; see section 8 for the
run and what could not be measured there (no Playwright / CDP, so no frame recorder over a real
pointer gesture, no heap metric). On Windows the same script opens the WebView2 window (no QT_*
variables): run it with and without `--no-gpu`; the JSON records the user agent and the WebGL
renderer the window actually got.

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

## 7. What was changed (in order of measured value)

| # | change | files | what the user sees |
|---|---|---|---|
| 1 | **Canvas paths in chunks** of `canvasPathChunk` (128) sub-paths when many shapes share a style: grid cells (modelling slice, map grid background), along-hole colour pieces | `views/modeling/sliceDraw.ts`, `views/map/MapCanvas.svelte` | the same pixels; the modelling view no longer freezes the window for 12 s |
| 2 | **Map: a content layer** drawn into an offscreen canvas only when what it shows changes; a frame is that bitmap + hover marks + lasso + frame (axes, scale bar, north arrow). When a full draw is slower than `mapSlowDrawMs` (12 ms), pan / zoom move and scale the bitmap and the content is redrawn `mapMotionRestMs` (140 ms) after the view rests. Hover draws only the ring (and the hovered well's label if it had no room) | `views/map/MapCanvas.svelte` | at field scale the map follows the pointer; while zooming the picture is briefly scaled (soft), then sharp. Small maps (Drogon, Volve) draw in a few ms and are redrawn on every move as before |
| 3 | **Map along-hole colours**: one path per colour instead of a stroke per segment; segments shorter than `mapSegmentMinPx` (1.5 px) on screen merged into the next (it takes its end sample's colour); halos and marked casings drawn as continuous runs | `views/map/MapCanvas.svelte` | nothing visible (sub-pixel segments) |
| 4 | **`createQuery` coalescing**: at most one request per query in flight; a newer one waits and only the newest waits | `lib/api/query.svelte.ts` | a brush drag settles 2 s after its start instead of 25 s; the previous frame stays on screen meanwhile (as before) |
| 5 | **3D under software WebGL** (detected from the renderer string: SwiftShader, llvmpipe, Microsoft Basic Render Driver): no MSAA, pixel ratio `view3dSoftwarePixelRatio` (1), `view3dMotionPixelRatio` (0.5) while the camera moves, full again `view3dMotionRestMs` (180 ms) after release; no preserved drawing buffer (the PNG export renders first); a **"Software 3D" chip** (tooltip: the renderer); no WebGL at all is detected before three.js tries (one message, no console errors); camera tweens skipped under `prefers-reduced-motion` | `views/view3d/scene.ts`, `View3dView.svelte` | rotate ~15 fps instead of 7; slightly soft picture while moving |
| 6 | **Bounded `wells_curve`**: `maxPoints` = a budget for the whole answer (per well `maxPoints / wells`, at least 100, never above `maxPointsPerWell`); the answer gives the `maxPointsPerWell` applied and `nReturned`; the 3D view asks `view3dCurvePoints` (240,000) for INCL, TVDUNC and its colouring curve | `logatlas/api/endpoints_project.py`, `lib/api/types.ts`, `View3dView.svelte`, `tests/test_views_payloads.py` | 3D answers 49.6 -> 32.4 MB at L; Drogon / Volve unchanged (their per-well caps apply) |
| 7 | **Content pane back to the top** on every view change | `lib/ui/AppShell.svelte` | (a bug) after scrolling the overview, the next view opened scrolled down, half blank |
| 8 | **Modelling slice well labels collision-free** (the map's placement, clear of the cell markers; highlighted well first, then wells with more cells on the slice) | `views/modeling/SliceCanvas.svelte` | at L the labels no longer pile into an unreadable band; a crowded well keeps its marker |
| 9 | **Elapsed seconds on long loads**: every loading veil and the modelling preview's "updating" show "… 12 s" once a load passes `elapsedAfterMs` (2 s); the spinner stops under reduced motion | `lib/ui/Elapsed.svelte`, `LoadingVeil.svelte`, `SliceCanvas.svelte` | Grid QC's 74 s first open and the 4-minute preview count up instead of looking frozen |
| 10 | **`--no-gpu`** (`python -m logatlas --no-gpu`, or `LOGATLAS_NO_GPU=1`): adds `--disable-gpu` to `QTWEBENGINE_CHROMIUM_FLAGS` and `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` before the window opens | `logatlas/app.py`, `logatlas/__main__.py`, `tests/test_no_gpu.py` | for the days the VDI's GPU misbehaves. **Untested on WebView2** (implemented from its documentation) |

Instrumentation only (no behaviour): `createQuery` counts sent / superseded requests; the test
hook exposes them, view-local settings (`viewState`) and `perfSettings`.

Wire changes: only `wells_curve` (`maxPoints` in; `nReturned`, `maxPointsPerWell` out). No request
identity, progress or cancel channel was added: coalescing in `createQuery` removed the queue of
superseded requests without touching the bridges (section 11, "tried and rejected").

## 8. Before / after at tier L, GPU off

Single runs, same machine, same field, same scenarios. Raw: `L-gpu-off-before.*`,
`L-gpu-off-after.*`; the full ratio table is `L-gpu-off-compare.md` (`perf.mjs --compare`).

| view / interaction | before | after | worst frame before -> after | calls (superseded) before -> after |
|---|---|---|---|---|
| map open | 14.9 s | 12.8 s | 1.63 s -> 500 ms | 9 -> 9 |
| map zone / rule / well toggle / curve | 4.3 / 3.3 / 5.2 / 5.8 s | 1.5 / 1.5 / 2.3 / 2.0 s | 0.87 - 1.37 s -> 0.17 - 0.45 s | same |
| map pan (one drag) | 36.8 s, 46 frames > 50 ms | **0.81 s, none** | 967 -> 33 ms | 0 |
| map zoom | 5.5 s | **0.63 s** | 817 -> 33 ms | 0 |
| map hover | 23.1 s | **0.71 s** | 883 -> 17 ms | 0 |
| map brush (docked histogram) | 25.1 s | **2.2 s** | 1.18 s -> 234 ms | 60 (58) -> 10 (6) |
| map dock open | 0.9 s | 0.46 s | 800 -> 33 ms | 2 |
| logs (all interactions) | 0.2 - 0.8 s | same | 17 - 83 ms | same |
| statistics open / zone | 2.4 / 1.3 s | 2.1 / 1.3 s | ~0.4 s (unchanged) | 7 - 8 |
| spatial open | 5.8 s | 6.3 s (engine) | 33 -> 50 ms | 4 |
| 3D open | 7.5 s, 49.6 MB | 5.0 s, 32.4 MB | 783 -> 700 ms | 5 |
| 3D rotate | 23.8 s, 181 of 183 frames > 50 ms (7.7 fps) | 12.8 s, 188 frames (14.8 fps) | 200 -> 183 ms | 0 |
| 3D zoom / brush | 3.9 / 4.9 s | 2.0 / 2.8 s | | 11 (6) -> 9 (1) |
| Grid QC open | 76.5 s | 74.1 s (engine; now counting up) | 750 -> 650 ms | 13 |
| modelling open | 264.5 s, **12.1 s frame** | 247.9 s (engine), **167 ms** | | 8 |
| simulation model open | 20.3 s | 17.3 s (engine) | 17 ms | 9 |
| JS heap over 20 view switches (after GC) | 15.7 -> 30.5 MB | 15.8 -> 43.1 MB | | |

GPU on (Chromium's GPU path on SwiftShader, section 1): see `L-gpu-on-before.md` /
`L-gpu-on-after.md`. Tier M: `M-gpu-off-before.md` / `M-gpu-off-after.md`.

**The real desktop window** (QtWebEngine 6 / Chromium 140, offscreen, `tests/desktop_perf.py`;
raw `M-desktop-after.json`, `M-desktop-nogpu-after.json`, `L-desktop-nogpu-after.json`): at L with
`--no-gpu`, map open 13.1 s (worst frame 383 ms), wheel-zoom worst frame 33 ms, log viewer 0.35 s,
statistics 2.8 s (583 ms frame), 3D 4.2 s - the same picture as headless Chromium. QtWebEngine
offscreen here has **no WebGL at all** (renderer "none", with or without `--no-gpu`): the 3D view
shows its one-line "needs WebGL" message and every other view works, the path checked by
`perfchecks.mjs`. Not measurable in the desktop window: real pointer drags (synthetic wheel events
only), the JS heap, detached DOM nodes.

## 9. Budgets at tier L, GPU off

| budget | met | where it stands |
|---|---|---|
| every view usable within 1 s, data arriving progressively | **partly**: overview, log viewer; the other views' first frame comes when the engine answers (map 12.8 s cold, statistics 2.1 s, 3D 5 s, spatial 6 s, Grid QC 74 s, modelling 4 min); the shell stays responsive and long loads count up. **After the compute kernels** (`docs/performance.md` 17, K3): modelling 4 min -> 14.1 s, Grid QC 74 -> 29.6 s, spatial 6.3 -> 1.7 s, simulation model 17.3 -> 2.2 s (map, statistics unchanged) | engine time (`docs/performance.md` 9 and 17.8) |
| pan / zoom / brush on 2D at 30 fps, no frame over 100 ms | **yes** for pan, zoom, hover (worst 33 ms); a brush drag's worst frame 234 ms (the map's content redrawn for each marking update) | drawing the marking as its own layer is the next step |
| 3D rotate >= 15 fps under software rendering | **borderline**: 14.8 fps mean, worst frame 183 ms | the grid shell is half of a frame (record 6) |
| an interaction's result within 300 ms where the engine answers in that time | log viewer yes (0.17 - 0.36 s); map / statistics no (1.3 - 2.3 s: their engine calls take 0.5 - 1.6 s at L) | engine |
| brush drag settles within 500 ms of the pointer stopping | **no**: ~1 s after mouse-up on the map, 0.86 s in 3D | the last marking request (0.5 - 0.9 s at L, engine) starts when the previous answer is in |
| no list or table that blocks typing | **yes**: well search, well picker (worst frame 17 - 83 ms while typing) | lists of 600 wells render in < 70 ms; no virtualisation needed |
| JS heap stable over 20 view switches | **not proven**: 15.8 -> 43.1 MB at L (30.5 before); tier S over 60 switches: +4 MB in the first cycle (first answers kept), then ~0.35 MB per cycle of 6 views, DOM constant | the drift was not traced |

## 10. Settings - `frontend/src/lib/perf.ts`

Every threshold the views rely on, in one module; `perf.mjs` records the values in force with each
result (`uiSettings`). Change, rebuild (`npm run build`), re-measure.

| setting | default | trades | how to choose |
|---|---|---|---|
| `queryDebounceMs` | 120 ms | fewer requests vs latency of a control change | remote display with input lag: 200; fast local machine: 60 |
| `markingDebounceMs` | 40 ms | marking / marked-subset plots during a brush | keep below `brushLiveMs` |
| `brushLiveMs` | 140 ms | how often a dragged brush updates the marking | if a marking takes > 0.5 s in the engine (many samples), 250 - 400 ms; coalescing already prevents a queue |
| `queryMaxInFlight` | 1 (fixed in `createQuery`) | requests computed vs freshness | documents the behaviour; not a switch |
| `elapsedAfterMs` | 2,000 ms | when a load starts counting up | lower if users think the app froze |
| `canvasPathChunk` | 128 sub-paths | fill / stroke calls vs Skia's superlinear cost per path | 100 - 500 are all fast (record 4); keep under ~500 on CPU rasterisation |
| `mapSlowDrawMs` | 12 ms | when pan / zoom move the bitmap instead of redrawing | a machine that draws the map in < 12 ms redraws live; lower it on a remote display to cut repaint work |
| `mapMotionRestMs` | 140 ms | how soon the sharp map returns after moving | high-latency remote display: 250 (fewer full repaints sent) |
| `mapSegmentMinPx` | 1.5 px | along-hole colour detail vs rasterisation | 1 on a high-DPI screen with a GPU; 2 - 3 for thousands of wells on software rendering |
| `view3dSoftwarePixelRatio` | 1 | 3D sharpness vs fill rate on the CPU | 1; 0.75 on a large 4K VDI screen |
| `view3dMotionPixelRatio` | 0.5 | detail while moving vs frame rate (fill ~ ratio squared) | 0.35 if rotate stays under 15 fps; only applies under software WebGL |
| `view3dMotionRestMs` | 180 ms | when full resolution returns | as `mapMotionRestMs` |
| `view3dCurvePoints` | 240,000 | along-hole detail in 3D vs answer size and parse time | 600 wells -> 400 points per well; 2,500 wells -> 100 (the engine's floor); raise with a hardware GPU |
| `--no-gpu` / `LOGATLAS_NO_GPU=1` | off | the webview's GPU off: stable vs slower 3D | on when the VDI's GPU misbehaves (black or flickering views, lost 3D); the 2D views are CPU-drawn either way (section 8) |
| `prefers-reduced-motion` (OS setting) | follows Windows | camera tweens and the loading spinner | on a remote display, Windows' "show animations" off removes every animation the app has |

Engine-side settings the views depend on are in `docs/performance.md` (`LOGATLAS_STORE_MB`,
`LOGATLAS_CACHE_MB`, `LOGATLAS_LOAD_WORKERS`).

## 11. Test records

WHAT - HOW - WHY - RESULT - raw file. All runs single (no repetitions; repeated scenarios varied
by up to ~30 % between runs, e.g. logs zoom 455 / 686 ms, so read differences under ~30 % on one
scenario as noise), each wrapped in the machine's lock (one heavy job at a time).

1. **UI baseline / after, tier L, GPU off.** `node tests/e2e/perf.mjs --project <L> --label L
   --shots <dir> --out L-gpu-off-<before|after>.json --md ...`, 1480 x 940. Why: what the user
   waits for in every view at the size of their field. Result: sections 4 and 8. Raw:
   `docs/perf-results/views/L-gpu-off-*`.
2. **Same, GPU on**, `--gpu on --views overview,map,logs,statistics,view3d --switches 0`. Why: does
   the GPU code path differ when no GPU exists? Result: within ~10 % of GPU off (before). Raw:
   `L-gpu-on-*`.
3. **Tier M before / after**, all views. Why: the development tier. Raw: `M-gpu-off-*`.
4. **Modelling freeze.** CDP `Profiler` over the modelling view's open on tier M (self time by
   function): 400 ms in `drawQuads`. Micro benchmark in headless Chromium, GPU off, 50,000 quads
   (a 250 x 200 layer, 2 colours) filled + hairline-stroked: one path 5.5 / 5.9 s (two runs);
   paths of 2,000: 0.50 / 0.57 s; 500: 0.14 / 0.16 s; 250: 0.10 s; 100: 0.07 s; fill only, one
   path: 5.9 / 6.1 s. Why: the 12 s frame. Result: chunks of 128 (change 1).
5. **Marking update on the map** (tier M, CDP profile of 6 marking changes 400 ms apart):
   `drawImage` - the flush of the content layer's recorded drawing - 2,241 ms before; 1,355 ms
   with per-colour paths; 314 ms with runs and screen decimation (change 3).
6. **3D frame split** (tier L, 40 programmatic camera steps, mean frame interval): all layers
   94 ms at pixel ratio 1 / 64 ms at 0.5; without the grid shell 47 / 36 ms; without wells
   78 / 53 ms; without markers 69 / 44 ms; 466,072 triangles, 606 draw calls. Result: resolution
   while moving (done); a coarse shell while moving is next.
7. **3D preserved drawing buffer** off under software rendering: rotate 12.8 -> 12.6 s - no
   measurable gain (kept; it is the documented cost on real software GL).
8. **Heap over view switches**, tier S, 60 switches, GC before each reading: 5.4 MB after open,
   9.5 after the first cycle, then 10.2, 10.7, 11.0, 11.4, 11.5, 11.5, 11.6, 13.1, 13.2 MB; DOM
   nodes constant (3,431).
9. **Desktop window**, `tests/desktop_perf.py <M|L> [--no-gpu]`. Why: the real webview may behave
   differently. Result: section 8. Raw: `*-desktop-*.json`.
10. **e2e checks** (section 12) on Drogon in every `npm run e2e`.

Tried and rejected / not pursued (so nobody repeats them):

* Moving 2D displays to WebGL: ruled out by the target (no reliable GPU).
* A charting library (uPlot, a WebGL scatter): not needed - the 2D costs were path construction
  and redraw frequency, fixed in place; the log viewer was already decimated per pixel. Bundle
  2.08 -> 2.09 MB.
* `preserveDrawingBuffer: false` as a speed-up: no measurable gain (record 7).
* Quantising along-hole colours: unnecessary once segments merge at the pixel; exact colours kept.
* A request identity for the bridges to drop queued superseded requests: after coalescing, a
  brush sends 10 requests, the 6 superseded ones were computed while the pointer still moved and
  none waits behind another of the same query - the wire change would buy little.

## 12. Which check proves what

`tests/e2e/perfchecks.mjs` (in `npm run e2e`; Drogon; GPU-off flags):

* **coalescing**: 25 marking changes 15 ms apart -> at most 1 `marking_intervals` in flight, 2
  sent, the marking ends on the last change;
* **scroll position**: the map opens at the top after a scrolled overview;
* **map redraw after pan / zoom**: the canvas is drawn after a drag and a wheel step;
* **software WebGL**: the renderer is software and the "Software 3D" chip shows;
* **context loss**: `WEBGL_lose_context` -> the veil; the map works meanwhile; restore -> drawn
  again, same camera, same marking, no reload;
* **no WebGL** (`--disable-3d-apis`): one message in the 3D view; map, logs and statistics run
  without errors.

`tests/test_views_payloads.py`: `wells_curve` with `maxPoints` bounds every well, keeps `n` /
`min` / `max` over all samples, and leaves small projects unchanged. `tests/test_no_gpu.py`: the
switch sets both webviews' flags and reaches the launcher. Drogon / Volve: `smoke.mjs`,
`linked.mjs`, `chain.mjs` pass unchanged. Not checked automatically: frame-time numbers (machine-
dependent; run `perf.mjs`). No data marks are thinned, so there is no "showing n of N" to check:
the map's and the modelling slice's labels are collision-free (only names that fit are drawn;
every marker stays), along-hole colours merge only below a pixel, and the 3D curve budget is
stated in the answer (`maxPointsPerWell`, `nReturned`, `n`).

## 13. Not done, and where to pick up

* **Statistics**: 7 - 8 calls per change, 1.3 - 2.1 s at L, worst frame ~0.4 s (style / layout /
  paint of SVG cards; JS under 50 ms). Batch call vs visible-first: not measured.
* **3D**: a coarse grid shell while moving (`grid_mesh` cell stride with true and returned counts
  - engine), merged / instanced well tubes (606 draw calls), a binary transport for `grid_mesh`.
* **Brush on the map**: the marking as its own overlay layer (worst frame 234 ms at L).
* **Long jobs** (numbers before `docs/performance.md` 17: the modelling view now opens in 14 s, Grid QC in 30 s): elapsed time shown; no progress or cancel channel (the modelling preview's 4 min
  and Grid QC's first open belong to the compute-kernel agent).
* **Grid QC "blocked vs grid"**: 10,687 points overplot into a block (density marks).
* **Heap drift**: ~0.35 MB per cycle of 6 views, not traced.
* **Large DOM**: the overview at L has ~29,000 nodes (600-row tables, coverage matrix); scrolling
  stays smooth, so nothing was virtualised.

What to measure first on the VDI: `perf.mjs --gpu both` on the real field (does WebView2's GPU
change the 3D numbers; are the 2D numbers as here), the 3D view with and without `--no-gpu`,
`tests/desktop_perf.py` in the WebView2 window, and map pan / brush over the remote display
(repaint traffic is what a VDI feels; `mapMotionRestMs`, `mapSlowDrawMs` are the knobs).
