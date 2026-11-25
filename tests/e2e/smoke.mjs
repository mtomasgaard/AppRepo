#!/usr/bin/env node
/**
 * Smoke test: every available bundled sample x every view x both themes, against the
 * real Python engine over stdio. Fails on any console error, page error or failed
 * (non-user) API call, and asserts the Python process holds NO listening TCP socket.
 *
 *   cd frontend && npm run e2e            (real backend; falls back to --fake if the
 *                                           project endpoints do not exist yet)
 *   node tests/e2e/smoke.mjs --fake       (in-memory fake bridge)
 *   node tests/e2e/smoke.mjs --shots      (also write PNGs to tests/e2e/out/smoke/)
 */
import { mkdirSync } from 'node:fs';
import { launch, listeningTcpSockets, realBackendHasProjects, REPO } from './harness.mjs';

const argv = new Set(process.argv.slice(2));
const shots = argv.has('--shots');
let fake = argv.has('--fake');
const failures = [];
const log = (...a) => console.log(...a);
const fail = (msg) => {
  failures.push(msg);
  console.log(`  FAIL ${msg}`);
};

if (!fake && !(await realBackendHasProjects())) {
  log('! real backend has no project endpoints yet (app_info/open_sample) - running against the FAKE bridge');
  fake = true;
}
log(`mode: ${fake ? 'fake bridge' : 'python -m logatlas --stdio'}`);

const t0 = Date.now();
const app = await launch({ fake, width: 1480, height: 940 });
const checkProblems = (where) => {
  const p = app.problems();
  if (p.length) {
    fail(`${where}:\n    ${p.join('\n    ')}`);
    // reset the collectors' view by remembering how many we've reported
    app.reported = (app.reported ?? 0) + p.length;
  }
};
try {
  const state = await app.state();
  if (state.bridge !== 'ready') fail(`bridge state ${state.bridge}`);
  const views = await app.page.evaluate(() => window.__logatlas.views);
  const samples = state.samples.filter((s) => s.available);
  if (!samples.length) fail('no available bundled sample to test with');
  if (shots) mkdirSync(`${REPO}/tests/e2e/out/smoke`, { recursive: true });

  for (const s of samples) {
    const ts = Date.now();
    await app.openSample(s.id);
    const st = await app.state();
    log(`sample ${s.id}: "${st.project}" ${st.wells} wells (${Date.now() - ts} ms)`);
    if (!st.project || st.wells === 0) fail(`${s.id}: project did not load (${st.openError})`);
    for (const theme of ['light', 'dark']) {
      await app.theme(theme);
      for (const v of views) {
        const tv = Date.now();
        await app.view(v);
        const cur = await app.state();
        if (cur.view !== v) fail(`${s.id}/${v}: view did not switch`);
        const text = await app.page.locator('#content').innerText();
        if (!text.trim()) fail(`${s.id}/${v}/${theme}: empty content`);
        if (shots) await app.shot(`${REPO}/tests/e2e/out/smoke/${s.id}-${v}-${theme}.png`);
        const before = failures.length;
        const p = app.problems().slice(app.reported ?? 0);
        if (p.length) {
          fail(`${s.id}/${v}/${theme}:\n    ${p.join('\n    ')}`);
          app.reported = (app.reported ?? 0) + p.length;
        }
        log(`  ${failures.length > before ? 'x' : 'ok'} ${s.id} ${theme.padEnd(5)} ${v} (${Date.now() - tv} ms)`);
      }
    }
  }

  if (!fake) {
    const pid = app.backend.pid;
    const { socketFds, listening } = listeningTcpSockets(pid);
    if (listening.length) fail(`python (pid ${pid}) has LISTENING TCP sockets: ${listening.join(', ')}`);
    else log(`no-port check: python pid ${pid} has ${socketFds} socket fds, 0 listening TCP sockets`);
  }
} catch (e) {
  fail(`exception: ${e?.stack ?? e}`);
  checkProblems('at exception');
} finally {
  await app.close();
}

// Late bridge (pywebview injects the API after load) and no bridge at all (plain browser).
{
  const late = await launch({ fake: true, bridgeDelayMs: 1500 });
  const st = await late.state();
  if (st.bridge !== 'ready') fail(`late bridge: state ${st.bridge}`);
  const p = late.problems();
  if (p.length) fail(`late bridge: ${p.join('; ')}`);
  await late.close();
  log(`  ok late bridge (installed after 1.5 s)`);

  const none = await launch({ noBridge: true });
  await none.page.getByText('LogAtlas runs as a desktop app').waitFor({ timeout: 10_000 });
  const p2 = none.problems();
  if (p2.length) fail(`no bridge: ${p2.join('; ')}`);
  await none.close();
  log(`  ok no-bridge page`);
}

log(`\n${failures.length ? `FAILED (${failures.length})` : 'PASSED'} in ${((Date.now() - t0) / 1000).toFixed(1)} s [${fake ? 'fake bridge' : 'real backend'}]`);
process.exit(failures.length ? 1 : 0);
