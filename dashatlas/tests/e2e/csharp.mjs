#!/usr/bin/env node
/**
 * What only the C# host does: a sub-app written in C#, one whose data is in its own web page, messages from the host to
 * the page, arrays in shared memory, and no port.
 *
 *   dotnet build -c Release csharp/DashAtlas.Stdio && node tests/e2e/csharp.mjs
 */
import { readFileSync } from 'node:fs';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { launch, listeningTcpSockets } from './harness.mjs';

const home = mkdtempSync(join(tmpdir(), 'dashatlas-cs-'));
const app = await launch({ width: 1480, height: 940, backend: 'dotnet', bridge: 'webview2', env: { DASHATLAS_EXAMPLE_APP: '1', DASHATLAS_HOME: home, DASHATLAS_PYTHON: '' } });
const results = [];
const ok = (name, cond, info = '') => {
  results.push([cond ? 'PASS' : 'FAIL', name, info]);
  if (!cond) process.exitCode = 1;
};
const values = (id, col) => app.page.evaluate(([i, c]) => window.__dashatlas.values(i, c), [id, col]);

try {
  ok('the C# engine answers', (await app.state()).backend === 'dotnet');
  ok('no port is open', listeningTcpSockets(app.backend.pid).length === 0);

  // ------------------------------------------------------------ a sub-app written in C#
  await app.run(() => window.__dashatlas.newBlank());
  const pal = app.page.locator('.pal');
  const appSelect = pal.locator('.apps select').first();
  await appSelect.selectOption({ label: 'Page app' });
  await app.idle();
  const down = await pal.locator('[data-app-down]').innerText();
  ok('an app that cannot answer says why', /not open/.test(down), down);
  ok('the palette lists the sub-apps', (await appSelect.locator('option').allInnerTexts()).join().includes('Reservoir'));
  await appSelect.selectOption({ label: 'Reservoir' });
  await app.idle();
  await pal.locator('[data-connect]').click();
  await app.idle();
  await pal.getByText('Oil rate per well', { exact: true }).click();
  await pal.getByText('Well map', { exact: true }).click();
  await app.idle();
  const s = await app.state();
  ok('its visuals become tiles', s.widgets.map((w) => w.plot).join() === 'line,map', s.widgets.map((w) => w.plot).join());
  const doc = await app.run(() => window.__dashatlas.doc());
  ok('the dashboard records the source', doc.sources?.[0]?.app === 'reservoir' && doc.sources[0].sample === 'forecast');

  const before = await values('reservoir_rates', 'oil_rate');
  await app.host({ host: 'refresh' });
  const after = await values('reservoir_rates', 'oil_rate');
  ok('new values of the sub-app reach the tiles', before.length === 576 && after.length === 576 && before[0] !== after[0], `${before[0]} -> ${after[0]}`);
  await app.shot(new URL('./out/csharp.png', import.meta.url).pathname);

  // ------------------------------------------------------------ a sub-app whose data is in its page
  const helper = readFileSync(new URL('../../subapp/dashSource.js', import.meta.url), 'utf8').replace('export function', 'function');
  await app.subApp(`<title>PVT</title><script>${helper}
    const p = Float32Array.from({ length: 5000 }, (_, i) => 50 + i / 10);
    defineDashSource({
      manifest: () => ({ datasets: [{ id: 'pvt_table', name: 'PVT table', rows: p.length, columns: [
        { name: 'pressure', kind: 'num', unit: 'bar', min: 50, max: 550 }, { name: 'bo', kind: 'num', title: 'Oil volume factor' }, { name: 'fluid', kind: 'cat', labels: ['Oil', 'Gas'] }] }],
        visuals: [{ id: 'bo', name: 'Bo vs pressure', plot: 'line', dataset: 'pvt_table', bind: { x: 'pressure', y: ['bo'], series: 'fluid' }, w: 12, h: 9 }] }),
      columns: () => ({ pressure: p, bo: Float64Array.from(p, (v) => 1.6 - v / 2000), fluid: Uint8Array.from(p, (_, i) => i % 2) }),
    });
  </script>`);
  await appSelect.selectOption({ label: 'Page app' });
  await app.idle();
  await pal.locator('[data-connect]').click();
  await app.idle();
  await pal.getByText('Bo vs pressure', { exact: true }).click();
  await app.idle();
  const bo = await values('pvt_table', 'bo');
  ok('data of a web sub-app is drawn', bo.length === 5000 && Math.abs(bo[0] - 1.575) < 1e-9, String(bo[0]));

  ok('no Assistant button when the host has no assistant', (await app.page.locator('[data-edit-toggle]').count()) === 1 && (await app.page.locator('[data-ai-toggle]').count()) === 0);

  // ------------------------------------------------------------ the host speaks to the page
  await app.host({ host: 'demo' });
  const demo = await app.state();
  ok('the demo dashboard opens with its data', demo.dashboard === 'Reservoir demo' && demo.widgets.length === 3 && !(await app.page.locator('.canvas, [data-canvas]').first().innerText()).includes('No dataset'));
  await app.host({ host: 'put', id: 'host_table', values: [1, 2, 3] });
  ok('a table of the host appears', (await values('host_table', 'value')).join() === '1,2,3');
  await app.host({ host: 'put', id: 'host_table', values: [4, 5] });
  ok('and is replaced', (await values('host_table', 'value')).join() === '4,5');
  await app.host({ host: 'send', event: 'theme', data: { value: 'dark' } });
  ok('theme', (await app.page.evaluate(() => document.documentElement.dataset.theme)) === 'dark');
  await app.host({ host: 'send', event: 'view', data: { id: 'data' } });
  ok('view', (await app.state()).view === 'data');
  await app.host({ host: 'send', event: 'dashboard', data: { id: 'petrophysics' } });
  ok('dashboard', (await app.state()).dashboard === 'Petrophysics' && (await app.state()).view === 'dashboard');

  const shared = app.calls.filter((c) => c.shared).length;
  ok('large columns come in shared memory, and it is given back', shared > 0 && shared === (await app.page.evaluate(() => window.__released)), `${shared} buffers`);
  ok('no page errors', app.problems().length === 0, app.problems().join(' | ').slice(0, 400));
} catch (e) {
  ok('exception', false, e?.stack ?? String(e));
} finally {
  for (const [r, n, i] of results) console.log(`${r}  ${n}${i ? `  (${i})` : ''}`);
  await app.close();
  rmSync(home, { recursive: true, force: true });
}
