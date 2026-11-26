#!/usr/bin/env node
/**
 * The live model chain, end to end with real clicks on Drogon: build facies -> porosity ->
 * permeability -> N/G in the Modelling view, Sw and volumes in the Simulation model view; go back to
 * porosity, change the major range and the target mean, run - and check that the dependants are
 * re-run (permeability, Sw, volumes; not facies or N/G), that the STOIIP moved and the strip says so;
 * then reopen the project and "Rebuild model".
 *
 *   node tests/e2e/chain.mjs [--theme dark] [--size 1100x700] [--shots tests/e2e/out/chain] [--scale 2]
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
const app = await launch({ width, height, theme, scale: Number(args.scale ?? 1) });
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
/** the grid zones the Zone select offers (enabled options) */
const gridZones = () => page.getByLabel('Zone', { exact: true }).first().evaluate((s) => [...s.options].filter((o) => !o.disabled).map((o) => o.value));
/** run a step in every grid zone with "Run all zones" (UX-13): one stored run per zone */
async function runStepAllZones(step) {
  await page.locator(`[data-modeling-step="${step}"]`).click();
  await settle(400);
  await clickEnabled('[data-modeling-run-all]');
  await page.waitForFunction(() => !document.querySelector('[data-modeling-run-all]')?.textContent?.includes('of'), null, { timeout: 180_000 });
  await settle(300);
}
const selected = (label) => page.getByLabel(label, { exact: true }).first().inputValue();
async function fill(label, value) {
  const f = page.getByLabel(label, { exact: true }).first();
  await f.fill(String(value));
  await f.press('Enter');
}
/** UX-10: the declared grid loads by itself after opening; wait for it (no button to press) */
async function waitGrid() {
  await page.waitForFunction(() => {
    const g = window.__logatlas.state().grid;
    return g.name !== null || g.error !== null;
  }, null, { timeout: 120_000 });
  const g = (await app.state()).grid;
  if (!g.name) throw new Error(`the declared grid did not load: ${g.error}`);
  await settle(300);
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
  await waitGrid();
  check(true, 'the declared grid loaded by itself after opening');
  check((await chainState()).nodes.length === 0, 'a new project has an empty model chain');
  await shot('0-empty');

  // ---------------------------------------------------------------- 1-4: the Modelling view
  log('Modelling: facies -> porosity -> permeability in every zone -> N/G');
  for (const step of ['facies', 'porosity', 'permeability']) await runStepAllZones(step);
  await runStep('ntg');
  let cs = await chainState();
  check(cs.nodes.map((n) => n.stage).join(',') === 'facies,porosity,permeability,ntg', `four steps recorded in chain order (${cs.nodes.map((n) => n.id).join(', ')})`);
  check(cs.nodes.every((n) => n.state === 'current'), 'all current');
  const zonesRun = cs.nodes.find((n) => n.stage === 'porosity')?.headline?.zones?.length ?? 0;
  check(zonesRun === (await gridZones()).length, `"Run all zones" modelled porosity in every grid zone (${zonesRun})`);
  clean('Modelling chain built');
  await shot('1-modelled');

  // ---------------------------------------------------------------- 5-6: Sw and volumes
  // UX-01: the DEFAULT inputs are the model just built (nothing is chosen by hand here)
  log('Simulation model: grid Sw and volumes with the default inputs');
  await app.view('simready');
  await page.getByRole('button', { name: /Grid saturation/ }).click();
  await settle(800);
  const ids = Object.fromEntries(cs.nodes.map((n) => [n.stage, n.id]));
  const gridIn = { porosity: await selected('Porosity'), permeability: await selected('Permeability'),
    rock: (await page.getByLabel('Rock type', { exact: true }).count()) ? await selected('Rock type') : ids.facies };
  check(gridIn.porosity === ids.porosity && gridIn.permeability === ids.permeability && gridIn.rock === ids.facies,
    `Grid saturation defaults to the model: ${gridIn.porosity}, ${gridIn.permeability}, ${gridIn.rock}`);
  await page.getByRole('button', { name: /^Apply( again)?$/ }).click();
  await settle(800);
  await page.getByRole('button', { name: /Volumes/ }).first().click();
  await settle(500);
  const volIn = { porosity: await selected('Porosity'), ntg: await selected('N/G') };
  check(volIn.porosity === ids.porosity && volIn.ntg === ids.ntg, `Volumes default to the model: ${volIn.porosity}, N/G ${volIn.ntg}`);
  await settle(2500); // the view defines the model's volumes once its inputs settle
  cs = await chainState();
  const v0 = volumes(cs);
  check(!!v0 && v0.state === 'current' && v0.headline?.stoiip > 0, `the volumes are the chain's last step (STOIIP ${(v0?.headline?.stoiip / 1e6).toFixed(2)} MSm3)`);
  check(cs.nodes.length === 6 && cs.nodes.every((n) => n.state === 'current'), `six current steps: ${cs.nodes.map((n) => `${n.id}:${n.state}`).join(', ')}`);
  const reads = Object.fromEntries((volumes(cs).reads ?? []).map((r) => [r.role, r.producer]));
  check(reads.porosity === ids.porosity && reads.ntg === ids.ntg && !(await page.locator('[data-chain-offchain]').count()),
    `the strip: the volumes read ${(volumes(cs).reads ?? []).map((r) => r.property).join(', ')}, nothing off the chain`);
  const readLine = await page.locator(`[data-chain-reads="volumes"]`).textContent();
  check(readLine.includes(ids.porosity) && readLine.includes(ids.ntg), `the Volumes chip names what it reads: "${readLine.trim()}"`);
  clean('Sw and volumes');
  await shot('2-volumes');

  // ---------------------------------------------------------------- go back to porosity
  log('Back to porosity: major range and target mean changed, run');
  await app.view('modeling');
  await page.locator('[data-modeling-step="porosity"]').click();
  await settle(600);
  await page.getByLabel('Zone', { exact: true }).first().selectOption((await gridZones())[0]); // the top zone holds most of the oil
  await settle(600);
  const line = await page.locator('[data-recipe-line]').innerText();
  check(/as run/.test(line) && /current/.test(line), `the step opens with the parameters it was run with ("${line.replace(/\s+/g, ' ').slice(0, 90)}")`);
  await fill('Major range', 3000);
  await page.getByLabel('Target distribution', { exact: true }).selectOption('normal');
  await fill('Mean', 0.26);
  await fill('Std', 0.07);
  await settle(800);
  const diff = await page.locator('[data-recipe-line]').innerText();
  check(/Changed since the stored run/.test(diff) && /majorRange|Major range/.test(diff), `"what changed" compares with the stored recipe ("${diff.replace(/\s+/g, ' ').slice(0, 140)}")`);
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
  const pvChange = v1.headline.pv / v1.previous.pv - 1;
  const phiNode = cs.nodes.find((n) => n.id === ids.porosity);
  const phiChange = phiNode.headline.mean / phiNode.previous.mean - 1;
  check(Math.abs(v1.previous.stoiip - v0.headline.stoiip) < 1, 'the update started from the stored volumes');
  // UX-01 regression: a higher porosity target raises PV and STOIIP (with the imported PHIT they
  // moved -0.1 %). Not by the cell-mean change: the target pulls up mostly the non-net facies
  // (floodplain, coal: N/G 0), the channels already sit near 0.26, so a few per cent is right here.
  check(phiChange > 0.03 && pvChange > 0.01 && pvChange < phiChange && change > 0.01,
    `φ ${(phiChange * 100).toFixed(1)} % -> PV ${(pvChange * 100).toFixed(1)} %, STOIIP ${(v1.previous.stoiip / 1e6).toFixed(2)} -> ${(v1.headline.stoiip / 1e6).toFixed(2)} MSm3 (${(change * 100).toFixed(1)} %)`);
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
  await waitGrid();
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
