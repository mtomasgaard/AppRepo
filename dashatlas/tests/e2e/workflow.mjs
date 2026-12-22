#!/usr/bin/env node
/**
 * Everyday work with real clicks, drags and keys (docs/ui-ux-review.md): import a file and
 * remove it, preview data, undo / redo buttons, a dropped plot as one undo step, the question
 * before unsaved work is replaced, marking on a map, editing in a narrow window.
 *
 *   node tests/e2e/workflow.mjs [--shots dir]
 */
import { mkdirSync, mkdtempSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { launch } from './harness.mjs';

const at = process.argv.indexOf('--shots');
const shots = at > 0 ? process.argv[at + 1] : null;
if (shots) mkdirSync(shots, { recursive: true });
const tmp = mkdtempSync(join(tmpdir(), 'dash-wf-'));
const csv = join(tmp, 'my wells.csv');
writeFileSync(csv, 'well,oil,date\n' + Array.from({ length: 40 }, (_, i) => `W${i % 5},${(i * 7) % 31},2024-01-${String((i % 28) + 1).padStart(2, '0')}`).join('\n') + '\n');

const app = await launch({ width: 1560, height: 960, env: { DASHATLAS_HOME: join(tmp, 'home') } });
const p = app.page;
p.setDefaultTimeout(4000);
const results = [];
const ok = (name, cond, info = '') => {
  results.push([cond ? 'PASS' : 'FAIL', name, info]);
  if (!cond) process.exitCode = 1;
};
const shot = async (n) => shots && (await p.waitForTimeout(250), await p.screenshot({ path: join(shots, `${n}.png`) }));
const btn = (name) => p.getByRole('button', { name, exact: true });
const leaving = () => p.locator('[data-leaving]');
const widgets = async () => (await app.state()).widgets.length;

try {
  // ---- data page
  await p.locator('[data-view="data"]').click();
  await app.idle();
  ok('the data page lists the datasets', (await p.locator('[data-dataset]').count()) === (await app.state()).datasets);
  ok('columns and rows are shown', (await p.locator('.columns tbody tr').count()) > 2 && (await p.locator('.rows [data-table] tbody tr').count()) > 3);
  await p.locator('[data-dataset="production"]').click();
  await app.idle();
  const colText = async (n) => (await p.locator('.columns tbody tr', { has: p.locator(`code:text-is("${n}")`) }).locator('td').first().innerText()).replace(/\s+/g, ' ');
  ok('columns show a readable name and their own', /^Oil rate oil_rate$/.test(await colText('oil_rate')) && /^Water cut wct$/.test(await colText('wct')), await colText('oil_rate'));
  await shot('data');
  const before = (await app.state()).datasets;
  await p.locator('[data-import]').click();
  await p.locator('[data-import-path]').fill(join(tmp, 'nope.csv'));
  await p.keyboard.press('Enter');
  await p.locator('[role="alert"]').waitFor();
  ok('a missing file says so', /nope\.csv/.test(await p.locator('[role="alert"]').innerText()));
  await p.locator('[data-import-path]').fill(csv);
  await p.keyboard.press('Enter');
  await p.locator('[data-dataset="my_wells"], [data-dataset="my-wells"]').waitFor();
  await app.idle();
  ok('a CSV is imported and selected', (await app.state()).datasets === before + 1 && /my wells/.test(await p.locator('.data .title h2').innerText()));
  ok('the error is gone after a good import', (await p.locator('[role="alert"]').count()) === 0);
  await shot('data-imported');
  await p.locator('[data-remove]').click();
  await app.idle();
  ok('an unused dataset is removed', (await app.state()).datasets === before);

  // ---- a dashboard on an imported file, saved, opened after the data is gone, then without the file
  const importCsv = async () => {
    await p.locator('[data-view="data"]').click();
    await p.locator('[data-import]').click();
    await p.locator('[data-import-path]').fill(csv);
    await p.keyboard.press('Enter');
    await p.locator('[data-dataset="my_wells"]').waitFor();
    await app.idle();
  };
  await importCsv();
  await p.locator('[data-view="dashboard"]').click();
  await app.run(() => window.__dashatlas.newBlank());
  await app.run(() => { const d = window.__dashatlas; d.update(d.addPlot('bar'), { dataset: 'my_wells', bind: { x: 'well', y: 'oil' } }); });
  await btn('Save (Ctrl+S)').click();
  await app.idle();
  const saved = await app.run(() => window.__dashatlas.doc());
  ok('the file is recorded with the dashboard', saved.id && saved.sources?.[0]?.app === 'file' && saved.sources[0].id === 'my_wells', JSON.stringify(saved.sources));
  const drop = async () => {
    await p.locator('[data-view="data"]').click();
    await p.locator('[data-dataset="my_wells"]').click();
    await p.locator('[data-remove]').click();
    if (await btn('Remove anyway').count()) await btn('Remove anyway').click();
    await app.idle();
    await p.locator('[data-view="dashboard"]').click();
  };
  await drop();
  await app.load(saved.id);
  await app.idle();
  ok('opening it reads the file again', (await app.state()).datasets === before + 1 && (await p.locator('[data-missing]').count()) === 0);
  await drop();
  renameSync(csv, csv + '.moved');
  await app.load(saved.id);
  await app.idle();
  ok('a moved file is named', /my wells\.csv/.test(await p.locator('[data-missing]').innerText()));
  await shot('missing-file');
  renameSync(csv + '.moved', csv);

  // ---- undo / redo
  await p.locator('[data-view="dashboard"]').click();
  await app.run(() => window.__dashatlas.newBlank());
  await app.idle();
  const undo = btn('Undo (Ctrl+Z)'), redo = btn('Redo (Ctrl+Y)');
  ok('nothing to undo or redo at first', (await undo.isDisabled()) && (await redo.isDisabled()));
  const src = await p.locator('[data-add-plot="hist"], [data-add-plot="histogram"]').first();
  await src.scrollIntoViewIfNeeded();
  const s = await src.boundingBox();
  await p.mouse.move(s.x + 20, s.y + 8);
  await p.mouse.down();
  await p.mouse.move(700, 500, { steps: 8 });
  await p.mouse.move(760, 520, { steps: 4 });
  await p.mouse.up();
  await app.idle();
  ok('a dragged plot lands on the page', (await widgets()) === 1);
  ok('the undo button wakes up', await undo.isEnabled());
  await undo.click();
  ok('one undo removes the dropped plot', (await widgets()) === 0 && (await undo.isDisabled()));
  await redo.click();
  ok('redo brings it back', (await widgets()) === 1 && (await redo.isDisabled()));

  // ---- reference lines
  await p.locator('[data-widget]').first().locator('.bar').click();
  await p.locator('[data-ref-add]').click();
  await p.locator('[data-ref-new]').fill('nonsense');
  await p.keyboard.press('Tab');
  ok('a value that means nothing is refused', (await p.locator('.refs [aria-invalid="true"]').count()) === 1 && (await p.locator('.refs p').count()) === 1);
  await p.locator('.refs .row select').selectOption('x');
  await p.locator('[data-ref-new]').fill('0.1 to 0.2');
  await p.keyboard.press('Tab');
  await p.getByLabel('Label of line 1').fill('Cut-off');
  await p.keyboard.press('Tab');
  await p.locator('[data-ref-add]').click();
  await p.locator('.refs .row').nth(1).locator('select').selectOption('x');
  await p.locator('[data-ref-new]').fill('mean');
  await p.keyboard.press('Tab');
  const refs = await app.run(() => window.__dashatlas.doc().pages[0].widgets[0].opts.refs);
  ok('reference lines are written as the agent writes them', JSON.stringify(refs) === '[{"x":[0.1,0.2],"label":"Cut-off"},{"x":"mean"}]', JSON.stringify(refs));
  await p.locator('.refs').scrollIntoViewIfNeeded();
  await shot('refs');

  // ---- unsaved work
  await btn('Open a dashboard').click();
  await p.keyboard.press('Escape');
  ok('Esc closes the open menu', (await p.locator('.menu .pop').count()) === 0);
  await btn('Open a dashboard').click();
  await p.locator('.menu .pop button').filter({ hasText: 'Field overview' }).first().click();
  ok('unsaved work asks first', (await leaving().count()) === 1 && (await widgets()) === 1);
  await shot('unsaved');
  await p.keyboard.press('Escape');
  ok('Esc keeps the work', (await leaving().count()) === 0 && (await widgets()) === 1);
  await btn('Open a dashboard').click();
  await p.locator('.menu .pop button').filter({ hasText: 'Field overview' }).first().click();
  await leaving().getByRole('button', { name: 'Discard' }).click();
  await app.idle();
  ok('discard opens the other dashboard', /Field overview/.test((await app.state()).dashboard));
  await btn('Open a dashboard').click();
  await p.locator('.menu .pop button').filter({ hasText: /./ }).nth(1).click();
  await app.idle();
  ok('without changes it opens at once', (await leaving().count()) === 0);

  // ---- marking
  await app.load('field-overview');
  await app.idle();
  const map = await app.run(() => window.__dashatlas.state().widgets.find((w) => ['bubblemap', 'map', 'wellmap'].includes(w.plot) || /map/.test(w.plot ?? ''))?.id);
  const tile = p.locator(`[data-widget="${map}"]`);
  await tile.hover();
  await tile.getByRole('button', { name: /Mark by dragging/ }).click();
  const b = await tile.boundingBox();
  await p.mouse.move(b.x + b.width * 0.12, b.y + b.height * 0.2);
  await p.mouse.down();
  for (const [fx, fy] of [[0.9, 0.2], [0.9, 0.9], [0.12, 0.9]]) await p.mouse.move(b.x + b.width * fx, b.y + b.height * fy, { steps: 6 });
  await p.mouse.up();
  await app.idle();
  ok('a drag on a map marks in marking mode', ((await app.state()).marking?.count ?? 0) > 0, JSON.stringify((await app.state()).marking));
  await app.run(() => window.__dashatlas.clearMarking());

  // ---- a visual of an app, from the palette
  await btn('Edit').click();
  await app.idle();
  const n0 = (await app.state()).widgets.length;
  await p.locator('.pal .apps select').first().selectOption('simatlas');
  await app.idle();
  await p.locator('[data-connect]').click();
  await app.idle();
  await p.locator('[data-add-visual=field_fopr]').click();
  await app.idle();
  ok("an app's visual becomes a tile", (await app.state()).widgets.length === n0 + 1);
  await app.run(() => window.__dashatlas.undo());
  // ---- several simulation runs in one dataset: a tile that does not tell them apart shows one, and says which
  const kpi = await app.run(() => window.__dashatlas.addKind('kpi'));
  const set = async (patch) => (await app.run(([id, pt]) => window.__dashatlas.update(id, pt), [kpi, patch]), await app.idle());
  const said = async () => (await p.locator(`[data-widget="${kpi}"]`).innerText()).replace(/\s+/g, ' ');
  const run = p.locator(`[data-widget="${kpi}"] [data-case]`);
  await set({ dataset: 'sim_synthetic_field', bind: { value: 'FOPR' }, opts: { agg: 'count', at: 'all' } });
  ok('a tile that does not tell runs apart shows one run', (await run.count()) === 1 && (await run.innerText()) === 'base' && /\b121\b/.test(await said()), await said());
  await set({ where: [{ col: 'run', kind: 'set', values: ['base', 'lowaq'] }] });
  ok('a filter of its own on the run takes over', (await run.count()) === 0 && /\b242\b/.test(await said()), await said());
  for (let i = 0; i < 6 && (await app.state()).widgets.length > n0; i++) await app.run(() => window.__dashatlas.undo());
  await btn('View').click();
  await app.idle();

  // ---- narrow window
  await p.setViewportSize({ width: 1100, height: 700 });
  await btn('Edit').click();
  await app.idle();
  const cw = () => p.evaluate(() => document.querySelector('[data-canvas]').clientWidth);
  ok('the canvas keeps a usable width at 1100 px', (await cw()) >= 780, `${await cw()} px`);
  await shot('edit-1100');
  await app.run((id) => window.__dashatlas.select(id), map);
  await app.idle();
  ok('selecting a tile opens its properties, same tile width', (await p.locator('.props').count()) === 1 && (await cw()) >= 780, `${await cw()} px`);
  await shot('edit-1100-props');
  const over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  ok('the page itself does not scroll sideways', over <= 0, String(over));
  const probs = app.problems();
  ok('no console or API errors', JSON.stringify(probs).replace(/nope\.csv/g, '').length === JSON.stringify(probs).length ? !probs.length : probs.every((q) => /nope\.csv/.test(JSON.stringify(q))), JSON.stringify(probs).slice(0, 300));
} catch (e) {
  ok('ran to the end', false, String(e).split('\n').slice(0, 3).join(' '));
  if (shots) await p.screenshot({ path: join(shots, 'failed.png') });
} finally {
  await app.close();
  rmSync(tmp, { recursive: true, force: true });
}
for (const r of results) console.log(r.join('  '));
process.exit();
