#!/usr/bin/env node
/**
 * The live model chain, end to end with real clicks on Drogon: build facies -> porosity ->
 * permeability -> N/G in the Modelling view, Sw and volumes in the Simulation model view; go back to
 * porosity, change the major range and the target mean, run - and check that the dependants are
 * re-run (permeability, Sw, volumes; not facies or N/G), that the STOIIP moved and the strip says so;
 * then reopen the project and "Rebuild model".
 *
 *   node tests/e2e/chain.mjs [--theme dark] [--size 1100x700] [--shots tests/e2e/out/chain]
 *
 * Works on a private copy of the sample (the recipes are saved in a sidecar beside the project).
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
const theme = args.theme === 'dark' ? 'dark' : 'light';
const [width, height] = String(args.size ?? '1480x940').split('x').map(Number);
const shots = args.shots ? resolve(String(args.shots)) : null;
if (shots) mkdirSync(shots, { recursive: true });

const failures = [];
const log = (...a) => console.log(...a);
const check = (ok, what) => {
  log(`  ${ok ? 'ok  ' : 'FAIL'} ${what}`);
  if (!ok) failures.push(what);
};

const t0 = Date.now();
const app = await launch({ width, height, theme });
const { page } = app;
let tmp = null;
let reported = 0;
const clean = (where) => {
  const p = app.problems().slice(reported);
  reported += p.length;
  check(p.length === 0, `${where}: no errors${p.length ? '\n      ' + p.join('\n      ') : ''}`);
};
const hook = (fn, arg) => page.evaluate(fn, arg);
const chainState = async () => (await app.state()).chain;
/** wait for the API and for the chain to finish any update round */
async function settle(extra = 0) {
  await app.idle(180_000);
  await page.waitForFunction(() => !window.__logatlas.state().chain.busy, null, { timeout: 180_000 });
  if (extra) await page.waitForTimeout(extra);
  await app.idle(180_000);
}
const shot = async (name) => {
  if (!shots) return;
  await page.mouse.move(2, 2);
  await settle(300);
  await app.shot(join(shots, `drogon-${theme}-${width}x${height}-${name}.png`));
};
async function clickEnabled(selector) {
  const el = page.locator(selector).first();
  await el.waitFor({ state: 'visible', timeout: 60_000 });
  await page.waitForFunction((s) => {
    const b = document.querySelector(s);
    return b && !b.disabled;
  }, selector, { timeout: 60_000 });
  await el.click();
}
async function runStep(step) {
  await page.locator(`[data-modeling-step="${step}"]`).click();
  await settle(400);
  await clickEnabled('[data-modeling-run]');
  await settle(300);
}
async function fill(label, value) {
  const f = page.getByLabel(label, { exact: true }).first();
  await f.fill(String(value));
  await f.press('Enter');
}
const stateOf = (cs, id) => cs.nodes.find((n) => n.id === id)?.state;
const volumes = (cs) => cs.nodes.find((n) => n.stage === 'volumes');

try {
  // ---------------------------------------------------------------- a private copy of Drogon
  await app.openSample('drogon');
  const source = (await hook(() => window.pywebview.api.call('project_summary', '{}').then((t) => JSON.parse(t).result))).path;
  tmp = mkdtempSync(join(tmpdir(), 'logatlas-chain-'));
  const dir = join(tmp, 'drogon'); // the folder name keeps the sample's suggested contacts
  mkdirSync(dir);
  for (const name of readdirSync(source)) {
    if (name.startsWith('logatlas.')) continue;
    if (name === 'grid') symlinkSync(join(source, name), join(dir, name));
    else cpSync(join(source, name), join(dir, name), { recursive: true });
  }
  if (!(await hook((p) => window.__logatlas.openProject(p), dir))) throw new Error('could not open the copy of drogon');
  await app.view('modeling');
  await clickEnabled('[data-modeling-load]');
  await settle(500);
  check((await chainState()).nodes.length === 0, 'a new project has an empty model chain');
  await shot('0-empty');

  // ---------------------------------------------------------------- 1-4: the Modelling view
  log('Modelling: facies -> porosity -> permeability -> N/G');
  for (const step of ['facies', 'porosity', 'permeability', 'ntg']) await runStep(step);
  let cs = await chainState();
  check(cs.nodes.map((n) => n.stage).join(',') === 'facies,porosity,permeability,ntg', `four steps recorded in chain order (${cs.nodes.map((n) => n.id).join(', ')})`);
  check(cs.nodes.every((n) => n.state === 'current'), 'all current');
  clean('Modelling chain built');
  await shot('1-modelled');

  // ---------------------------------------------------------------- 5-6: Sw and volumes
  log('Simulation model: grid Sw from the modelled properties, volumes');
  await app.view('simready');
  await page.getByRole('button', { name: /Grid saturation/ }).click();
  await settle(800);
  const ids = Object.fromEntries(cs.nodes.map((n) => [n.stage, n.id]));
  await page.getByLabel('Porosity', { exact: true }).selectOption(ids.porosity);
  await page.getByLabel('Permeability', { exact: true }).selectOption(ids.permeability);
  if (await page.getByLabel('Rock type', { exact: true }).count()) await page.getByLabel('Rock type', { exact: true }).selectOption(ids.facies);
  await settle(500);
  await page.getByRole('button', { name: /^Apply( again)?$/ }).click();
  await settle(800);
  await page.getByRole('button', { name: /Volumes/ }).first().click();
  await settle(500);
  await page.getByLabel('Porosity', { exact: true }).selectOption(ids.porosity);
  await page.getByLabel('N/G', { exact: true }).selectOption(ids.ntg);
  await settle(2500); // the view defines the model's volumes once its inputs settle
  cs = await chainState();
  const v0 = volumes(cs);
  check(!!v0 && v0.state === 'current' && v0.headline?.stoiip > 0, `the volumes are the chain's last step (STOIIP ${(v0?.headline?.stoiip / 1e6).toFixed(2)} MSm3)`);
  check(cs.nodes.length === 6 && cs.nodes.every((n) => n.state === 'current'), `six current steps: ${cs.nodes.map((n) => `${n.id}:${n.state}`).join(', ')}`);
  clean('Sw and volumes');
  await shot('2-volumes');

  // ---------------------------------------------------------------- go back to porosity
  log('Back to porosity: major range and target mean changed, run');
  await app.view('modeling');
  await page.locator('[data-modeling-step="porosity"]').click();
  await settle(600);
  const line = await page.locator('[data-recipe-line]').innerText();
  check(/run with/.test(line), `the step opens with the parameters it was run with ("${line.replace(/\s+/g, ' ').slice(0, 90)}")`);
  await fill('Major range', 3000);
  await page.getByLabel('Target distribution', { exact: true }).selectOption('normal');
  await fill('Mean', 0.26);
  await fill('Std', 0.07);
  await settle(800);
  const diff = await page.locator('[data-recipe-line]').innerText();
  check(/Changed since the stored run/.test(diff) && /majorRange/.test(diff), `"what changed" compares with the stored recipe ("${diff.replace(/\s+/g, ' ').slice(0, 140)}")`);
  await shot('3-edited');
  await clickEnabled('[data-whatif]');
  await settle(300);
  const wi = (await page.locator('[data-whatif-line]').innerText()).replace(/\s+/g, ' ');
  const wiStoiip = /STOIIP [\d.,]+ → ([\d.,]+) MSm³/.exec(wi)?.[1];
  check(/not stored/.test(wi) && !!wiStoiip, `what-if before storing: "${wi.slice(0, 150)}"`);
  cs = await chainState();
  check(cs.nodes.every((n) => n.state === 'current') && Math.abs(volumes(cs).headline.stoiip - v0.headline.stoiip) < 1, 'the what-if changed nothing stored');
  await shot('3b-whatif');
  await clickEnabled('[data-modeling-run]');
  // the strip shows the dependants updating, step by step
  await page.waitForFunction(() => window.__logatlas.state().chain.busy, null, { timeout: 30_000 }).catch(() => {});
  if (shots) {
    await page.mouse.move(2, 2);
    await page.waitForTimeout(150);
    await page.screenshot({ path: join(shots, `drogon-${theme}-${width}x${height}-4-updating.png`) });
  }
  await settle(500);
  cs = await chainState();
  const ran = cs.round?.ran.map((r) => r.id) ?? [];
  check(ran.join(',') === [ids.permeability, 'SW_SHF', 'volumes'].join(','), `the update re-ran ${ran.join(', ')} (not facies, not N/G)`);
  check(cs.nodes.every((n) => n.state === 'current'), 'everything current again');
  const v1 = volumes(cs);
  const change = v1.headline.stoiip / v1.previous.stoiip - 1;
  check(Math.abs(change) > 0.005 && Math.abs(v1.previous.stoiip - v0.headline.stoiip) < 1, `STOIIP ${(v1.previous.stoiip / 1e6).toFixed(2)} -> ${(v1.headline.stoiip / 1e6).toFixed(2)} MSm3 (${(change * 100).toFixed(1)} %)`);
  check(wiStoiip === (v1.headline.stoiip / 1e6).toFixed(2), `the stored run gives the STOIIP the what-if showed (${wiStoiip})`);
  const stoiipText = await page.locator('[data-chain-number="stoiip"]').innerText();
  check(/from/.test(stoiipText) && /%/.test(stoiipText), `the strip shows the change: "${stoiipText.replace(/\s+/g, ' ')}"`);
  const roundText = await page.locator('[data-chain-round]').innerText();
  check(/re-ran/.test(roundText) && /not affected/.test(roundText), `and what was re-run: "${roundText.replace(/\s+/g, ' ').slice(0, 160)}"`);
  clean('porosity edited and the chain updated');
  await shot('5-updated');
  await app.view('simready');
  await settle(800);
  await shot('6-updated-simready');

  // ---------------------------------------------------------------- Update downstream off: marked, one click
  log('Update downstream off: a run marks the dependants out of date; one click updates them');
  await app.view('modeling');
  await page.locator('[data-model-strip] label', { hasText: 'Update downstream' }).click();
  await settle(300);
  await page.locator('[data-modeling-step="porosity"]').click();
  await settle(400);
  await fill('Mean', 0.25);
  await settle(600);
  await clickEnabled('[data-modeling-run]');
  await settle(800);
  cs = await chainState();
  check(!cs.autoUpdate && [ids.permeability, 'SW_SHF', 'volumes'].every((id) => stateOf(cs, id) === 'stale') && stateOf(cs, ids.porosity) === 'current',
    `with the switch off the dependants are only marked (${cs.nodes.map((n) => `${n.id}:${n.state}`).join(', ')})`);
  const stoiipStale = await page.locator('[data-chain-number="stoiip"]').innerText();
  check(/out of date/.test(stoiipStale), `the stale STOIIP is not shown as current: "${stoiipStale.replace(/\s+/g, ' ')}"`);
  await shot('5b-manual-stale');
  await clickEnabled('[data-chain-update]');
  await settle(800);
  cs = await chainState();
  check(cs.nodes.every((n) => n.state === 'current') && cs.round?.ran.length === 3, `"Update 3 steps" re-ran ${cs.round?.ran.map((r) => r.id).join(', ')}`);
  await page.locator('[data-model-strip] label', { hasText: 'Update downstream' }).click();
  await settle(300);
  clean('manual update');

  // ---------------------------------------------------------------- the data filter is an input
  log('Data filter: an inclination limit makes the scale-up, and everything after it, out of date');
  await hook(() => window.__logatlas.setFilter({ maxInclination: 60 }));
  await settle(1200);
  cs = await chainState();
  check(cs.nodes.every((n) => n.state === 'stale'), `all six out of date (${cs.nodes.find((n) => n.stage === 'facies')?.reasons[0]})`);
  await shot('7-filter-stale');
  await hook(() => window.__logatlas.setFilter({ maxInclination: null }));
  await settle(1200);
  cs = await chainState();
  check(cs.nodes.every((n) => n.state === 'current'), 'removing the limit again: current');

  // ---------------------------------------------------------------- reopen and rebuild
  log('Reopen the project, Rebuild model');
  const vBefore = volumes(await chainState());
  if (!(await hook((p) => window.__logatlas.openProject(p), dir))) throw new Error('could not reopen');
  await app.view('modeling');
  await clickEnabled('[data-modeling-load]');
  await settle(800);
  cs = await chainState();
  check(cs.nodes.length === 6 && cs.nodes.filter((n) => n.missing.length).length === 5, `the recipes are back, the properties are not (${cs.nodes.map((n) => `${n.id}:${n.state}`).join(', ')})`);
  await shot('8-reopened');
  await clickEnabled('[data-chain-rebuild]');
  await settle(800);
  cs = await chainState();
  check(cs.nodes.every((n) => n.state === 'current' && !n.missing.length), `rebuilt: ${cs.round?.ran.map((r) => `${r.id} ${Math.round(r.ms)} ms`).join(', ')}`);
  const v2 = volumes(cs);
  check(Math.abs(v2.headline.stoiip - vBefore.headline.stoiip) / vBefore.headline.stoiip < 1e-6, 'the rebuilt model has the same STOIIP (same seeds, same recipes)');
  clean('rebuild');
  await shot('9-rebuilt');
} catch (e) {
  failures.push(`exception: ${e?.stack ?? e}`);
  console.log(`  FAIL exception: ${e?.stack ?? e}`);
  const p = app.problems().slice(reported);
  if (p.length) console.log('      ' + p.join('\n      '));
} finally {
  await app.close();
  if (tmp) rmSync(tmp, { recursive: true, force: true });
}
log(`chain e2e: ${failures.length ? `${failures.length} FAILED` : 'all passed'} in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
process.exit(failures.length ? 1 : 0);
