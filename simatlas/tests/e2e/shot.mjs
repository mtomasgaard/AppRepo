#!/usr/bin/env node
/**
 *   node tests/e2e/shot.mjs --sample synthetic --view map --theme dark --size 1560x960 --out /tmp/map.png
 *   [--project <store>] [--set '{"prop":"PRESSURE","step":10}'] [--eval js] [--click x,y] [--hover x,y] [--wait ms] [--scale n]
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
const view = a.view ?? 'overview';
const out = resolve(a.out ?? `${ROOT}/tests/e2e/out/${a.sample ?? 'app'}-${view}.png`);
mkdirSync(dirname(out), { recursive: true });
const app = await launch({ width, height, theme: a.theme ?? 'dark', scale: Number(a.scale ?? 1) });
let code = 0;
try {
  if (a.sample) await app.openSample(a.sample);
  if (a.project) await app.openProject(resolve(String(a.project)));
  await app.view(view);
  if (a.set) await app.set(JSON.parse(a.set));
  if (a.eval) await app.page.evaluate(a.eval), await app.idle();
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
  await app.shot(out);
  console.log(out);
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
