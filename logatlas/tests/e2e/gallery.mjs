#!/usr/bin/env node
/**
 * Shoots the README gallery (docs/img/*.png) again: run it after a change of look.
 *
 *   node tests/e2e/gallery.mjs [--out dir]       (default docs/img)
 */
import { mkdirSync } from 'node:fs';
import { launch, REPO } from './harness.mjs';

const i = process.argv.indexOf('--out');
const dir = i > 0 ? process.argv[i + 1] : `${REPO}/docs/img`;
mkdirSync(dir, { recursive: true });
const app = await launch({ width: 1480, height: 940, theme: 'light', scale: 1 });
const p = app.page;
p.setDefaultTimeout(15000);
const shot = async (name) => {
  await app.idle();
  await p.mouse.move(2, 938);
  await p.waitForTimeout(500);
  await p.screenshot({ path: `${dir}/${name}.png` });
  console.log(name);
};
let code = 0;
try {
  await app.openSample('drogon');
  for (const [view, name] of [['map', 'map'], ['logs', 'logs'], ['statistics', 'statistics'], ['spatial', 'spatial'], ['view3d', 'view3d'], ['gridqc', 'gridqc']]) {
    await app.view(view);
    await shot(name);
  }
  // linked views: the good porosity is marked in the histogram, the map shows each well's share of it
  await app.view('map');
  await p.evaluate(() => window.__logatlas.setDock({ open: true, panels: ['dist', 'xplot'] }));
  await p.evaluate(() => window.__logatlas.setMarking({ groups: [{ key: 'range:PHIT', include: [{ kind: 'range', curve: 'PHIT', min: 0.268, max: null }], exclude: [] }] }));
  await shot('linked');
  await p.evaluate(() => window.__logatlas.setMarking(null));
  await p.evaluate(() => window.__logatlas.setDock({ open: false }));
  await app.view('modeling');
  await app.idle();
  await p.locator('button', { hasText: /^\s*Run Valysar/ }).first().click();
  await p.waitForTimeout(500);
  await shot('modelling');
  await app.view('simready');
  await shot('simulation-model');
  const problems = app.problems();
  if (problems.length) throw new Error(problems.join('\n'));
} catch (e) {
  console.log('FAIL', String(e).slice(0, 600));
  await p.screenshot({ path: `${dir}/../gallery-failed.png` }).catch(() => {});
  code = 1;
} finally {
  await app.close();
}
process.exit(code);
