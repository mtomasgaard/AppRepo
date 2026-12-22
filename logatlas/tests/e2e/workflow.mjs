#!/usr/bin/env node
/**
 * Everyday work with real clicks and keys: what the UI/UX review fixed (docs/ui-ux-review.md at the
 * repository root) and must not come back.
 *
 *   node tests/e2e/workflow.mjs [--shots dir]
 */
import { mkdirSync } from 'node:fs';
import { launch } from './harness.mjs';

const i = process.argv.indexOf('--shots');
const dir = i > 0 ? process.argv[i + 1] : null;
if (dir) mkdirSync(dir, { recursive: true });
let failed = 0;
const ok = (name, cond, detail = '') => {
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${cond || detail === '' ? '' : `  ${detail}`}`);
  if (!cond) failed++;
};

const app = await launch({ width: 1560, height: 960, theme: 'light', scale: 1 });
const p = app.page;
p.setDefaultTimeout(8000);
const shot = async (name) => dir && (await p.waitForTimeout(250), await p.screenshot({ path: `${dir}/${name}.png` }));
const settle = async () => { await p.waitForTimeout(120); await app.idle(); };
const count = (sel) => p.locator(sel).count();
const active = () => p.evaluate(() => window.__logatlas.state().view ?? document.querySelector('nav button[aria-current=page]')?.getAttribute('aria-label'));

try {
  await app.openSample('drogon');

  // ---- the rail: the app's mark, and no label over the view that is open
  const brand = await p.locator('nav .brand').evaluate((el) => ({ t: el.textContent.trim(), bg: getComputedStyle(el).backgroundColor, a: getComputedStyle(el).getPropertyValue('--accent') }));
  ok('the rail shows the mark on the accent colour', brand.t === 'L' && brand.bg !== 'rgba(0, 0, 0, 0)', JSON.stringify(brand));
  const railBtn = (label) => p.locator(`nav button[aria-label="${label}"]`);
  const tipSeen = async (label) => { await railBtn(label).hover(); await p.waitForTimeout(450); return railBtn(label).locator('.tip').evaluate((el) => getComputedStyle(el).visibility === 'visible'); };
  await railBtn('Map').click();
  await settle();
  ok('no rail label over the open view', !(await tipSeen('Map')));
  ok('a label for the other views', await tipSeen('Log viewer'));
  await p.mouse.move(800, 500);

  // ---- the map: Esc closes one thing at a time
  if (!(await count('[aria-label="Map results"]'))) await p.getByRole('button', { name: 'Show results panel' }).click();
  await settle();
  const controls = () => count('.mapview.controls');
  if (!(await controls())) await p.locator('[aria-label*="settings" i]:visible').first().click();
  await settle();
  ok('both map panels are open', (await controls()) === 1 && (await count('[aria-label="Map results"]')) === 1);
  await shot('map-panels');
  await p.keyboard.press('Escape');
  await settle();
  ok('Esc closes the results first', (await controls()) === 1 && (await count('[aria-label="Map results"]')) === 0);
  await p.keyboard.press('Escape');
  await settle();
  ok('then the settings', (await controls()) === 0);
  ok('and stays on the map', (await active()) === 'map' || /map/i.test(String(await active())), String(await active()));

  // ---- the filter bar never draws the warning over the counts
  const overlap = () => p.evaluate(() => {
    const r = (s) => document.querySelector(s)?.getBoundingClientRect();
    const w = r('.bar .dominance'), c = r('.bar .summary');
    if (!w || !c) return { warning: !!w, counts: !!c };
    const inner = [...document.querySelectorAll('.bar .dominance > *')].filter((e) => e.getBoundingClientRect().width > 0).map((e) => e.getBoundingClientRect().right);
    return { warning: true, counts: true, overlap: Math.max(0, Math.max(w.right, ...inner) - c.left), cut: Math.max(0, c.right - innerWidth) };
  });
  await railBtn('Statistics').click().catch(() => app.view('statistics'));
  for (const w of [1560, 1280, 1100, 1000]) {
    await p.setViewportSize({ width: w, height: 800 });
    await settle();
    const o = await overlap();
    ok(`filter bar at ${w} px: warning and counts apart`, o.warning && o.counts && o.overlap === 0 && o.cut === 0, JSON.stringify(o));
    if (w === 1100) await shot('filter-1100');
  }
  await p.setViewportSize({ width: 1560, height: 960 });

  // ---- simulation model: the free-water-level scan can be read by itself
  await p.mouse.move(800, 500);
  await app.view('simready');
  await settle(); // opens on its first step, the contacts
  const scan = p.locator('svg[aria-label^="FWL scan"]');
  await scan.waitFor({ timeout: 20000 });
  const depths = await scan.locator('text').allTextContents();
  ok('the scan has depth numbers and an axis title', depths.filter((d) => /^\d[\d\s,.]{2,}$/.test(d.trim())).length >= 3 && depths.some((d) => /TVDSS/.test(d)), depths.join(' | '));
  await scan.scrollIntoViewIfNeeded();
  const tops = await p.evaluate(() => [document.querySelector('.depth canvas'), document.querySelector('.scan svg[aria-label^="FWL scan"] .frame')].map((e) => e?.getBoundingClientRect().top ?? NaN));
  ok('both depth plots start level', Math.abs(tops[0] - tops[1]) < 1.5, tops.join(' / '));
  await shot('fwl-scan');

  // ---- log viewer: one bar at every width, the Show menu, and what a drag does
  await app.view('logs');
  const barH = () => p.locator('.toolbar').evaluate((e) => Math.round(e.getBoundingClientRect().height));
  for (const [w, h] of [[1480, 940], [1280, 800], [1100, 700]]) {
    await p.setViewportSize({ width: w, height: h });
    await settle();
    const t = await barH();
    ok(`log viewer at ${w} px: one row of controls`, t > 20 && t <= 48, `${t} px`);
    if (w === 1280) await shot('logs-1280');
  }
  await p.setViewportSize({ width: 1560, height: 960 });
  await p.locator('[data-logs-show]').click();
  ok('Show lists what can be drawn', (await p.getByText('Geometry track').count()) === 1);
  await p.keyboard.press('Escape');
  ok('Esc closes it', (await p.getByText('Geometry track').count()) === 0);
  const tool = (n) => p.getByRole('radio', { name: n, exact: true });
  await tool('Mark').click();
  ok('Mark is picked', (await tool('Mark').getAttribute('aria-checked')) === 'true');
  await p.keyboard.press('Escape');
  ok('Esc goes back to Pan', (await tool('Pan').getAttribute('aria-checked')) === 'true');

  // ---- overview: the coverage card opens on what is missing
  await app.view('overview');
  await settle();
  const cov = p.getByRole('radiogroup', { name: 'Coverage shown' });
  ok('coverage opens on the gaps', (await cov.getByRole('radio', { name: 'Gaps' }).getAttribute('aria-checked')) === 'true');
  ok('a complete field says so', (await p.getByText('Every curve is logged in every well').count()) === 1);
  await cov.getByRole('radio', { name: 'All' }).click();
  ok('All shows the matrix', (await p.getByText('Every curve is logged in every well').count()) === 0);
  await shot('coverage-all');

  // ---- dark theme: the facies are told apart
  await app.theme('dark');
  await app.view('logs');
  await settle();
  await shot('logs-dark');
  const sw = await p.locator('.swatches i').evaluateAll((els) => [...new Set(els.map((e) => getComputedStyle(e).backgroundColor))]);
  ok('the facies colours are all different', sw.length >= 3, sw.join(' '));
  await app.view('map');
  await settle();
  await shot('map-dark');

  const problems = app.problems();
  ok('no console, page or API errors', problems.length === 0, problems.join('\n'));
} catch (e) {
  ok('the run finished', false, String(e).split('\n').slice(0, 3).join(' '));
  await shot('failed');
} finally {
  await app.close();
}
console.log(failed ? `${failed} failed` : 'all passed');
process.exit(failed ? 1 : 0);
