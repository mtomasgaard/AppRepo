#!/usr/bin/env node
/**
 * Linked views, end to end with real pointer gestures (docs/linked-views.md): brush a docked
 * histogram, lasso a docked crossplot, Shift-click wells on the map, lasso wells in 3D, mark a
 * depth interval in the log viewer - and check after each step that the marking is what the
 * gesture says, that every linked view draws without errors, and that Keep only / Exclude /
 * Exclude as intervals change the filter or the exclusions and can be undone.
 *
 *   cd frontend && npm run e2e                          (runs after the smoke test)
 *   node tests/e2e/linked.mjs --sample volve --theme dark --size 1100x700
 *   node tests/e2e/linked.mjs --shots tests/e2e/out/linked     (also writes a PNG per workflow)
 *   --brush 0.6     where on the value axis the histogram brush starts (0..1, default 0.72)
 *
 * The sample is copied to a temporary folder first: "Exclude as intervals" saves a sidecar
 * file beside the project, and the bundled sample must stay as it is.
 */
import { cpSync, mkdirSync, mkdtempSync, readdirSync, rmSync, symlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { launch } from './harness.mjs';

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
const sample = args.sample ?? 'drogon';
const theme = args.theme === 'dark' ? 'dark' : 'light';
const [width, height] = String(args.size ?? '1480x940').split('x').map(Number);
const shots = args.shots ? resolve(String(args.shots)) : null;
const brushFrom = Math.min(0.9, Math.max(0.05, Number(args.brush ?? 0.72)));
if (shots) mkdirSync(shots, { recursive: true });

const failures = [];
const log = (...a) => console.log(...a);
const check = (ok, what) => {
  log(`  ${ok ? 'ok  ' : 'FAIL'} ${what}`);
  if (!ok) failures.push(what);
};

const t0 = Date.now();
const app = await launch({ width, height, theme, scale: Number(args.scale ?? 1) });
const { page } = app;
let tmp = null;
let reported = 0;
/** no console / page / API errors since the last call */
const clean = (where) => {
  const p = app.problems().slice(reported);
  reported += p.length;
  check(p.length === 0, `${where}: no errors${p.length ? '\n      ' + p.join('\n      ') : ''}`);
};
const hook = (fn, arg) => page.evaluate(fn, arg);
const state = () => app.state();
const shot = async (name) => {
  if (!shots) return;
  await page.mouse.move(2, 2); // no hover read-out in the picture
  await app.idle();
  await page.waitForTimeout(350);
  await app.shot(join(shots, `${sample}-${theme}-${width}x${height}-${name}.png`));
};
const setMarking = async (m) => {
  await hook((x) => window.__logatlas.setMarking(x), m);
  await app.idle();
};
const act = async (action, reason) => {
  await hook(([a, r]) => window.__logatlas.markAction(a, r), [action, reason]);
  await app.idle();
};
/** drag through client points with the mouse (modifiers held meanwhile) */
async function drag(points, { shift = false, alt = false } = {}) {
  if (shift) await page.keyboard.down('Shift');
  if (alt) await page.keyboard.down('Alt');
  await page.mouse.move(points[0][0], points[0][1]);
  await page.mouse.down();
  for (const [x, y] of points.slice(1)) await page.mouse.move(x, y, { steps: 6 });
  await page.mouse.up();
  if (alt) await page.keyboard.up('Alt');
  if (shift) await page.keyboard.up('Shift');
  await app.idle();
}

try {
  // ---------------------------------------------------------------- a private copy of the sample
  const projectSummary = () => hook(() => window.pywebview.api.call('project_summary', '{}').then((t) => JSON.parse(t).result));
  await app.openSample(sample);
  const source = (await projectSummary()).path;
  tmp = mkdtempSync(join(tmpdir(), 'logatlas-linked-'));
  for (const name of readdirSync(source)) {
    if (name.startsWith('logatlas.')) continue; // the user's own edits stay out of the test
    if (name === 'grid') symlinkSync(join(source, name), join(tmp, name));
    else cpSync(join(source, name), join(tmp, name), { recursive: true });
  }
  const opened = await hook((p) => window.__logatlas.openProject(p), tmp);
  if (!opened) throw new Error(`could not open the copy of ${sample}: ${(await state()).openError}`);
  await app.idle();
  const summary = await projectSummary();
  const logged = summary.wells.filter((w) => w.nSamples > 0).map((w) => w.name);
  const lateral = [...summary.wells].filter((w) => w.nSamples > 0).sort((a, b) => (b.maxInclination ?? 0) - (a.maxInclination ?? 0))[0]?.name;
  log(`linked views on ${summary.name}: ${summary.wells.length} wells (${logged.length} logged), steepest ${lateral} [${theme}, ${width}x${height}]`);
  const filtered0 = (await state()).filter;

  // ---------------------------------------------------------------- (a) brush a docked histogram
  await app.view('map');
  let st = await state();
  check(!st.marking.active && st.dock.open === false, 'starts with nothing marked and the dock closed');
  await page.getByRole('button', { name: 'Plots', exact: true }).click();
  await app.idle();
  check((await state()).dock.open, 'the Plots button opens the dock');
  const hist = page.locator('section.panel[aria-label^="Distribution"] svg[role="img"]');
  const hb = await hist.boundingBox();
  // the high tail: from part-way along the value axis to beyond its right end (an open-ended range)
  const hx = (f) => hb.x + 48 + f * (hb.width - 48 - 14);
  await drag([[hx(brushFrom), hb.y + hb.height * 0.45], [hx((brushFrom + 1) / 2), hb.y + hb.height * 0.5], [hb.x + hb.width + 30, hb.y + hb.height * 0.5]]);
  st = await state();
  const curve = st.marking.label.split(' ')[0];
  check(st.marking.active && /≥/.test(st.marking.label), `a drag on the histogram marks an open-ended range ("${st.marking.label}")`);
  check(st.marking.totals?.nMarked > 0 && st.marking.totals.nMarked < st.marking.totals.nPass, `some, not all, samples are marked (${st.marking.totals?.nMarked} of ${st.marking.totals?.nPass})`);
  const tail = st.marking.totals?.nMarked;
  clean('map with a histogram brush');
  await shot('a-histogram-tail-on-map');
  if (shots && lateral) {
    // a closer look at the steepest well: zoom the map on it with the wheel
    const at = await hook((name) => {
      const p = window.__map?.locate(name);
      return p && document.elementFromPoint(p[0], p[1])?.tagName === 'CANVAS' ? p : null;
    }, lateral);
    if (at) {
      await page.mouse.move(at[0], at[1]);
      await page.mouse.wheel(0, -700);
      await page.waitForTimeout(250);
      await shot('a-histogram-tail-on-map-zoom');
      await page.getByRole('button', { name: /^Fit to data/ }).click();
    }
  }

  // ---------------------------------------------------------------- (b) the same marking in 3D and the logs
  await app.view('view3d');
  await page.waitForTimeout(700);
  check((await state()).marking.totals?.nMarked === tail, 'the marking survives going to the 3D view');
  clean('3D view with the marking');
  await shot('b-histogram-tail-in-3d');
  if (shots && lateral) {
    // the steepest well up close
    if (await hook((w) => window.__view3d?.frameWell(w), lateral)) {
      await page.waitForTimeout(500);
      await shot('b-histogram-tail-in-3d-lateral');
      await page.getByRole('button', { name: 'Home', exact: true }).click();
      await page.waitForTimeout(700);
    }
  }
  if (lateral) await hook((w) => window.__logatlas.highlight(w), lateral);
  await app.view('logs');
  clean('log viewer with the marking');
  await shot('b-histogram-tail-in-logs');
  await hook(() => window.__logatlas.highlight(null));

  // ---------------------------------------------------------------- (c) lasso a cluster on the crossplot
  await app.view('map');
  await page.locator('section.panel[aria-label^="Distribution"] svg[role="img"]').click({ position: { x: 60, y: 60 } });
  await app.idle();
  check(!(await state()).marking.active, 'a click in the histogram clears its brush');
  const xp = page.locator('section.panel[aria-label^="Crossplot"] .plot');
  const xb = await xp.boundingBox();
  const px = (f) => xb.x + 54 + f * (xb.width - 54 - 10);
  const py = (f) => xb.y + 10 + f * (xb.height - 10 - 36);
  await drag([[px(0.66), py(0.04)], [px(0.97), py(0.03)], [px(0.99), py(0.3)], [px(0.8), py(0.36)], [px(0.64), py(0.28)], [px(0.66), py(0.04)]]);
  st = await state();
  check(st.marking.active && /^PHIT [0-9.]+–[0-9.]+ × KLOGH /.test(st.marking.label), `a lasso on the crossplot marks an area ("${st.marking.label}")`);
  check(st.marking.totals?.nMarked > 0 && st.marking.totals.nWells >= 1, `the cluster comes from ${st.marking.totals?.nWells} wells (${st.marking.totals?.nMarked} samples)`);
  const cluster = st.marking.totals?.nMarked;
  clean('map with a crossplot lasso');
  await shot('c-crossplot-cluster-on-map');
  await app.view('view3d');
  await page.waitForTimeout(600);
  clean('3D view with a crossplot lasso');
  await shot('c-crossplot-cluster-in-3d');
  if (lateral) await hook((w) => window.__logatlas.highlight(w), lateral);
  await app.view('logs');
  clean('log viewer with a crossplot lasso');
  await shot('c-crossplot-cluster-in-logs');
  await hook(() => window.__logatlas.highlight(null));
  await app.view('statistics');
  clean('statistics with a crossplot lasso');
  await shot('c-crossplot-cluster-in-statistics');

  // Shift adds a second area, intersecting with a histogram brush narrows it
  await app.view('map');
  const xb2 = await xp.boundingBox();
  const qx = (f) => xb2.x + 54 + f * (xb2.width - 54 - 10);
  const qy = (f) => xb2.y + 10 + f * (xb2.height - 10 - 36);
  await drag([[qx(0.05), qy(0.6)], [qx(0.3), qy(0.6)], [qx(0.3), qy(0.95)], [qx(0.05), qy(0.95)], [qx(0.05), qy(0.6)]], { shift: true });
  st = await state();
  check(st.marking.totals?.nMarked >= cluster && /^2 areas on/.test(st.marking.label), `Shift-drag adds a second area ("${st.marking.label}", ${st.marking.totals?.nMarked} samples)`);

  // ---------------------------------------------------------------- (d) pick three wells on the map
  await act('clear');
  // up to three wells whose place on the map is not under a legend or a notice (logged ones first)
  const pick = [];
  await page.keyboard.down('Shift');
  for (const w of [...logged, ...summary.wells.map((x) => x.name).filter((n) => !logged.includes(n))]) {
    const at = await hook((name) => {
      const p = window.__map?.locate(name);
      return p && document.elementFromPoint(p[0], p[1])?.tagName === 'CANVAS' ? p : null;
    }, w);
    if (!at) continue;
    const before = (await state()).marking.label;
    await page.mouse.click(at[0], at[1]);
    await app.idle();
    // wells drawn on top of each other answer to one click: count a well only when the marking grew
    if ((await state()).marking.label !== before) pick.push(w);
    if (pick.length === 3) break;
  }
  await page.keyboard.up('Shift');
  st = await state();
  const expectLabel = pick.length === 1 ? pick[0] : `${pick.length} wells`;
  if (pick.length) check(st.marking.label === expectLabel, `Shift-clicking ${pick.length} wells on the map marks them ("${st.marking.label}", ${st.marking.totals?.nMarked} samples)`);
  else log('  note no well is clickable on the map at this window size (covered by the legend): well picking not exercised');
  clean('map with picked wells');
  await shot('d-three-wells-against-all');

  // ---------------------------------------------------------------- (e) make it durable, and take it back
  if (pick.length) {
    await act('keepOnly');
    st = await state();
    check(!st.marking.active && st.filter.wells?.length === pick.length, 'Keep only with picked wells becomes the filter\'s well selection');
    await shot('e-keep-only-wells');
    await act('undo');
    st = await state();
    check(st.marking.active && JSON.stringify(st.filter) === JSON.stringify(filtered0), 'Undo restores the filter and the marking');
  }

  await setMarking({ groups: [{ key: `range:${curve}`, include: [{ kind: 'range', curve, min: 0.22 }], exclude: [] }] });
  st = await state();
  const nBefore = st.marking.totals?.nPass;
  const nMarked = st.marking.totals?.nMarked;
  await act('keepOnly');
  st = await state();
  check(st.filter.selections?.length === 1 && st.filter.selections[0].mode === 'keep', 'Keep only with a value range becomes a filter rule');
  await app.view('statistics');
  clean('statistics under a keep rule');
  await shot('e-keep-only-rule');
  await act('undo');
  await act('exclude');
  st = await state();
  check(st.filter.selections?.[0]?.mode === 'exclude', 'Exclude becomes an exclude rule');
  // marking everything left: the rule removed exactly the marked samples
  await setMarking({ groups: [{ key: 'wells', include: [{ kind: 'wells', wells: summary.wells.map((w) => w.name) }], exclude: [] }] });
  st = await state();
  check(st.marking.totals?.nPass === nBefore - nMarked, `the exclude rule removed the ${nMarked} marked samples (${st.marking.totals?.nPass} left of ${nBefore})`);
  await act('clear');
  await page.getByRole('button', { name: /^Remove this rule/ }).click();
  await app.idle();
  check(!(await state()).filter.selections, 'the rule\'s chip in the filter bar removes it');

  // exclude as intervals: saved with the (copied) project, drawn in the log viewer, undone
  await app.view('logs');
  if (lateral) await hook((w) => window.__logatlas.highlight(w), lateral);
  await app.idle();
  const well = lateral ?? logged[0];
  const w = summary.wells.find((x) => x.name === well);
  const mid = (w.mdMin + w.mdMax) / 2;
  await setMarking({ groups: [{ key: 'depth', include: [{ kind: 'intervals', intervals: [{ well, mdMin: mid - 20, mdMax: mid + 20 }] }], exclude: [] }] });
  check((await state()).marking.totals?.nWells === 1, 'a depth interval marks samples in one well');
  await shot('e-depth-interval-marked');
  await act('excludeAsIntervals', 'linked-views e2e');
  st = await state();
  check(st.exclusions === 1 && !st.marking.active, `Exclude as intervals saved ${st.exclusions} exclusion`);
  clean('log viewer with the new exclusion');
  await shot('e-excluded-as-interval');
  await act('undo');
  st = await state();
  check(st.exclusions === 0 && st.marking.active, 'Undo removes the exclusion and brings the marking back');
  await act('clear');

  // ---------------------------------------------------------------- marking from the 3D view and the log viewer
  // (plots closed: in a narrow window they lie over the log viewer's right-hand controls)
  await hook(() => window.__logatlas.setDock({ open: false }));
  await page.getByRole('radio', { name: 'Mark', exact: true }).click();
  const tracks = page.locator('.canvaswrap canvas');
  const tb = await tracks.boundingBox();
  // near the left edge of the tracks: in a narrow window the plots lie over their right part
  await drag([[tb.x + 150, tb.y + tb.height * 0.3], [tb.x + 150, tb.y + tb.height * 0.6]]);
  st = await state();
  check(st.marking.active && st.marking.totals?.nWells === 1, `the Mark tool + drag marks a depth interval of the well ("${st.marking.label}")`);
  await act('clear');
  await hook(() => window.__logatlas.highlight(null));
  await hook(() => window.__logatlas.setDock({ open: true }));

  await app.view('view3d');
  await page.waitForTimeout(500);
  const stage = await page.locator('.v3d .stage canvas').boundingBox();
  const m = 6;
  await drag([[stage.x + m, stage.y + 60], [stage.x + stage.width - m, stage.y + 60], [stage.x + stage.width - m, stage.y + stage.height - m], [stage.x + m, stage.y + stage.height - m], [stage.x + m, stage.y + 60]], { shift: true });
  st = await state();
  check(st.marking.active && st.marking.totals?.nWells > 1, `a Shift-lasso in 3D marks the wells it touches (${st.marking.label})`);
  clean('3D view after a lasso');
  await act('invert');
  check(/^not:/.test((await state()).marking.label), 'Invert flips the marking');
  await act('clear');
  check(!(await state()).marking.active, 'Clear leaves nothing marked');

  // every linked view once more with nothing marked and the dock open
  for (const v of ['map', 'logs', 'spatial', 'view3d', 'statistics']) await app.view(v);
  clean('all linked views with the dock open');
} catch (e) {
  failures.push(`exception: ${e?.stack ?? e}`);
  console.log(`  FAIL exception: ${e?.stack ?? e}`);
  const p = app.problems().slice(reported);
  if (p.length) console.log('      ' + p.join('\n      '));
} finally {
  await app.close();
  if (tmp) rmSync(tmp, { recursive: true, force: true });
}

log(`\n${failures.length ? `FAILED (${failures.length})` : 'PASSED'} linked views in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
process.exit(failures.length ? 1 : 0);
