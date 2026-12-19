#!/usr/bin/env node
/**
 * End-to-end smoke test: every example dashboard renders without page errors, tiles move and
 * resize by dragging (snapping to the grid), the palette adds plots, undo works, marking links.
 *
 *   node tests/e2e/smoke.mjs [--backend python|dotnet] [--bridge pywebview|webview2]
 */
import { launch } from './harness.mjs';

const arg = (k, d) => {
  const i = process.argv.indexOf(`--${k}`);
  return i > 0 ? process.argv[i + 1] : d;
};
const app = await launch({ width: 1600, height: 1000, backend: arg('backend', 'python'), bridge: arg('bridge', 'pywebview') });
const results = [];
const ok = (name, cond, info = '') => {
  results.push([cond ? 'PASS' : 'FAIL', name, info]);
  if (!cond) process.exitCode = 1;
};
const st = () => app.state();
const wid = (s, id) => s.widgets.find((w) => w.id === id);

try {
  const list = await app.run(() => window.__dashatlas.list());
  const examples = list.filter((d) => d.source === 'example').map((d) => d.id);
  ok('examples listed', examples.length >= 4, examples.join(', '));
  for (const id of examples.filter((e) => e !== 'linked-apps')) {
    await app.load(id);
    const s = await st();
    for (let p = 0; p < s.pages; p++) {
      await app.run((i) => window.__dashatlas.page(i), p);
      await app.idle();
    }
    ok(`renders ${id}`, app.problems().length === 0, `${s.pages} pages`);
  }

  // ------------------------------------------------------------ drag and resize
  await app.load('field-overview');
  await app.run(() => window.__dashatlas.setEdit(true));
  await app.idle();
  const before = wid(await st(), 'w006');
  const box = await app.page.locator('[data-widget=w006]').boundingBox();
  const cell = await app.run(() => window.__dashatlas.cell());
  // resize from the corner: +2 columns, +3 rows
  const se = await app.page.locator('[data-widget=w006] .rz.se').boundingBox();
  await app.page.mouse.move(se.x + se.width / 2, se.y + se.height / 2);
  await app.page.mouse.down();
  await app.page.mouse.move(se.x + 2 * cell.w, se.y + 3 * cell.h, { steps: 8 });
  await app.page.mouse.up();
  await app.idle();
  let after = wid(await st(), 'w006');
  ok('corner resize snaps to the grid', after.w === before.w + 2 && after.h === before.h + 3, `${before.w}x${before.h} -> ${after.w}x${after.h}`);
  const others = (await st()).widgets.filter((w) => w.id !== 'w006');
  const overlaps = others.some((o) => o.x < after.x + after.w && after.x < o.x + o.w && o.y < after.y + after.h && after.y < o.y + o.h);
  ok('neighbours make room', !overlaps);

  // resize the width from the right edge
  const e = await app.page.locator('[data-widget=w006] .rz.e').boundingBox();
  await app.page.mouse.move(e.x + e.width / 2, e.y + e.height / 2);
  await app.page.mouse.down();
  await app.page.mouse.move(e.x - 3 * cell.w, e.y + e.height / 2, { steps: 6 });
  await app.page.mouse.up();
  await app.idle();
  const narrow = wid(await st(), 'w006');
  ok('edge resize', narrow.w === after.w - 3 && narrow.h === after.h, `${after.w} -> ${narrow.w}`);

  // move by the title bar to the right
  const bar = await app.page.locator('[data-widget=w006] .bar').boundingBox();
  await app.page.mouse.move(bar.x + 60, bar.y + bar.height / 2);
  await app.page.mouse.down();
  await app.page.mouse.move(bar.x + 60 + 4 * cell.w, bar.y + bar.height / 2 + 2, { steps: 8 });
  await app.page.mouse.up();
  await app.idle();
  const moved = wid(await st(), 'w006');
  ok('move snaps to the grid', moved.x === narrow.x + 4, `x ${narrow.x} -> ${moved.x}`);
  void box;

  // properties panel resize
  await app.run(() => window.__dashatlas.resize('w006', 12, 12));
  ok('resize op', ((w) => w.w === 12 && w.h === 12)(wid(await st(), 'w006')));

  // undo
  await app.run(() => window.__dashatlas.undo());
  ok('undo', wid(await st(), 'w006').w === moved.w);

  // palette click and drop
  const n0 = (await st()).widgets.length;
  await app.page.locator('[data-add-plot=tornado]').click();
  await app.idle();
  ok('palette click adds a plot', (await st()).widgets.length === n0 + 1);
  const canvas = await app.page.locator('[data-canvas]').boundingBox();
  await app.page.locator('[data-add-plot=histogram]').dragTo(app.page.locator('[data-canvas]'), { targetPosition: { x: 60, y: 600 } });
  await app.idle();
  ok('palette drag drops a plot', (await st()).widgets.length === n0 + 2);

  // marking links datasets by well
  await app.run(() => window.__dashatlas.mark('wells', [0, 1, 2]));
  await app.idle();
  const rows = await app.page.locator('[data-widget=w009] tbody tr:not(.pad)').count();
  ok('limit-to-marked table shows the marked wells', rows === 3, `${rows} rows`);
  ok('no page errors', app.problems().length === 0, app.problems().slice(0, 3).join(' | '));
} catch (e) {
  ok('exception', false, e?.stack ?? String(e));
} finally {
  for (const [r, n, i] of results) console.log(`${r}  ${n}${i ? `  (${i})` : ''}`);
  await app.close();
}
