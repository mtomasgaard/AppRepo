#!/usr/bin/env node
/**
 * The Assistant panel end to end with the offline scripted provider (DASHATLAS_AI=scripted):
 * a request becomes validated canvas ops on the engine, the new document lands as ONE undo
 * step, the answer lists the ops, and an app visual brings its source along.
 *
 *   node tests/e2e/assistant.mjs
 */
import { launch } from './harness.mjs';

const app = await launch({ width: 1600, height: 1000, env: { DASHATLAS_AI: 'scripted' } });
const results = [];
const ok = (name, cond, info = '') => {
  results.push([cond ? 'PASS' : 'FAIL', name, info]);
  if (!cond) process.exitCode = 1;
};

try {
  await app.run(() => window.__dashatlas.newBlank());
  await app.idle();
  await app.page.locator('[data-ai-toggle]').click();
  await app.page.locator('[data-ai-panel]').waitFor();
  await app.page.waitForFunction(() => !document.querySelector('[data-ai-input]')?.disabled, null, { timeout: 15000 });
  ok('panel opens with a provider', true);
  await app.page.locator('[data-ai-input]').fill('heading Field review; oil rate per well over time; theme ember');
  await app.page.keyboard.press('Enter');
  await app.page.locator('[data-ai-msg=ai]').waitFor({ timeout: 60000 });
  await app.idle();
  const s = await app.state();
  const reply = await app.page.locator('[data-ai-msg=ai]').innerText();
  ok('the answer lists its ops', /reused: Well oil rates/.test(reply), reply.replace(/\s+/g, ' ').slice(0, 120));
  ok('heading and app visual added', s.widgets.length === 2 && s.widgets.some((w) => w.kind === 'text'), String(s.widgets.length));
  const doc = await app.run(() => window.__dashatlas.doc());
  ok('the source is recorded', doc.sources?.[0]?.app === 'simatlas' && doc.palette === 'ember');
  await app.page.waitForTimeout(400);
  const tileText = await app.page.locator('[data-widget]').allInnerTexts();
  ok('the app visual draws (its dataset is known)', (await app.page.locator('[data-widget] canvas').count()) >= 1 && !tileText.some((t) => /No dataset/.test(t)), tileText.join(' | ').slice(0, 160));
  await app.run(() => window.__dashatlas.undo());
  ok('one undo takes the whole answer back', (await app.state()).widgets.length === 0);
  await app.shot(new URL('./out/assistant.png', import.meta.url).pathname);
  ok('no page errors', app.problems().length === 0, app.problems().join(' | ').slice(0, 300));
} catch (e) {
  ok('ran without exceptions', false, String(e?.stack ?? e).slice(0, 400));
} finally {
  for (const [r, n, i] of results) console.log(`${r}  ${n}${i ? `  (${i})` : ''}`);
  await app.close();
}
