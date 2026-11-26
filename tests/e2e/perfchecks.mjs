#!/usr/bin/env node
/**
 * Checks of the performance behaviour that must not regress (docs/performance-views.md, "Which
 * check proves what"). Fast, on a bundled sample; part of `npm run e2e`.
 *
 *   node tests/e2e/perfchecks.mjs [--sample drogon]
 *
 * 1. Requests are coalesced: a burst of 25 marking changes keeps at most one `marking_intervals`
 *    request in flight, sends a handful (not 25), and ends on the last marking.
 * 2. Each view opens at the top of the content pane (no scroll position carried over).
 * 3. The map still draws after a pan and a wheel zoom (content redrawn when the view rests).
 * 4. 3D with the GPU off (SwiftShader): the "Software 3D" chip; a lost WebGL context shows the
 *    veil, the other views keep working meanwhile, and after the context is restored the scene
 *    draws again with the same camera and the same marking - no reload.
 * 5. 3D without any WebGL (--disable-3d-apis): one message in the 3D view, every other view works.
 */
import { launch } from './harness.mjs';

const args = Object.fromEntries(process.argv.slice(2).map((a, i, all) => (a.startsWith('--') ? [a.slice(2), all[i + 1]] : null)).filter(Boolean));
const sample = args.sample ?? 'drogon';
const failures = [];
const check = (ok, what) => {
  console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${what}`);
  if (!ok) failures.push(what);
};
const GPU_OFF = ['--disable-gpu', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'];

/** canvas pixels that differ from the corner pixel (something is drawn) */
const inked = (page, sel) =>
  page.evaluate((s) => {
    const c = document.querySelector(s);
    if (!c) return -1;
    // WebGL under software rendering does not keep its last frame: render it in this task first
    if (s.includes('v3d')) window.__view3d?.scene?.renderNow();
    const t = document.createElement('canvas');
    t.width = 200;
    t.height = 120;
    const g = t.getContext('2d');
    g.drawImage(c, 0, 0, 200, 120);
    const d = g.getImageData(0, 0, 200, 120).data;
    let n = 0;
    for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - d[0]) + Math.abs(d[i + 1] - d[1]) + Math.abs(d[i + 2] - d[2]) > 30) n++;
    return n;
  }, sel);

// ------------------------------------------------------------------ 1 - 4: GPU off
{
  const app = await launch({ chromiumArgs: GPU_OFF });
  const { page } = app;
  try {
    await app.openSample(sample);
    console.log(`perf checks on ${sample}`);

    // 1. coalescing
    await app.view('map');
    const summary = await page.evaluate(() => window.pywebview.api.call('project_summary', '{}').then((t) => JSON.parse(t).result));
    const wells = summary.wells.filter((w) => w.nSamples > 0).map((w) => w.name);
    await page.evaluate(() => {
      const api = window.pywebview.api;
      const orig = api.call;
      const s = (window.__coalesce = { inflight: 0, max: 0, sent: 0 });
      api.call = async (m, p) => {
        if (m !== 'marking_intervals') return orig(m, p);
        s.sent++;
        s.max = Math.max(s.max, ++s.inflight);
        try {
          return await orig(m, p);
        } finally {
          s.inflight--;
        }
      };
    });
    for (let i = 0; i < 25; i++) {
      await page.evaluate((w) => window.__logatlas.setMarking({ groups: [{ key: 'wells', include: [{ kind: 'wells', wells: [w] }], exclude: [] }] }), wells[i % wells.length]);
      await page.waitForTimeout(15);
    }
    await app.idle();
    const co = await page.evaluate(() => window.__coalesce);
    const st = await app.state();
    check(co.max === 1, `at most one marking request in flight during a burst of 25 changes (max ${co.max})`);
    check(co.sent >= 1 && co.sent <= 8, `the burst sent ${co.sent} marking requests, not 25`);
    check(st.marking.active && st.marking.label.includes(wells[24 % wells.length]), `the marking ends on the last change ("${st.marking.label}")`);
    await page.evaluate(() => window.__logatlas.setMarking(null));
    await app.idle();

    // 2. scroll position per view
    await app.view('overview');
    await page.evaluate(() => (document.querySelector('.content').scrollTop = 600));
    await app.view('map');
    check((await page.evaluate(() => document.querySelector('.content').scrollTop)) === 0, 'the map opens at the top after a scrolled overview');

    // 3. the map draws after pan / zoom
    const MAP = 'canvas[aria-label^="Map of wells"]';
    const b = await page.locator(MAP).boundingBox();
    const before = await inked(page, MAP);
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
    await page.mouse.down();
    await page.mouse.move(b.x + b.width / 2 + 120, b.y + b.height / 2 + 60, { steps: 10 });
    await page.mouse.up();
    await page.mouse.wheel(0, -300);
    await page.waitForTimeout(400);
    await app.idle();
    const after = await inked(page, MAP);
    check(before > 500 && after > 500, `the map is drawn before and after pan / zoom (${before} / ${after} inked samples)`);

    // 4. 3D: software chip, context loss and recovery
    await app.view('view3d');
    await page.waitForTimeout(300);
    const gl = await page.evaluate(() => window.__view3d?.gl());
    check(gl && gl.software, `WebGL is software here (${gl?.renderer})`);
    check(await page.getByText('Software 3D', { exact: true }).isVisible(), 'the 3D view shows the "Software 3D" chip');
    // the camera may still be gliding to its home position (longer on a busy machine): read it at rest
    const camera = async () => {
      let prev = '';
      for (let i = 0; i < 40; i++) {
        const now = JSON.stringify(await page.evaluate(() => window.__view3d.scene.camera.position.toArray().map((x) => Math.round(x))));
        if (now === prev) return now;
        prev = now;
        await page.waitForTimeout(150);
      }
      return prev;
    };
    await app.idle();
    // a camera the user chose (not the default frame), so "kept" is not trivially true
    await page.evaluate(() => window.__view3d.preset('top'));
    const cam0 = await camera();
    await page.evaluate((w) => window.__logatlas.setMarking({ groups: [{ key: 'wells', include: [{ kind: 'wells', wells: [w] }], exclude: [] }] }), wells[0]);
    await app.idle();
    const label0 = (await app.state()).marking.label;
    const lose = () =>
      page.evaluate(() => {
        window.__lose = window.__view3d.scene.renderer.getContext().getExtension('WEBGL_lose_context');
        window.__lose.loseContext();
      });
    // (a) lost and restored while the 3D view stays open: the same scene carries on
    await lose();
    await page.waitForTimeout(300);
    check((await page.evaluate(() => window.__view3d.gl().lost)) === true, 'a lost context is noticed (veil shown)');
    await page.evaluate(() => window.__lose.restoreContext());
    await page.waitForTimeout(800);
    await app.idle();
    const gl2 = await page.evaluate(() => window.__view3d?.gl());
    const cam1 = await camera();
    check(gl2 && !gl2.lost, 'the context is restored without a reload');
    check(cam0 === cam1, `the camera is kept across the loss (${cam0} / ${cam1})`);
    check((await app.state()).marking.label === label0, 'the marking is kept across the loss');
    check((await inked(page, '.v3d .stage canvas')) > 500, 'the scene draws again after the restore');
    // (b) lost, then the user goes elsewhere and comes back: the other views work, the 3D view draws anew
    await lose();
    await page.waitForTimeout(300);
    await app.view('map');
    check((await inked(page, MAP)) > 500 && app.problems().length === 0, 'the map works while the 3D context is lost');
    await app.view('view3d');
    await app.idle();
    const home1 = await camera();
    check((await inked(page, '.v3d .stage canvas')) > 500, 'the 3D view draws again after leaving it with a lost context');
    check((await app.state()).marking.label === label0, 'the marking is still there');
    // the default frame does not depend on which answer (wells or grid) arrives first
    await app.view('map');
    await app.view('view3d');
    await app.idle();
    const home2 = await camera();
    check(home1 === home2, `the default 3D frame is the same on every visit (${home1} / ${home2})`);
    await page.evaluate(() => window.__logatlas.setMarking(null));
    await app.idle();
    const p = app.problems();
    check(p.length === 0, `no console / page / API errors${p.length ? '\n      ' + p.join('\n      ') : ''}`);
  } catch (e) {
    failures.push(String(e.stack ?? e));
    console.error(e);
  } finally {
    await app.close();
  }
}

// ------------------------------------------------------------------ 5: no WebGL at all
{
  const app = await launch({ chromiumArgs: ['--disable-gpu', '--disable-3d-apis'] });
  const { page } = app;
  try {
    await app.openSample(sample);
    await app.view('view3d');
    check(await page.getByText('The 3D view needs WebGL').isVisible(), 'without WebGL the 3D view says so');
    for (const v of ['map', 'logs', 'statistics']) await app.view(v);
    const p = app.problems();
    check(p.length === 0, `other views work without WebGL${p.length ? '\n      ' + p.join('\n      ') : ''}`);
  } catch (e) {
    failures.push(String(e.stack ?? e));
    console.error(e);
  } finally {
    await app.close();
  }
}

if (failures.length) {
  console.error(`\n${failures.length} perf check(s) failed`);
  process.exit(1);
}
console.log('perf checks passed');
