#!/usr/bin/env node
/**
 * Everyday work with real clicks and keys (../docs/ui-ux-review.md, ids S-1 to S-7): who is who on
 * the overview and in Compare, Esc closing what is open, well names on a small map, one-line time
 * bar, wells tiles without empty ones.
 *
 *   node tests/e2e/workflow.mjs [--shots dir]
 */
import { mkdirSync } from 'node:fs';
import { launch } from './harness.mjs';

const at = process.argv.indexOf('--shots');
const shots = at > 0 ? process.argv[at + 1] : null;
if (shots) mkdirSync(shots, { recursive: true });
const app = await launch({ width: 1560, height: 960, theme: 'light' });
const p = app.page;
p.setDefaultTimeout(4000);
const results = [];
const ok = (name, cond, info = '') => {
  results.push([cond ? 'PASS' : 'FAIL', name, info]);
  if (!cond) process.exitCode = 1;
};
const shot = async (n) => shots && (await p.waitForTimeout(250), await p.screenshot({ path: `${shots}/${n}.png` }));
const nav = (name) => p.getByRole('navigation', { name: 'Views' }).getByRole('button', { name, exact: true });
const picks = () => p.evaluate(() => { const s = window.__simatlas.state(); return { a: s.runA, b: s.runB }; });

try {
  await shot('welcome');
  ok('views wait for a project', await nav('Map').isDisabled());
  await app.openSample('synthetic');
  const runs = await p.evaluate(() => window.__simatlas.state().summary.runs.map((r) => ({ id: r.id, name: r.name })));

  // ---- overview
  await nav('Overview').click();
  await app.idle();
  const key = await p.locator('.key').innerText();
  const names = await p.evaluate(() => window.__simatlas.state().summary.runs.map((r) => r.name));
  ok('the overview names every run', names.length > 1 && names.every((n) => key.includes(n)), `${key.replace(/\n/g, ' | ')} <- ${names.join(' | ')}`);
  const fits = await p.evaluate(() => { const e = document.querySelector('.ov'); return e.scrollHeight - e.clientHeight; });
  ok('the overview fits the window', fits <= 1, `${fits} px over`);
  await shot('overview');

  // ---- compare
  await nav('Compare runs').click();
  await app.idle();
  const ab = (row, w) => p.locator('.kpi tbody tr').nth(row).getByRole('button', { name: w, exact: true });
  const first = await picks();
  ok('A and B are both marked at once', (await p.locator('.ab button.on').count()) === 2, JSON.stringify(first));
  await ab(2, 'B').click();
  await app.idle();
  ok('the B button picks B and leaves A', (await picks()).b === runs[2].id && (await picks()).a === first.a);
  await ab(2, 'A').click();
  await app.idle();
  const sw = await picks();
  ok('A on the run that is B swaps them', sw.a === runs[2].id && sw.b === first.a, JSON.stringify(sw));
  const cols = await p.evaluate(() => ({
    runs: [...document.querySelectorAll('.kpi .sw')].map((e) => getComputedStyle(e).backgroundColor),
    regions: [...document.querySelectorAll('.bars .now')].map((e) => getComputedStyle(e).backgroundColor),
  }));
  ok('no region wears a run colour', cols.regions.length > 0 && !cols.regions.some((c) => cols.runs.includes(c)), JSON.stringify(cols.regions.slice(0, 4)));
  await shot('compare');

  // ---- map: Esc, names
  await nav('Map').click();
  await app.idle();
  await p.getByRole('button', { name: 'Map options' }).click();
  await shot('map-options');
  await p.mouse.click(790, 540);
  await app.idle();
  ok('a click outside closes the map options', (await p.locator('.opts').count()) === 0);
  await app.set({ cell: { i: 10, j: 10, k: null } });
  await p.getByRole('button', { name: 'Map options' }).click();
  await p.keyboard.press('Escape');
  ok('Esc closes the menu first', (await p.locator('.opts').count()) === 0 && (await p.locator('.insp').count()) === 1);
  await p.keyboard.press('Escape');
  ok('then the inspector', (await p.locator('.insp').count()) === 0);
  await p.getByRole('button', { name: 'Colour map' }).click();
  await p.keyboard.press('Escape');
  ok('Esc closes the colour maps', (await p.locator('.cbar .pop').count()) === 0);
  await shot('map');

  // ---- time bar
  await p.locator('button', { hasText: 'Δt' }).first().click();
  await app.idle();
  const line = await p.locator('.tb .date span').evaluate((e) => e.getClientRects().length);
  ok('the reference date stays on one line', line === 1, `${line} lines`);
  const strip = await p.locator('.tb .strip').boundingBox();
  await p.mouse.move(strip.x + strip.width * 0.6, strip.y + 15);
  ok('the time bar says what its shapes are', /oil rate .*pressure/.test(await p.locator('.tb .hov').innerText()), await p.locator('.tb .hov').innerText());
  await shot('timebar');
  await app.set({ compare: 'none' });

  // ---- wells
  await nav('Wells').click();
  await app.idle();
  ok('wells without the vector are left out', /^\d+ wells? of \d+$/.test(await p.locator('.sm .left').innerText()), await p.locator('.sm .left').innerText());
  await shot('wells');
  await nav('Scenarios').click();
  await app.idle();
  const spill = await p.locator('.side').last().evaluate((e) => e.scrollWidth - e.clientWidth);
  ok('the scenario panel does not spill', spill <= 0, `${spill} px`);
  await shot('scenarios');

  // ---- small window
  await p.setViewportSize({ width: 1100, height: 700 });
  for (const v of ['Map', 'Compare runs', 'Overview']) {
    await nav(v).click();
    await app.idle();
    await shot(`small-${v.split(' ')[0].toLowerCase()}`);
  }
  ok('the page does not scroll sideways', (await p.evaluate(() => document.documentElement.scrollWidth - innerWidth)) <= 0);
  const probs = app.problems();
  ok('no console or API errors', !probs.length, JSON.stringify(probs).slice(0, 300));
} catch (e) {
  ok('ran to the end', false, String(e).split('\n').slice(0, 3).join(' '));
  if (shots) await p.screenshot({ path: `${shots}/failed.png` });
} finally {
  await app.close();
}
for (const r of results) console.log(r.join('  '));
process.exit();
