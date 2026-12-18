/**
 * End-to-end smoke test: the real UI bundle (file://) driven through the stdio bridge.
 *
 *   node tests/e2e/smoke.mjs [--sample synthetic] [--shots dir] [--theme dark|light]
 *   (a sample with an ensemble, e.g. synthetic-ens, also checks the ensemble map, fans and table)
 *
 * Visits every view, plays a few time steps, switches compare modes and properties; fails on any
 * console error, page error or failed API call, and if the Python backend listens on a TCP port
 * (the app is "no-port": pywebview's JS bridge, never a local server).
 */
import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { launch, listeningTcpSockets } from './harness.mjs';

const args = Object.fromEntries(
  process.argv.slice(2).reduce((acc, a, i, all) => (a.startsWith('--') ? [...acc, [a.slice(2), all[i + 1]?.startsWith('--') ? true : all[i + 1] ?? true]] : acc), []),
);
const sample = args.sample ?? 'synthetic';
const shots = args.shots ? resolve(args.shots) : null;
if (shots) mkdirSync(shots, { recursive: true });

const app = await launch({ theme: args.theme ?? 'dark' });
const failures = [];
const timings = [];
async function step(name, fn) {
  const before = app.calls.length;
  const t0 = Date.now();
  try {
    await fn();
  } catch (e) {
    failures.push(`${name}: ${e?.message ?? e}`);
  }
  const calls = app.calls.slice(before);
  timings.push({ name, ms: Date.now() - t0, calls: calls.length, slowest: calls.reduce((m, c) => (c.ms > m.ms ? c : m), { ms: 0, method: '' }) });
  if (shots) await app.page.screenshot({ path: `${shots}/${name.replace(/[^a-z0-9]+/gi, '-')}.png` });
}

try {
  await step('open sample', () => app.openSample(sample));
  const summary = await app.page.evaluate(() => window.__simatlas.state().summary);
  if (!summary) throw new Error('no project after opening the sample');
  const runs = summary.runs.map((r) => r.id);

  for (const v of ['overview', 'map', 'view3d', 'section', 'series', 'wells', 'compare', 'scenarios']) await step(`view ${v}`, () => app.view(v));

  await step('map PRESSURE', async () => {
    await app.view('map');
    await app.set({ prop: 'PRESSURE', step: 0 });
  });
  await step('map play 5 steps', async () => {
    for (let i = 1; i <= 5; i++) await app.set({ step: i });
  });
  if (runs.length > 1) await step('map A - B', () => app.set({ compare: 'run', runB: runs[1] }));
  await step('map Δt', () => app.set({ compare: 'step', refStep: 0 }));
  await step('map region property', () => app.set({ compare: 'none', prop: 'FIPNUM' }));
  await step('map cell inspector', () => app.set({ prop: 'SWAT', cell: { i: 10, j: 10, k: null } }));
  await step('section through wells', async () => {
    await app.view('section');
    await app.page.evaluate(() => Object.assign(window.__simatlasSection, { mode: 'wells', wells: ['P001', 'P002', 'P003'] }));
    await app.idle();
  });
  await step('section line', async () => {
    await app.page.evaluate(() => Object.assign(window.__simatlasSection, { mode: 'line', points: [[500, 500], [3000, 3000]] }));
    await app.idle();
  });
  await step('3D filter', async () => {
    await app.view('view3d');
    await app.set({ prop: 'SOIL', cell: null });
    await app.page.evaluate(() => Object.assign(window.__simatlas3d, { filter: true, range: [0.5, 1], rangeFor: 'SOIL|false' }));
    await app.idle();
  });
  await step('3D play 3 steps', async () => {
    for (let i = 6; i <= 8; i++) await app.set({ step: i });
  });
  await step('wells view P001', async () => {
    await app.view('wells');
    await app.set({ well: 'P001' });
  });
  for (const tab of ['RFT', 'PLT']) {
    await step(`wells ${tab} tab`, async () => {
      await app.page.getByRole('radio', { name: tab, exact: true }).click();
      await app.idle();
      await app.page.waitForSelector('aside.detail canvas', { timeout: 5000 });
    });
  }
  const ens = summary.ensembles?.[0]?.name;
  if (ens) {
    await step('ensemble map P50', async () => {
      await app.view('map');
      await app.set({ ens, ensStat: 'p50', prop: 'PRESSURE', step: 3, compare: 'none' });
    });
    await step('ensemble map spread', () => app.set({ ensStat: 'spread', step: 4 }));
    await step('ensemble series fan', () => app.view('series'));
    await step('ensemble compare', async () => {
      await app.view('compare');
      await app.page.waitForSelector('tr.ens .dist .dot', { timeout: 5000 });
    });
  }
  await step('light theme', async () => {
    await app.page.evaluate(() => window.__simatlas.setTheme('light'));
    await app.view('map');
  });

  const ports = listeningTcpSockets(app.backend.pid);
  if (ports.length) failures.push(`backend listens on TCP: ${ports.join(', ')}`);
} catch (e) {
  failures.push(String(e?.stack ?? e));
} finally {
  failures.push(...app.problems());
  await app.close();
}

const w = Math.max(...timings.map((t) => t.name.length));
for (const t of timings)
  console.log(`${t.name.padEnd(w)}  ${String(t.ms).padStart(6)} ms  ${String(t.calls).padStart(3)} calls${t.slowest.ms > 150 ? `  slowest ${t.slowest.method} ${t.slowest.ms} ms` : ''}`);
if (failures.length) {
  console.error(`\nFAILED (${failures.length}):\n- ${failures.join('\n- ')}`);
  process.exit(1);
}
console.log('\nOK: every view, no errors, no listening port');
