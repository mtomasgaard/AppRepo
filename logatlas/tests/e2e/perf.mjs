#!/usr/bin/env node
/**
 * UI benchmark: what the user waits for and what janks, per view, on any project folder.
 * The real UI bundle in headless Chromium with the real Python engine over stdio (harness.mjs).
 *
 *   node tests/e2e/perf.mjs --project <folder> [--label L] [--gpu off|on|both] [--size 1480x940]
 *        [--views map,logs,...] [--out r.json] [--md r.md] [--shots <dir>] [--switches 20]
 *   node tests/e2e/perf.mjs --sample drogon            (a bundled sample instead of a folder)
 *
 * Wrap runs on a large project in the shared lock (one heavy job on the machine at a time).
 *
 * GPU configurations (Chromium flags):
 *   off (primary)  --disable-gpu --use-angle=swiftshader --enable-unsafe-swiftshader: everything
 *                  is rasterised on the CPU, WebGL runs on SwiftShader (software)
 *   on             Chromium's default headless flags. NOTE: a container has no GPU, so "on" means
 *                  the GPU process with ANGLE on SwiftShader - the renderer string is recorded.
 *
 * Per view: navigation -> settled frame (no API call in flight, none started for 300 ms, two
 * animation frames after the last answer), then interactions (filter zone / rule / well toggle,
 * curve, pan / zoom / rotate / brush / lasso with real pointer gestures, scrolling and typing in
 * lists, switching wells, opening the plot dock). For each: time to the settled frame, frame
 * times while it ran (frames over 50 ms, over 100 ms, the worst), API calls fired, bytes
 * received, answers already superseded when they came (createQuery counters), DOM nodes, JS heap.
 * Then the JS heap after N view switches (garbage collected before reading).
 * Output: JSON (--out) and a Markdown table (--md, also printed).
 */
import { execSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import { dirname, resolve } from 'node:path';
import { launch, REPO } from './harness.mjs';

function parseArgs(argv) {
  const o = {};
  for (let i = 0; i < argv.length; i++) {
    if (!argv[i].startsWith('--')) continue;
    const next = argv[i + 1];
    if (next === undefined || next.startsWith('--')) o[argv[i].slice(2)] = true;
    else o[argv[i++].slice(2)] = next;
  }
  return o;
}
const args = parseArgs(process.argv.slice(2));

// ----------------------------------------------------------------------------- scenario definitions
/**
 * What each measurement is, recorded with every result. `budget`: the target at tier L with the
 * GPU off (the brief's budgets): `settleMs` for the time to the settled frame, `frameMs` for the
 * worst frame while the gesture runs (30 fps -> 33 ms typical, none over 100 ms for 2D; 15 fps
 * for 3D under software rendering).
 */
export const SETTLED =
  'no API call in flight and none started or answered for 300 ms (500 ms after a navigation), then the second animation frame after the last answer or the last input event';
export const SCENARIOS = {
  open: { action: 'setView(<view>) through the test hook, as a sidebar click', user: 'opens the view', budget: { settleMs: 1000 } },
  scroll: { action: '10 mouse-wheel steps of 500 px over the content pane, 20 ms apart', user: 'scrolls the page of cards / tables', budget: { frameMs: 100 } },
  wellPicker: { action: 'click the filter bar Wells picker; then type "A-1" (60 ms/key); then tick the first listed well', user: 'picks wells from a long list', budget: { settleMs: 300, frameMs: 100 } },
  zone: { action: 'filter zones = the 4th-6th zone (global filter), then reset', user: 'changes the zone filter', budget: { settleMs: 300 } },
  rule: { action: 'data-quality rule max inclination 60 deg, then reset', user: 'adds a filter rule', budget: { settleMs: 300 } },
  wellToggle: { action: 'filter wells = all logged wells but the first, then reset', user: 'switches one well off', budget: { settleMs: 300 } },
  curve: { action: "view's curve setting -> another continuous curve (PHI/VSH/SW/GR first), then back", user: 'changes the property shown', budget: { settleMs: 300 } },
  pan: { action: 'mouse drag across the centre of the canvas, 3 legs of 15 steps', user: 'pans the map / log tracks', budget: { frameMs: 100, fps: 30 } },
  zoom: { action: '8 wheel steps of 240 px (4 in, 4 out), 30 ms apart', user: 'zooms', budget: { frameMs: 100, fps: 30 } },
  hover: { action: 'pointer moved across the canvas in 40 steps (no button)', user: 'reads tooltips', budget: { frameMs: 50 } },
  lasso: { action: 'Shift-drag a square lasso over the middle of the map; budget counted from mouse-up', user: 'marks wells by area', budget: { settleMs: 500, frameMs: 100, afterInput: true } },
  dockOpen: { action: 'open the plot dock (setDock open)', user: 'opens the plots under the view', budget: { settleMs: 1000 } },
  brush: { action: 'drag on the docked histogram across 4 positions, 10 steps each; settled = after mouse-up', user: 'brushes a value range (linked views)', budget: { settleMs: 500, frameMs: 100, afterInput: true } },
  switchWell: { action: 'log viewer well -> the next of 5 logged wells, one after the other (mean, worst kept)', user: 'steps through wells', budget: { settleMs: 300 } },
  wellList: { action: '12 wheel steps of 400 px over the log viewer well list', user: 'scrolls the well list', budget: { frameMs: 100 } },
  search: { action: 'type "NX7-A-1" in the log viewer well search, 60 ms/key', user: 'searches a well', budget: { frameMs: 100 } },
  correlation: { action: 'log viewer mode -> correlation, then back', user: 'opens the correlation panel', budget: { settleMs: 1000 } },
  rotate: { action: 'drag on the 3D canvas, 3 legs of 20 steps', user: 'orbits the 3D scene', budget: { frameMs: 67, fps: 15 } },
};
const [width, height] = String(args.size ?? '1480x940').split('x').map(Number);
const ALL_VIEWS = ['overview', 'map', 'logs', 'statistics', 'spatial', 'view3d', 'gridqc', 'modeling', 'simready'];
const views = args.views ? String(args.views).split(',') : ALL_VIEWS;
const gpus = args.gpu === 'both' ? ['off', 'on'] : [args.gpu === 'on' ? 'on' : 'off'];
const switches = Number(args.switches ?? 20);
const label = args.label ?? (args.project ? String(args.project).replace(/\/+$/, '').split('/').pop() : args.sample);
const shots = args.shots ? resolve(String(args.shots)) : null;
if (shots) mkdirSync(shots, { recursive: true });
const NAV_TIMEOUT = Number(args.timeout ?? 600_000);

export const GPU_FLAGS = {
  off: ['--disable-gpu', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
  on: [],
};

// ----------------------------------------------------------------------------- page instrumentation
/** installed once after launch: bridge call log (bytes, times) and a frame recorder */
function instrument() {
  const P = (window.__perf = {
    calls: [],
    frames: [],
    recording: false,
    lastActivity: 0,
    inflight: 0,
  });
  const api = window.pywebview.api;
  const orig = api.call;
  api.call = async (m, p) => {
    const rec = { m, t0: performance.now(), t1: 0, bytes: 0 };
    P.calls.push(rec);
    P.inflight++;
    P.lastActivity = rec.t0;
    try {
      const r = await orig(m, p);
      rec.bytes = typeof r === 'string' ? r.length : 0;
      return r;
    } finally {
      rec.t1 = performance.now();
      P.inflight--;
      P.lastActivity = rec.t1;
    }
  };
  let last = 0;
  const loop = (t) => {
    if (!P.recording) return;
    if (last) P.frames.push([last, t]);
    last = t;
    requestAnimationFrame(loop);
  };
  P.start = () => {
    P.frames = [];
    P.mark = performance.now();
    P.callsFrom = P.calls.length;
    P.q0 = window.__logatlas.queryStats();
    last = 0;
    P.recording = true;
    requestAnimationFrame(loop);
    return P.mark;
  };
  /** resolve when nothing is in flight and nothing started or ended for `quiet` ms */
  P.settle = (quiet = 300, timeout = 600000) =>
    new Promise((res) => {
      const t0 = performance.now();
      const tick = () => {
        const now = performance.now();
        const busy = P.inflight > 0 || window.__logatlas.pending() > 0;
        if ((!busy && now - Math.max(P.lastActivity, P.inputEnd ?? 0) > quiet) || now - t0 > timeout) res(now - t0 > timeout);
        else setTimeout(tick, 25);
      };
      tick();
    });
  P.stop = () => {
    P.recording = false;
    const mark = P.mark;
    const calls = P.calls.slice(P.callsFrom);
    const lastEnd = Math.max(P.inputEnd ?? mark, ...calls.map((c) => c.t1));
    // the settled frame: the second animation frame that started after the last answer (or input)
    const after = P.frames.filter(([, t]) => t >= lastEnd);
    const settledAt = after.length > 1 ? after[1][1] : after.length ? after[0][1] : lastEnd;
    const durs = P.frames.map(([a, b]) => b - a);
    const q1 = window.__logatlas.queryStats();
    return {
      settleMs: Math.round(settledAt - mark),
      // from the end of the input (mouse-up, last key) to the settled frame: what the user waits for after acting
      afterInputMs: P.inputEnd ? Math.round(settledAt - P.inputEnd) : null,
      inputMs: P.inputEnd ? Math.round(P.inputEnd - mark) : null,
      lastAnswerMs: calls.length ? Math.round(Math.max(...calls.map((c) => c.t1)) - mark) : 0,
      calls: calls.length,
      methods: [...new Set(calls.map((c) => c.m))].join(' '),
      bytes: calls.reduce((s, c) => s + c.bytes, 0),
      superseded: q1.superseded - P.q0.superseded,
      frames: durs.length,
      long50: durs.filter((d) => d > 50).length,
      long100: durs.filter((d) => d > 100).length,
      worstFrame: Math.round(Math.max(0, ...durs)),
      nodes: document.getElementsByTagName('*').length,
    };
  };
}

// ----------------------------------------------------------------------------- run one configuration
async function runConfig(gpu) {
  const app = await launch({ width, height, theme: 'light', chromiumArgs: GPU_FLAGS[gpu] });
  const { page } = app;
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Performance.enable');
  await page.evaluate(instrument);
  const metrics = async () => {
    const { metrics: m } = await cdp.send('Performance.getMetrics');
    const g = (k) => m.find((x) => x.name === k)?.value ?? 0;
    return { heapMB: +(g('JSHeapUsedSize') / 1e6).toFixed(1), domNodes: g('Nodes') };
  };
  const gc = async () => {
    await cdp.send('HeapProfiler.enable');
    await cdp.send('HeapProfiler.collectGarbage');
  };
  const renderer = await page.evaluate(() => {
    const gl = document.createElement('canvas').getContext('webgl2') || document.createElement('canvas').getContext('webgl');
    if (!gl) return 'none';
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
  });
  const env = await page.evaluate(() => ({ dpr: window.devicePixelRatio, ua: navigator.userAgent, reducedMotion: matchMedia('(prefers-reduced-motion: reduce)').matches, settings: window.__logatlas.perfSettings?.() ?? null }));
  const out = {
    gpu,
    flags: GPU_FLAGS[gpu],
    browser: `${app.browser.browserType().name()} ${app.browser.version()}`,
    userAgent: env.ua,
    renderer,
    softwareRendering: renderer === 'none' || /swiftshader|llvmpipe|software|basic render/i.test(renderer),
    size: `${width}x${height}`,
    deviceScaleFactor: env.dpr,
    reducedMotion: env.reducedMotion,
    uiSettings: env.settings,
    open: null,
    views: {},
    memory: null,
    problems: [],
  };
  const hook = (fn, a) => page.evaluate(fn, a);
  const idle = () => app.idle(NAV_TIMEOUT);

  /** measure `fn` (which performs the interaction) to the settled frame */
  async function measure(fn, { quiet = 300 } = {}) {
    await hook(() => {
      window.__perf.inputEnd = undefined;
      return window.__perf.start();
    });
    await fn();
    await hook(() => (window.__perf.inputEnd = performance.now()));
    const timedOut = await page.evaluate(([q, t]) => window.__perf.settle(q, t), [quiet, NAV_TIMEOUT]);
    const r = await hook(() => window.__perf.stop());
    if (timedOut) r.timedOut = true;
    return r;
  }
  async function drag(points, { shift = false, steps = 6 } = {}) {
    if (shift) await page.keyboard.down('Shift');
    await page.mouse.move(points[0][0], points[0][1]);
    await page.mouse.down();
    for (const [x, y] of points.slice(1)) await page.mouse.move(x, y, { steps });
    await page.mouse.up();
    if (shift) await page.keyboard.up('Shift');
  }
  const box = async (sel) => {
    const l = page.locator(sel).first();
    if (!(await l.count())) return null;
    return l.boundingBox();
  };

  // ------------------------------------------------------------------ open
  const t0 = Date.now();
  if (args.project) {
    const ok = await hook((p) => window.__logatlas.openProject(p), resolve(String(args.project)));
    if (!ok) throw new Error(`open failed: ${(await app.state()).openError}`);
  } else await hook((s) => window.__logatlas.openSample(s), String(args.sample ?? 'drogon'));
  await idle();
  out.open = { ms: Date.now() - t0, ...(await metrics()) };
  const summary = await hook(() => window.pywebview.api.call('project_summary', '{}').then((t) => JSON.parse(t).result));
  const zones = summary.zones.map((z) => z.name);
  const logged = summary.wells.filter((w) => w.nSamples > 0).map((w) => w.name);
  const curves = summary.curves.filter((c) => !c.discrete).map((c) => c.name);
  out.project = {
    name: summary.name,
    wells: summary.wells.length,
    loggedWells: logged.length,
    samples: summary.wells.reduce((a, w) => a + (w.nSamples ?? 0), 0),
    zones: zones.length,
    curves: summary.curves.length,
    grid: !!summary.grid,
    gridCells: summary.grid?.nCells ?? 0,
    gridDimensions: summary.grid?.dimensions ?? null,
  };
  const filter0 = (await app.state()).filter;
  const resetFilter = async () => {
    await hook((f) => window.__logatlas.setFilter({ wells: f.wells ?? null, zones: f.zones ?? null, maxInclination: null }), filter0);
    await idle();
  };
  const zoneChange = async () => {
    const r = await measure(() => hook((z) => window.__logatlas.setFilter({ zones: z }), zones.slice(3, 6).length ? zones.slice(3, 6) : zones.slice(0, 1)));
    await resetFilter();
    return r;
  };
  const ruleChange = async () => {
    const r = await measure(() => hook(() => window.__logatlas.setFilter({ maxInclination: 60 })));
    await resetFilter();
    return r;
  };
  const wellToggle = async () => {
    const r = await measure(() => hook((w) => window.__logatlas.setFilter({ wells: w }), logged.slice(1)));
    await resetFilter();
    return r;
  };
  const curveChange = (view) => async () => {
    const cur = (await hook((v) => window.__logatlas.viewState(v), view)).curve;
    const next = curves.find((c) => c !== cur && /PHI|VSH|SW|GR/.test(c)) ?? curves.find((c) => c !== cur);
    const r = await measure(() => hook(([v, c]) => window.__logatlas.viewState(v, { curve: c }), [view, next]));
    await hook(([v, c]) => window.__logatlas.viewState(v, { curve: c }), [view, cur]);
    await idle();
    return r;
  };
  /** pan (drag) and zoom (wheel) over a canvas: frame times */
  const pan = (sel) => async () => {
    const b = await box(sel);
    if (!b) return { skipped: `no ${sel}` };
    const cx = b.x + b.width / 2;
    const cy = b.y + b.height / 2;
    return measure(() => drag([[cx, cy], [cx + b.width * 0.2, cy + b.height * 0.15], [cx - b.width * 0.1, cy - b.height * 0.1], [cx, cy]], { steps: 15 }));
  };
  const zoom = (sel) => async () => {
    const b = await box(sel);
    if (!b) return { skipped: `no ${sel}` };
    return measure(async () => {
      await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
      for (let i = 0; i < 8; i++) {
        await page.mouse.wheel(0, i < 4 ? -240 : 240);
        await page.waitForTimeout(30);
      }
    });
  };
  const hover = (sel) => async () => {
    const b = await box(sel);
    if (!b) return { skipped: `no ${sel}` };
    return measure(async () => {
      await page.mouse.move(b.x + 10, b.y + b.height * 0.3);
      await page.mouse.move(b.x + b.width - 10, b.y + b.height * 0.7, { steps: 40 });
    });
  };
  const dockOpen = async () => {
    const r = await measure(() => hook(() => window.__logatlas.setDock({ open: true })));
    return r;
  };
  const dockBrush = async () => {
    await hook(() => window.__logatlas.setDock({ open: true }));
    await idle();
    const hb = await box('section.panel[aria-label^="Distribution"] svg[role="img"]');
    if (!hb) return { skipped: 'no docked histogram' };
    const hx = (f) => hb.x + 48 + f * (hb.width - 62);
    const y = hb.y + hb.height * 0.5;
    const r = await measure(() => drag([[hx(0.3), y], [hx(0.5), y], [hx(0.7), y], [hx(0.6), y]], { steps: 10 }));
    await hook(() => window.__logatlas.setMarking(null));
    await idle();
    return r;
  };
  const dockClose = async () => {
    await hook(() => window.__logatlas.setDock({ open: false }));
    await idle();
    return null;
  };
  const mapLasso = async () => {
    const b = await box('canvas[aria-label^="Map of wells"]');
    if (!b) return { skipped: 'no map canvas' };
    const p = (fx, fy) => [b.x + b.width * fx, b.y + b.height * fy];
    const r = await measure(() => drag([p(0.3, 0.3), p(0.6, 0.3), p(0.6, 0.6), p(0.3, 0.6), p(0.3, 0.3)], { shift: true }));
    await hook(() => window.__logatlas.setMarking(null));
    await idle();
    return r;
  };
  const switchWells = async () => {
    const order = logged.slice(0, 6);
    const res = [];
    for (const w of order.slice(1)) res.push(await measure(() => hook((x) => window.__logatlas.viewState('logs', { well: x }), w)));
    // report the mean, the worst kept in the JSON
    const worst = res.reduce((a, b) => (b.settleMs > a.settleMs ? b : a));
    return { ...worst, settleMs: Math.round(res.reduce((s, r) => s + r.settleMs, 0) / res.length), worstSettleMs: worst.settleMs, n: res.length };
  };
  const scrollList = (sel) => async () => {
    const b = await box(sel);
    if (!b) return { skipped: `no ${sel}` };
    return measure(async () => {
      await page.mouse.move(b.x + b.width / 2, b.y + Math.min(b.height / 2, 200));
      for (let i = 0; i < 12; i++) {
        await page.mouse.wheel(0, 400);
        await page.waitForTimeout(20);
      }
    });
  };
  const typeSearch = (sel, text) => async () => {
    const l = page.locator(sel).first();
    if (!(await l.count())) return { skipped: `no ${sel}` };
    await l.click();
    const r = await measure(() => page.keyboard.type(text, { delay: 60 }));
    await l.fill('');
    await idle();
    return r;
  };
  /** the filter bar's well picker: open it, type a search, toggle one well, close it */
  const wellPicker = async () => {
    const trig = page.locator('.ms .trigger', { has: page.locator('.pre', { hasText: /^Wells$/ }) }).first();
    if (!(await trig.count())) return { skipped: 'no well picker' };
    const opened = await measure(() => trig.click());
    const typed = await measure(() => page.keyboard.type('A-1', { delay: 60 }));
    const opt = page.locator('.ms .pop li[role="option"] input[type="checkbox"]').first();
    const toggled = (await opt.count()) ? await measure(() => opt.click()) : null;
    await page.keyboard.press('Escape');
    await resetFilter();
    return { ...opened, typeSettleMs: typed.settleMs, typeWorstFrame: typed.worstFrame, typeLong50: typed.long50, toggleSettleMs: toggled?.settleMs, toggleCalls: toggled?.calls };
  };
  const rotate = async () => {
    const b = await box('.v3d .stage canvas');
    if (!b) return { skipped: 'no 3D canvas' };
    const cx = b.x + b.width / 2;
    const cy = b.y + b.height / 2;
    return measure(() => drag([[cx, cy], [cx + 200, cy + 40], [cx - 100, cy - 30], [cx, cy]], { steps: 20 }));
  };
  const scrollPage = async () => {
    const b = await box('.content');
    if (!b) return { skipped: 'no content' };
    return measure(async () => {
      await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
      for (let i = 0; i < 10; i++) {
        await page.mouse.wheel(0, 500);
        await page.waitForTimeout(20);
      }
      await page.mouse.move(2, 2);
    });
  };
  const mode = (view, patch) => async () => {
    const before = await hook((v) => window.__logatlas.viewState(v), view);
    const r = await measure(() => hook(([v, p]) => window.__logatlas.viewState(v, p), [view, patch]));
    const restore = Object.fromEntries(Object.keys(patch).map((k) => [k, before[k]]));
    await hook(([v, p]) => window.__logatlas.viewState(v, p), [view, restore]);
    await idle();
    return r;
  };

  const MAP = 'canvas[aria-label^="Map of wells"]';
  const TRACKS = '[aria-label^="Log tracks"]';
  const INTERACTIONS = {
    overview: { scroll: scrollPage },
    map: { wellPicker, zone: zoneChange, rule: ruleChange, wellToggle, curve: curveChange('map'), pan: pan(MAP), zoom: zoom(MAP), hover: hover(MAP), lasso: mapLasso, dockOpen, brush: dockBrush, dockClose },
    logs: { switchWell: switchWells, wellList: scrollList('[role="listbox"][aria-label="Wells"]'), search: typeSearch('input[aria-label="Search wells"]', 'NX7-A-1'), pan: pan(TRACKS), zoom: zoom(TRACKS), zone: zoneChange, correlation: mode('logs', { mode: 'correlation' }) },
    statistics: { zone: zoneChange, curve: curveChange('statistics'), rule: ruleChange, wellToggle, scroll: scrollPage },
    spatial: { zone: zoneChange, curve: curveChange('spatial') },
    view3d: { rotate, zoom: zoom('.v3d .stage canvas'), zone: zoneChange, dockOpen, brush: dockBrush, dockClose },
    gridqc: { zone: zoneChange, scroll: scrollPage },
    modeling: {},
    simready: {},
  };
  const only = args.interactions ? new Set(String(args.interactions).split(',')) : null;

  for (const v of views) {
    const rec = { nav: null, interactions: {} };
    out.views[v] = rec;
    await page.mouse.move(2, 2);
    try {
      rec.nav = await measure(() => hook((x) => window.__logatlas.setView(x), v), { quiet: 500 });
      Object.assign(rec.nav, await metrics());
      console.error(`[${gpu}] ${v}: open ${rec.nav.settleMs} ms, ${rec.nav.calls} calls, ${(rec.nav.bytes / 1e6).toFixed(2)} MB, worst frame ${rec.nav.worstFrame} ms`);
      if (shots) {
        await page.mouse.move(2, 2);
        await page.waitForTimeout(200);
        await page.screenshot({ path: `${shots}/${label}-${v}-${gpu}-${width}x${height}.png` });
      }
      for (const [name, fn] of Object.entries(INTERACTIONS[v] ?? {})) {
        if (only && !only.has(name) && !name.startsWith('dock')) continue;
        try {
          const r = await fn();
          if (r) {
            rec.interactions[name] = r;
            console.error(`[${gpu}] ${v}.${name}: ${r.skipped ? 'skipped: ' + r.skipped : `${r.settleMs} ms, ${r.calls} calls, ${(r.bytes / 1e6).toFixed(2)} MB, superseded ${r.superseded}, long frames ${r.long50}/${r.frames}, worst ${r.worstFrame} ms`}`);
          }
        } catch (e) {
          rec.interactions[name] = { error: String(e.message ?? e).split('\n')[0] };
          console.error(`[${gpu}] ${v}.${name}: ERROR ${e.message}`);
          await page.keyboard.up('Shift').catch(() => {});
          await page.mouse.up().catch(() => {});
        }
      }
    } catch (e) {
      rec.error = String(e.message ?? e).split('\n')[0];
      console.error(`[${gpu}] ${v}: ERROR ${rec.error}`);
    }
  }

  // ------------------------------------------------------------------ memory over view switches
  if (switches > 0) {
    const cycle = views.filter((v) => ['map', 'logs', 'statistics', 'view3d', 'overview', 'spatial'].includes(v));
    if (cycle.length > 1) {
      await gc();
      const before = await metrics();
      const t = Date.now();
      for (let i = 0; i < switches; i++) {
        await hook((x) => window.__logatlas.setView(x), cycle[i % cycle.length]);
        await idle();
      }
      await gc();
      const after = await metrics();
      out.memory = { switches, cycle, before, after, ms: Date.now() - t };
      console.error(`[${gpu}] ${switches} view switches: heap ${before.heapMB} -> ${after.heapMB} MB, DOM nodes ${before.domNodes} -> ${after.domNodes}`);
    }
  }
  out.problems = app.problems();
  out.calls = app.calls.length;
  await app.close();
  return out;
}

// ----------------------------------------------------------------------------- report
const fmtMs = (ms) => (ms == null ? '' : ms >= 10000 ? `${(ms / 1000).toFixed(1)} s` : ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${ms} ms`);
const fmtMB = (b) => (b >= 1e5 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.round(b / 1e3)} KB`);
/** ' ✓' / ' ✗' against the scenario's budget (blank when it has none) */
function verdict(name, x) {
  const b = SCENARIOS[name]?.budget;
  if (!b) return '';
  const settle = b.afterInput && x.afterInputMs != null ? x.afterInputMs : x.settleMs;
  const ok = (b.settleMs == null || settle <= b.settleMs) && (b.frameMs == null || x.worstFrame <= b.frameMs);
  return ok ? ' ✓' : ' ✗';
}
export function markdown(result) {
  const lines = [];
  for (const r of result.runs) {
    lines.push(`### ${result.label} - GPU ${r.gpu} (${r.renderer}${r.softwareRendering ? ', software' : ''}), ${r.size} @${r.deviceScaleFactor}x, ${r.browser}`, '');
    if (result.machine) lines.push(`Machine: ${result.machine.os}, ${result.machine.cpus} cores, ${result.machine.ramGB} GB; commit ${result.machine.commit}${result.machine.uncommittedChanges ? ' + local changes' : ''}; bundle ${(result.machine.bundleBytes / 1e6).toFixed(2)} MB. ✓ / ✗: the scenario's budget (JSON \`scenarios\`).`, '');
    lines.push(`Open project: ${fmtMs(r.open.ms)}; ${r.project.wells} wells, ${(r.project.samples / 1e6).toFixed(2)} M samples, ${r.project.zones} zones${r.project.grid ? `, grid ${(r.project.gridCells / 1e6).toFixed(2)} M cells` : ''}.`, '');
    lines.push('| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame | DOM nodes | JS heap |');
    lines.push('|---|---|---|---|---|---|---|---|---|');
    for (const [v, rec] of Object.entries(r.views)) {
      if (rec.error) {
        lines.push(`| **${v}** | error: ${rec.error} | | | | | | | |`);
        continue;
      }
      const n = rec.nav;
      lines.push(`| **${v}** (open)${verdict('open', n)} | ${fmtMs(n.settleMs)}${n.timedOut ? ' (timeout)' : ''} | ${n.calls} | ${fmtMB(n.bytes)} | ${n.superseded} | ${n.long50} / ${n.frames} | ${fmtMs(n.worstFrame)} | ${n.domNodes ?? n.nodes} | ${n.heapMB ?? ''} MB |`);
      for (const [name, x] of Object.entries(rec.interactions)) {
        if (x.skipped || x.error) {
          lines.push(`| ${v}.${name} | ${x.skipped ? 'skipped' : 'error'}: ${x.skipped ?? x.error} | | | | | | | |`);
          continue;
        }
        if (x.typeSettleMs != null) lines.push(`| ${v}.${name}: type 3 chars / toggle a well | ${fmtMs(x.typeSettleMs)} / ${fmtMs(x.toggleSettleMs)} | ${x.toggleCalls ?? ''} | | | ${x.typeLong50} | ${fmtMs(x.typeWorstFrame)} | | |`);
        lines.push(`| ${v}.${name}${verdict(name, x)} | ${fmtMs(x.settleMs)}${x.worstSettleMs ? ` (worst ${fmtMs(x.worstSettleMs)})` : ''}${x.timedOut ? " (timeout)" : ""}${x.afterInputMs != null && x.inputMs > 200 ? ` (${fmtMs(x.afterInputMs)} after the input)` : ""} | ${x.calls} | ${fmtMB(x.bytes)} | ${x.superseded} | ${x.long50} / ${x.frames} | ${fmtMs(x.worstFrame)} | ${x.nodes} | |`);
      }
    }
    if (r.memory) lines.push('', `JS heap over ${r.memory.switches} view switches (${r.memory.cycle.join(', ')}; after GC): ${r.memory.before.heapMB} -> ${r.memory.after.heapMB} MB; DOM nodes ${r.memory.before.domNodes} -> ${r.memory.after.domNodes}.`);
    if (r.problems.length) lines.push('', `Problems: ${r.problems.length}`, ...r.problems.slice(0, 10).map((p) => `* ${p.split('\n')[0]}`));
    lines.push('');
  }
  return lines.join('\n');
}

function machine() {
  let commit = null;
  let dirty = null;
  try {
    commit = execSync('git rev-parse --short HEAD', { cwd: REPO }).toString().trim();
    dirty = execSync('git status --porcelain -- frontend/src logatlas tests/e2e', { cwd: REPO }).toString().trim().length > 0;
  } catch {
    /* not a git checkout */
  }
  let bundleBytes = null;
  try {
    bundleBytes = readFileSync(resolve(REPO, 'logatlas/web/index.html')).length;
  } catch {
    /* no bundle */
  }
  return {
    os: `${os.type()} ${os.release()} (${os.platform()} ${os.arch()})`,
    cpus: os.cpus().length,
    cpuModel: os.cpus()[0]?.model ?? null,
    ramGB: +(os.totalmem() / 1e9).toFixed(1),
    node: process.version,
    commit,
    uncommittedChanges: dirty,
    bundleBytes,
  };
}

// ----------------------------------------------------------------------------- compare two result files
/** node tests/e2e/perf.mjs --compare before.json after.json  -> a table of settled times / worst frames and ratios */
function compare(aPath, bPath) {
  const A = JSON.parse(readFileSync(aPath, 'utf8'));
  const B = JSON.parse(readFileSync(bPath, 'utf8'));
  const lines = [`Comparing ${aPath} (a) with ${bPath} (b)`, ''];
  for (const rb of B.runs) {
    const ra = A.runs.find((r) => r.gpu === rb.gpu);
    if (!ra) continue;
    lines.push(`### GPU ${rb.gpu}: ${A.label} -> ${B.label}`, '');
    lines.push('| view / interaction | settled a | settled b | b/a | worst frame a | worst frame b | frames > 50 ms a / b | calls a / b | superseded a / b |');
    lines.push('|---|---|---|---|---|---|---|---|---|');
    for (const [v, vb] of Object.entries(rb.views)) {
      const va = ra.views[v];
      if (!va || !va.nav || !vb.nav) continue;
      const row = (name, x, y) => {
        if (!x || !y || x.skipped || y.skipped || x.error || y.error) return;
        const ratio = x.settleMs ? (y.settleMs / x.settleMs).toFixed(2) : '';
        lines.push(`| ${name} | ${fmtMs(x.settleMs)} | ${fmtMs(y.settleMs)} | ${ratio} | ${fmtMs(x.worstFrame)} | ${fmtMs(y.worstFrame)} | ${x.long50} / ${y.long50} | ${x.calls} / ${y.calls} | ${x.superseded} / ${y.superseded} |`);
      };
      row(`**${v}** (open)`, va.nav, vb.nav);
      for (const k of Object.keys(vb.interactions)) row(`${v}.${k}`, va.interactions[k], vb.interactions[k]);
    }
    if (ra.memory && rb.memory) lines.push('', `JS heap after view switches: ${ra.memory.after.heapMB} -> ${rb.memory.after.heapMB} MB`);
    lines.push('');
  }
  return lines.join('\n');
}
if (args.render) {
  // the Markdown table of a result file: node tests/e2e/perf.mjs --render result.json
  console.log(markdown(JSON.parse(readFileSync(String(args.render), 'utf8'))));
  process.exit(0);
}
if (args.compare) {
  const rest = process.argv.slice(process.argv.indexOf('--compare') + 1);
  console.log(compare(rest[0], rest[1]));
  process.exit(0);
}

const result = {
  label,
  date: new Date().toISOString(),
  project: args.project ?? args.sample ?? 'drogon',
  command: `node tests/e2e/perf.mjs ${process.argv.slice(2).join(' ')}`,
  machine: machine(),
  settled: SETTLED,
  scenarios: SCENARIOS,
  runs: [],
};
let failed = false;
for (const g of gpus) {
  try {
    result.runs.push(await runConfig(g));
  } catch (e) {
    failed = true;
    console.error(`GPU ${g}: ${e.stack ?? e}`);
  }
}
const md = markdown(result);
console.log(md);
if (args.out) {
  mkdirSync(dirname(resolve(String(args.out))), { recursive: true });
  writeFileSync(resolve(String(args.out)), JSON.stringify(result, null, 1));
}
if (args.md) writeFileSync(resolve(String(args.md)), md);
process.exit(failed ? 1 : 0);
