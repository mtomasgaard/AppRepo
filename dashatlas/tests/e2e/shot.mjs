#!/usr/bin/env node
/**
 *   node tests/e2e/shot.mjs --view library --theme light --size 1560x960 --out /tmp/lib.png
 *   [--dashboard <id>] [--page n] [--eval js] [--click x,y] [--hover x,y] [--scroll selector:px]
 *   [--wait ms] [--scale n] [--full] [--backend python|dotnet] [--bridge pywebview|webview2]
 */
import { mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { launch, ROOT } from './harness.mjs';

const a = {};
const argv = process.argv.slice(2);
for (let i = 0; i < argv.length; i++) {
  if (!argv[i].startsWith('--')) continue;
  const k = argv[i].slice(2);
  const n = argv[i + 1];
  if (n === undefined || n.startsWith('--')) a[k] = true;
  else (a[k] = n), i++;
}
const [width, height] = String(a.size ?? '1560x960').split('x').map(Number);
const view = a.view ?? 'dashboard';
const out = resolve(a.out ?? `${ROOT}/tests/e2e/out/${a.dashboard ?? view}.png`);
mkdirSync(dirname(out), { recursive: true });
const app = await launch({ width, height, theme: a.theme ?? 'light', scale: Number(a.scale ?? 1), backend: a.backend, bridge: a.bridge });
let code = 0;
try {
  if (a.dashboard) await app.load(String(a.dashboard));
  await app.view(view);
  if (a.page) await app.run((p) => window.__dashatlas.page(p), Number(a.page));
  if (a.eval) await app.page.evaluate(a.eval), await app.idle();
  if (a.scroll) {
    const [sel, px] = String(a.scroll).split(':');
    await app.page.evaluate(([s, p]) => document.querySelector(s)?.scrollTo(0, Number(p)), [sel, px]);
    await app.page.waitForTimeout(300);
    await app.idle();
  }
  for (const key of ['click', 'hover']) {
    if (!a[key]) continue;
    for (const pt of String(a[key]).split(';')) {
      const [x, y] = pt.split(',').map(Number);
      await app.page.mouse.move(x - 4, y - 4);
      await app.page.mouse.move(x, y, { steps: 3 });
      if (key === 'click') await app.page.mouse.down(), await app.page.mouse.up();
      await app.idle();
    }
  }
  if (a.wait) await app.page.waitForTimeout(Number(a.wait));
  await app.idle();
  await app.page.screenshot({ path: out, fullPage: !!a.full });
  console.log(out);
  // tiles that show an empty state instead of their content ("No rows", "Bind ...", "No dataset")
  const empty = await app.page.evaluate(() =>
    [...document.querySelectorAll('[data-msg]')].flatMap((el) => {
      const t = el.closest('[data-widget]');
      const msg = el.getAttribute('data-msg');
      return t && msg ? [[t.getAttribute('data-widget'), t.querySelector('.title')?.firstChild?.textContent?.trim() ?? '', msg]] : [];
    }),
  );
  for (const [id, title, msg] of empty) console.log(`EMPTY ${id}\t${title}\t${msg}`);
  const slow = app.calls.filter((c) => c.ms > 300).map((c) => `${c.method} ${c.ms} ms ${(c.bytes / 1e6).toFixed(2)} MB`);
  if (slow.length) console.log('slow calls:', slow.join('; '));
  const p = app.problems();
  if (p.length) (code = 1), console.error(p.join('\n'));
} catch (e) {
  code = 1;
  console.error(e?.stack ?? e);
  console.error(app.problems().join('\n'));
} finally {
  await app.close();
}
process.exit(code);
