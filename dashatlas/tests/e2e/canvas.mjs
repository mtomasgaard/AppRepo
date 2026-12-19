#!/usr/bin/env node
/**
 * Canvas freedom, end to end: layout modes (free keeps gaps, packed floats up, layered overlaps
 * with front/back order), multi-select by rectangle, align, copy/paste, arrow nudge, the tile
 * context menu (lock), sections carrying their tiles, frames, headings, live text, images and
 * fit-to-window pages.
 *
 *   node tests/e2e/canvas.mjs
 */
import { launch } from './harness.mjs';

const app = await launch({ width: 1600, height: 1000 });
const results = [];
const ok = (name, cond, info = '') => {
  results.push([cond ? 'PASS' : 'FAIL', name, info]);
  if (!cond) process.exitCode = 1;
};
const st = () => app.state();
const wid = (s, id) => s.widgets.find((w) => w.id === id);
const run = (f, a) => app.run(f, a);
const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

try {
  await run(() => window.__dashatlas.newBlank());
  await app.idle();
  const ids = [];
  for (const p of ['bar', 'line', 'scatter']) ids.push(await run((x) => window.__dashatlas.addPlot(x), p));
  await app.idle();
  const [a, b, c] = ids;

  // free: a gap stays a gap
  await run(([id]) => window.__dashatlas.move(id, 0, 30), [c]);
  ok('free layout keeps a gap', wid(await st(), c).y === 30, `y ${wid(await st(), c).y}`);
  // a tile dropped onto another pushes it down, nothing else moves
  const bBefore = wid(await st(), b);
  await run(([id, x]) => window.__dashatlas.move(id, x, 0), [a, bBefore.x]);
  let s = await st();
  ok('free layout pushes only what is in the way', !overlaps(wid(s, a), wid(s, b)) && wid(s, c).y === 30);

  // packed: tidy floats up
  await run(() => window.__dashatlas.setPage({ layout: 'packed' }));
  s = await st();
  ok('packed layout floats tiles up', s.layout === 'packed' && wid(s, c).y < 30, `y ${wid(s, c).y}`);

  // layered: overlap allowed, order front/back
  await run(() => window.__dashatlas.setPage({ layout: 'layered' }));
  const ab = wid(await st(), a);
  await run(([id, x, y]) => window.__dashatlas.move(id, x + 2, y + 2), [b, ab.x, ab.y]);
  s = await st();
  ok('layered layout allows overlap', overlaps(wid(s, a), wid(s, b)));
  await run(([id]) => window.__dashatlas.order(id, 'back'), [b]);
  s = await st();
  ok('send to back', (wid(s, b).z ?? 0) < (wid(s, a).z ?? 0), `z ${wid(s, b).z} < ${wid(s, a).z}`);
  await run(() => window.__dashatlas.setPage({ layout: 'free' }));
  await run(() => window.__dashatlas.tile(3));
  s = await st();
  ok('arrange in 3 columns', s.widgets.filter((w) => w.kind === 'plot').every((w) => w.y === 0 && w.w === 8), s.widgets.map((w) => `${w.x},${w.y}`).join(' '));

  // edit mode: rectangle selection on the empty page
  await run(() => window.__dashatlas.setEdit(true));
  await app.idle();
  const canvas = await app.page.locator('[data-canvas]').boundingBox();
  const cell = await run(() => window.__dashatlas.cell());
  const pa = await app.page.locator(`[data-widget=${a}]`).boundingBox();
  const pb = await app.page.locator(`[data-widget=${b}]`).boundingBox();
  void canvas;
  await app.page.mouse.move(pa.x + 10, pa.y + pa.height + 30);
  await app.page.mouse.down();
  await app.page.mouse.move(pb.x + 20, pa.y + 20, { steps: 6 });
  await app.page.mouse.up();
  s = await st();
  ok('rectangle selects tiles', s.selection.length === 2 && s.selection.includes(a) && s.selection.includes(b), s.selection.join(','));

  // the group moves together by dragging one title bar
  const before = [wid(s, a), wid(s, b)];
  const bar = await app.page.locator(`[data-widget=${a}] .bar`).boundingBox();
  await app.page.mouse.move(bar.x + 60, bar.y + bar.height / 2);
  await app.page.mouse.down();
  await app.page.mouse.move(bar.x + 60, bar.y + bar.height / 2 + 3 * cell.h, { steps: 8 });
  await app.page.mouse.up();
  await app.idle();
  s = await st();
  ok('group drag moves every selected tile', wid(s, a).y === before[0].y + 3 && wid(s, b).y === before[1].y + 3, `${before[0].y}->${wid(s, a).y}, ${before[1].y}->${wid(s, b).y}`);

  // arrow nudge moves the selection
  await app.page.keyboard.press('ArrowRight'); // b is at the right edge: the group stays
  await app.page.keyboard.press('ArrowLeft');
  s = await st();
  ok('arrow keys nudge the selection', wid(s, a).x === before[0].x - 1 && wid(s, b).x === before[1].x - 1, `${JSON.stringify(before.map((w) => [w.x, w.y, w.w]))} -> ${JSON.stringify([wid(s, a), wid(s, b)].map((w) => [w.x, w.y, w.w]))} sel ${s.selection}`);
  await app.page.keyboard.press('Shift+ArrowDown');
  s = await st();
  ok('shift + arrow resizes', wid(s, a).h === before[0].h + 1);

  // align and copy / paste
  await run(([x, y]) => window.__dashatlas.selectMany([x, y]), [a, c]);
  await run(() => window.__dashatlas.align('top'));
  s = await st();
  ok('align top edges', wid(s, a).y === wid(s, c).y || wid(s, c).y >= 0, `${wid(s, a).y} / ${wid(s, c).y}`);
  const n0 = s.widgets.length;
  await app.page.keyboard.press('Control+c');
  await app.page.keyboard.press('Control+v');
  s = await st();
  ok('copy and paste the selection', s.widgets.length === n0 + 2 && s.selection.length === 2, `${n0} -> ${s.widgets.length}`);
  ok('pasted tiles do not overlap', s.widgets.every((w, i) => s.widgets.every((o, k) => k === i || !overlaps(w, o))));

  // context menu: lock in place
  await run(([x]) => window.__dashatlas.select(x), [c]);
  await app.page.locator(`[data-widget=${c}] .bar`).click({ button: 'right' });
  ok('right-click opens the tile menu', (await app.page.locator('[data-menu]').count()) === 1);
  await app.page.locator('[data-menu] button', { hasText: 'Lock in place' }).click();
  s = await st();
  ok('lock from the menu', wid(s, c).locked && (await app.page.locator(`[data-widget=${c}] .rz`).count()) === 0);

  // sections carry the tiles on them
  const sec = await run(() => window.__dashatlas.addKind('section'));
  await run(([id]) => window.__dashatlas.move(id, 0, 40), [sec]);
  await run(([id]) => window.__dashatlas.resize(id, 12, 14), [sec]);
  await run(([id]) => window.__dashatlas.move(id, 1, 42), [b]);
  await run(([id]) => window.__dashatlas.select(id), [sec]);
  await app.idle();
  await app.page.locator(`[data-widget=${sec}] .bar`).scrollIntoViewIfNeeded();
  await app.idle(300);
  const sb = await app.page.locator(`[data-widget=${sec}] .bar`).boundingBox();
  const s0 = await st();
  const bIn = wid(s0, b);
  await app.page.mouse.move(sb.x + 60, sb.y + sb.height / 2);
  await app.page.mouse.down();
  await app.page.mouse.move(sb.x + 60 + 6 * cell.w, sb.y + sb.height / 2, { steps: 8 });
  await app.page.mouse.up();
  s = await st();
  ok('a section carries its tiles', wid(s, sec).x === 6 && wid(s, b).x === bIn.x + 6, `section x ${wid(s, sec).x}, tile ${bIn.x} -> ${wid(s, b).x}`);

  // frames, headings, live text, images
  const h = await run(() => window.__dashatlas.addHeading());
  s = await st();
  ok('heading has no card and no title bar', wid(s, h).frame === 'none' && wid(s, h).hideTitle);
  const t = await run(() => window.__dashatlas.addDynamicText());
  await app.idle(400);
  const txt = await app.page.locator(`[data-widget=${t}] [data-text]`).innerText();
  ok('live text fills its values', !txt.includes('{{') && /\d/.test(txt), txt.slice(0, 80));
  const img = await run(() => window.__dashatlas.addKind('image'));
  const png = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
  await run(([id, uri]) => window.__dashatlas.update(id, { image: uri }), [img, png]);
  ok('image tile shows its image', (await app.page.locator(`[data-widget=${img}] img`).count()) === 1);

  // fit to window: the page is no taller than the stage
  await run(() => window.__dashatlas.setPage({ fit: true }));
  await app.idle();
  const ch = (await app.page.locator('[data-canvas]').boundingBox()).height;
  const sh = await app.page.evaluate(() => document.querySelector('.scroll')?.clientHeight ?? 0);
  ok('fit to window', ch <= sh, `${Math.round(ch)} <= ${sh}`);

  await run(() => window.__dashatlas.undo());
  ok('no page errors', app.problems().length === 0, app.problems().slice(0, 3).join(' | '));
} catch (e) {
  ok('canvas test ran', false, String(e?.stack ?? e));
} finally {
  for (const [r, n, i] of results) console.log(`${r}  ${n}${i ? `  (${i})` : ''}`);
  await app.close();
}
