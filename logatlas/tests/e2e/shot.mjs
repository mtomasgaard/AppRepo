#!/usr/bin/env node
/**
 * Screenshot CLI.
 *
 *   node tests/e2e/shot.mjs --sample drogon --view overview --theme dark --size 1480x940 --out /tmp/x.png
 *
 * Options
 *   --sample <id>     open this bundled sample first (omit: whatever startup shows)
 *   --view <id>       overview | map | logs | statistics | spatial | view3d | gridqc
 *   --theme <t>       light | dark (default light)
 *   --size <WxH>      viewport in CSS px (default 1480x940); screenshots are 2x
 *   --out <path>      PNG path (default tests/e2e/out/<sample>-<view>-<theme>.png)
 *   --well <name>     set the highlighted well
 *   --eval <js>       run JS in the page after navigation (e.g. set view-local state)
 *   --hover <x,y>     move the mouse there before the shot (tooltips), CSS px
 *   --wait <ms>       extra settle time after idle (animations, WebGL)
 *   --full            full-page screenshot (content taller than the viewport is cut otherwise)
 *   --fake            use the in-memory fake bridge instead of Python
 *   --scale <n>       deviceScaleFactor (default 2)
 * Prints the PNG path, then any console / page / API errors (exit code 1 if there were any).
 */
import { mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { launch, REPO } from './harness.mjs';

function parseArgs(argv) {
  const o = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith('--')) continue;
    const key = a.slice(2);
    const next = argv[i + 1];
    if (next === undefined || next.startsWith('--')) o[key] = true;
    else {
      o[key] = next;
      i++;
    }
  }
  return o;
}

const args = parseArgs(process.argv.slice(2));
const [width, height] = String(args.size ?? '1480x940').split('x').map(Number);
const theme = args.theme === 'dark' ? 'dark' : 'light';
const view = args.view ?? 'overview';
const out = resolve(args.out ?? `${REPO}/tests/e2e/out/${args.sample ?? 'app'}-${view}-${theme}.png`);
mkdirSync(dirname(out), { recursive: true });

const app = await launch({ fake: !!args.fake, width, height, theme, scale: Number(args.scale ?? 2) });
let code = 0;
try {
  if (args.sample) await app.openSample(args.sample);
  if (args.project) {
    // any project folder (a large field takes its time: no default timeout on the open)
    const ok = await app.page.evaluate((p) => window.__logatlas.openProject(p), resolve(String(args.project)));
    if (!ok) throw new Error(`could not open ${args.project}`);
    await app.idle();
  }
  if (args.well) await app.page.evaluate((w) => window.__logatlas.highlight(w), args.well);
  await app.view(view);
  if (args.eval) {
    await app.page.evaluate(args.eval);
    await app.idle();
  }
  if (args.hover) {
    const [hx, hy] = String(args.hover).split(',').map(Number);
    await app.page.mouse.move(hx - 5, hy - 5);
    await app.page.mouse.move(hx, hy, { steps: 3 });
    await app.page.waitForTimeout(150);
  }
  if (args.wait) await app.page.waitForTimeout(Number(args.wait));
  await app.shot(out, { fullPage: !!args.full });
  console.log(out);
  const problems = app.problems();
  if (problems.length) {
    code = 1;
    console.error(problems.join('\n'));
  }
} catch (e) {
  code = 1;
  console.error(e?.stack ?? e);
  const problems = app.problems();
  if (problems.length) console.error(problems.join('\n'));
} finally {
  await app.close();
}
process.exit(code);
