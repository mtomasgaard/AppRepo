#!/usr/bin/env node
/**
 * The assistant panel end to end: the real bundle in headless Chromium, `python -m logatlas
 * --stdio` with LOGATLAS_ASSISTANT=simulated - the SCRIPTED stand-in for a language model
 * (logatlas/assistant/simulated/policy.py; no model anywhere). docs/assistant.md, section 10 (U1).
 *
 *   node tests/e2e/assistant.mjs [--shots docs/img/assistant] [--keep]
 *
 * Works on a private copy of Drogon in a temporary folder (recipes, edits, report drafts and the
 * "Downloads" the report is saved to all stay there; nothing is written into data/), removed at
 * the end unless --keep. Three app starts: simulated (most checks), off, unavailable (auto
 * without any authentication).
 *
 * With --shots <dir> it also writes the screenshots of docs/img/assistant (light and dark).
 */
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, symlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { launch } from './harness.mjs';

const argv = process.argv.slice(2);
const shotsDir = argv.includes('--shots') ? resolve(argv[argv.indexOf('--shots') + 1]) : null;
const keep = argv.includes('--keep');
if (shotsDir) mkdirSync(shotsDir, { recursive: true });

const failures = [];
const log = (...a) => console.log(...a);
const check = (ok, what) => {
  log(`  ${ok ? 'ok  ' : 'FAIL'} ${what}`);
  if (!ok) failures.push(what);
};

// ------------------------------------------------------------------ a private copy of Drogon
const tmp = mkdtempSync(join(tmpdir(), 'logatlas-assistant-'));
const home = join(tmp, 'home');
mkdirSync(join(home, 'Downloads'), { recursive: true });
const ENV = {
  LOGATLAS_ASSISTANT_REPORTS: join(tmp, 'reports'),
  LOGATLAS_ASSISTANT_CONFIG: join(tmp, 'no-assistant.json'),
  HOME: home, // the report's "Save" without a dialog goes to ~/Downloads: here, the temp folder
  USERPROFILE: home,
};
// variables of the user's own set-up that would change what the assistant does here
const CLEAR = Object.fromEntries(
  Object.keys(process.env).filter((k) => k.startsWith('LOGATLAS_ASSISTANT') || ['COPILOT_GITHUB_TOKEN', 'GH_TOKEN', 'GITHUB_TOKEN'].includes(k)).map((k) => [k, null]),
);

function copyDrogon(source, name) {
  const dir = join(tmp, name, 'drogon'); // the folder name keeps the sample's suggested contacts
  mkdirSync(dir, { recursive: true });
  for (const name of readdirSync(source)) {
    if (name.startsWith('logatlas.')) continue; // sidecars of earlier sessions
    if (name === 'grid') symlinkSync(join(source, name), join(dir, name));
    else cpSync(join(source, name), join(dir, name), { recursive: true });
  }
  return dir;
}

let app = null;
let page = null;
let reported = 0;
/** the harness's start-up script runs in every frame; in the report's sandboxed frame it is refused */
const SANDBOX_BLOCKED = /Blocked script execution in 'about:srcdoc' because the document's frame is sandboxed/;
const clean = (where) => {
  const all = app.problems().slice(reported);
  reported += all.length;
  const p = all.filter((m) => !SANDBOX_BLOCKED.test(m));
  check(p.length === 0, `${where}: no errors${p.length ? '\n      ' + p.join('\n      ') : ''}`);
};
const hook = (fn, arg) => page.evaluate(fn, arg);
const ast = () => hook(() => window.__logatlas.assistant());
const bridge = (method, params = {}) =>
  hook(([m, p]) => window.pywebview.api.call(m, JSON.stringify(p)).then((t) => JSON.parse(t)), [method, params]);
const pollCalls = () => app.calls.filter((c) => c.method === 'assistant_poll').length;

/** wait until the assistant has no turn running (state idle / unavailable) and the app settled */
async function turnDone(timeout = 60_000) {
  await page.waitForFunction(() => {
    const a = window.__logatlas.assistant();
    return !['starting', 'running', 'waiting'].includes(a.state);
  }, null, { timeout });
  await app.idle();
}
async function ask(text) {
  const input = page.locator('[data-assistant-input]');
  await input.fill(text);
  await input.press('Enter');
  await page.waitForFunction((t) => [...document.querySelectorAll('[data-item="user"]')].some((e) => e.textContent === t), text, { timeout: 10_000 });
}
/** an approval card's button, once it accepts clicks */
async function decide(decision) {
  const b = page.locator(`[data-assistant-pending] [data-decision="${decision}"]`).first();
  await b.waitFor({ state: 'visible', timeout: 20_000 });
  await page.waitForFunction((d) => !document.querySelector(`[data-assistant-pending] [data-decision="${d}"]`)?.disabled, decision, { timeout: 5_000 });
  await b.click();
}
const lastAnswer = () => page.locator('[data-item="text"]').last().innerText();
const count = (sel) => page.locator(sel).count();
async function shot(name) {
  if (!shotsDir) return;
  await page.mouse.move(2, 2);
  await hook(() => document.activeElement?.blur?.());
  await app.idle();
  await page.waitForTimeout(400);
  await app.shot(join(shotsDir, `${name}.png`));
}
async function openPanel() {
  if (!(await ast()).open) await page.click('[data-assistant-toggle]');
  await page.waitForSelector('[data-assistant-panel]');
  await app.idle();
}
async function closePanel() {
  if ((await ast()).open) await page.click('[data-assistant-toggle]');
  await page.waitForSelector('[data-assistant-panel]', { state: 'detached' });
  await app.idle();
}
/** the largest canvas / svg of the view, and the view's content box */
const measure = () =>
  hook(() => {
    const content = document.querySelector('main.content').getBoundingClientRect();
    let best = null;
    for (const el of document.querySelectorAll('main.content canvas, main.content svg')) {
      const r = el.getBoundingClientRect();
      if (r.width * r.height > (best ? best.w * best.h : 0)) best = { w: r.width, h: r.height, right: r.right, tag: el.tagName };
    }
    return { contentW: content.width, contentRight: content.right, el: best };
  });

const t0 = Date.now();
try {
  // ================================================================== 1. simulated
  for (const theme of ['light', 'dark']) {
    app = await launch({ theme, pythonEnv: { ...CLEAR, ...ENV, LOGATLAS_ASSISTANT: 'simulated' } });
    page = app.page;
    reported = 0;
    log(`\nsimulated assistant (${theme})`);
    const first = theme === 'light';

    await app.openSample('drogon');
    const source = (await bridge('project_summary')).result.path;
    const dir = copyDrogon(source, theme);
    if (!(await hook((p) => window.__logatlas.openProject(p), dir))) throw new Error('could not open the copy of Drogon');
    await page.waitForFunction(() => window.__logatlas.state().grid.name !== null || window.__logatlas.state().grid.error !== null, null, { timeout: 120_000 });
    await app.idle();

    // ---------------------------------------------------------------- closed by default
    if (first) {
      check((await count('[data-assistant-toggle]')) === 1, 'the assistant button is in the shell');
      check((await count('[data-assistant-panel]')) === 0, 'the panel is closed by default');
      const p0 = pollCalls();
      await page.waitForTimeout(2500);
      check(pollCalls() === p0 && p0 === 0, `no polling while the panel is closed and nothing runs (${p0} polls)`);
      check(app.calls.filter((c) => c.method === 'assistant_status').length === 1, 'one assistant_status at start');
    }

    // ---------------------------------------------------------------- views re-measure with the panel open
    // beside the panel, a view must measure exactly as in a window narrower by the panel's width
    if (first) {
      for (const view of ['map', 'statistics', 'logs']) {
        await app.view(view);
        await page.waitForTimeout(600);
        const before = await measure();
        await openPanel();
        await page.waitForTimeout(600);
        await app.idle();
        const after = await measure();
        const pw = Math.round(await hook(() => document.querySelector('[data-assistant-panel]').getBoundingClientRect().width));
        await closePanel();
        await page.setViewportSize({ width: 1480 - pw, height: 940 });
        await page.waitForTimeout(600);
        await app.idle();
        const narrow = await measure();
        await page.setViewportSize({ width: 1480, height: 940 });
        await page.waitForTimeout(600);
        await app.idle();
        const back = await measure();
        const same = Math.abs(after.contentW - narrow.contentW) < 2 && Math.abs(after.el.w - narrow.el.w) < 2 && Math.abs(after.el.h - narrow.el.h) < 2;
        check(same && Math.abs(after.el.w - before.el.w) >= 2, `${view}: with the panel (${pw} px) the view re-measures as in a ${1480 - pw} px window (content ${Math.round(before.contentW)} -> ${Math.round(after.contentW)}; ${after.el.tag} ${Math.round(before.el.w)} -> ${Math.round(after.el.w)} px, narrow window ${Math.round(narrow.el.w)} px)`);
        check(Math.abs(back.contentW - before.contentW) < 2 && Math.abs(back.el.w - before.el.w) < 2, `${view}: back to full width when closed (${Math.round(back.el.w)} px)`);
      }
      // a narrow window: the panel lies over the view, which keeps its size
      await page.setViewportSize({ width: 1100, height: 800 });
      await app.view('map');
      await page.waitForTimeout(500);
      const before = await measure();
      await openPanel();
      const after = await measure();
      const overlay = await hook(() => document.querySelector('[data-assistant-panel]').classList.contains('overlay'));
      check(overlay && Math.abs(after.contentW - before.contentW) < 2, `narrow window (1100 px): the panel lies over the view, the map keeps ${Math.round(after.contentW)} px`);
      await closePanel();
      await page.setViewportSize({ width: 1480, height: 940 });
      await app.idle();
    }

    // ---------------------------------------------------------------- opens by shortcut; the label
    await app.view('statistics');
    await page.keyboard.press('Control+i');
    await page.waitForSelector('[data-assistant-panel]');
    await app.idle();
    const label = await page.locator('[data-assistant-label]').innerText();
    check(label === 'Simulated - no language model', `Ctrl+I opens it; the label says "${label}"`);
    check((await count('[data-start]')) > 0 && (await count('[data-start]')) <= 3, `an empty conversation offers ${await count('[data-start]')} starting points`);
    const tIdle = Date.now();
    await page.evaluate(() => window.__logatlas.idle());
    check(Date.now() - tIdle < 3000, `window.__logatlas.idle() resolves with the panel open and idle (${Date.now() - tIdle} ms)`);

    // ---------------------------------------------------------------- a data question
    await ask('What is the average porosity in Valysar?');
    await turnDone();
    const stats = (await bridge('statistics', { curves: ['PHIT'], filter: { zones: ['Valysar'] }, groupBy: 'zone' })).result;
    const st = stats.groups[0].stats.PHIT;
    const answer = await lastAnswer();
    const mean = Number(st.mean.toPrecision(3)).toString();
    check(answer.includes(`mean ${mean}`) && answer.includes(st.n.toLocaleString('en-US')), `the answer's numbers are the endpoint's (mean ${mean}, n = ${st.n.toLocaleString('en-US')})`);
    const reads = page.locator('[data-item="reads"]').last();
    check((await reads.innerText()).includes('app_state, curve_statistics'), 'one activity row names the tools (app_state, curve_statistics)');
    await reads.locator('button.row').click();
    const det = reads.locator('[data-call="curve_statistics"]');
    await det.locator('summary', { hasText: 'Sent to the model' }).click();
    const sent = await det.locator('[data-sent]').innerText();
    check(JSON.parse(sent).rows[0].n === st.n, `"sent" opens on demand and is exactly what the model got (rows[0].n = ${JSON.parse(sent).rows[0].n})`);
    await reads.locator('button.row').click();
    clean('data question');
    if (first) {
      const p0 = pollCalls();
      await page.waitForTimeout(2000);
      check(pollCalls() === p0, 'no polling while the panel is open and idle');
    }
    await shot(`panel-data-answer-${theme}`);

    // ---------------------------------------------------------------- a chart
    await ask('Plot a histogram of PHIT by zone');
    await turnDone();
    const chart = page.locator('[data-item="chart"]').last();
    const marks = await chart.locator('svg .mark').count();
    const fill = await chart.locator('svg .mark').first().evaluate((el) => getComputedStyle(el).fill);
    check(marks === 90, `the chart is in the chat with its data marks (${marks} class="mark")`);
    // the app's first palette colour as the page resolves it (per theme), not a copy that can go stale
    const theFill = await page.evaluate(() => {
      const e = document.body.appendChild(document.createElement('i'));
      e.style.color = 'var(--cat-1)';
      const c = getComputedStyle(e).color;
      e.remove();
      return c;
    });
    check(fill === theFill, `the chart uses the app's colours in ${theme} (first mark ${fill})`);
    await chart.locator('[data-chart-expand]').click();
    check((await page.locator('[data-assistant-viewer] svg .mark').count()) === 90, 'the chart opens larger');
    await page.keyboard.press('Escape');
    await shot(`chart-in-chat-${theme}`);
    clean('chart');

    // ---------------------------------------------------------------- view actions and Undo
    const before = await app.state();
    await ask('Show me the Valysar on the map');
    await turnDone();
    let s = await app.state();
    check(s.view === 'map' && JSON.stringify(s.filter.zones) === '["Valysar"]', `the view action is applied on screen (view ${s.view}, zones ${JSON.stringify(s.filter.zones)})`);
    await shot(`view-action-undo-${theme}`);
    await page.locator('[data-item="view"] [data-undo]').last().click();
    await app.idle();
    s = await app.state();
    check(s.view === before.view && JSON.stringify(s.filter.zones) === JSON.stringify(before.filter.zones), `Undo restores it (view ${s.view}, zones ${JSON.stringify(s.filter.zones)})`);
    check((await page.locator('[data-item="view"]').last().innerText()).includes('undone'), 'the row says it was undone');
    clean('view actions');

    // ---------------------------------------------------------------- the report
    await ask('Write a report on porosity in Valysar');
    await turnDone();
    const rep = page.locator('[data-item="report"]').last();
    check((await rep.count()) === 1, 'a report card');
    await shot(`report-card-${theme}`);
    await rep.locator('[data-report-open]').click();
    const frame = page.locator('[data-report-frame]');
    await frame.waitFor({ timeout: 10_000 });
    const sandbox = await frame.getAttribute('sandbox');
    check(sandbox === '', `Open shows it in <iframe sandbox=""> (no scripts, no same origin): sandbox="${sandbox}"`);
    // read through the attribute: a script of ours run inside the frame would be blocked (as it should be)
    const srcdoc = (await frame.getAttribute('srcdoc')) ?? '';
    check(srcdoc.includes('Drafted by an AI assistant') && !/<script/i.test(srcdoc), 'the frame shows the report (its HTML, no script in it)');
    await page.waitForTimeout(300);
    const refused = app.problems().slice(reported).filter((m) => SANDBOX_BLOCKED.test(m)).length;
    check(refused > 0, `a script cannot run in the report frame (the harness's own init script was refused there: ${refused}x)`);
    await shot(`report-open-${theme}`);
    await page.keyboard.press('Escape');
    if (first) {
      await rep.locator('[data-report-save]').click();
      await rep.locator('[data-report-saved]').waitFor({ timeout: 10_000 });
      const where = await rep.locator('[data-report-saved]').innerText();
      check(where.startsWith(join(home, 'Downloads')) && existsSync(where) && readFileSync(where, 'utf8').includes('Drafted by an AI assistant'), `Save writes the file and shows where (${where})`);
    }
    clean('report');

    // ---------------------------------------------------------------- changes: deny, allow once
    await app.view('modeling');
    await bridge('grid_unload');
    await hook(() => window.__logatlas.refresh(['project', 'grid', 'workflow', 'modelProperties']));
    await app.idle();
    check((await app.state()).grid.name === null, 'set-up: the grid is unloaded');
    await ask('Load the 3D grid');
    await page.waitForSelector('[data-assistant-pending] [data-approval]', { timeout: 20_000 });
    const sentence = await page.locator('[data-assistant-pending] [data-sentence]').innerText();
    check(sentence === 'Load the 3D grid the project declares.', `the approval card shows the sentence ("${sentence}")`);
    check((await count('[data-assistant-pending] [data-decision="session"]')) === 0, 'a change that names a file (sessionAllowed false) has no "for this conversation"');
    const focused = await hook(() => document.activeElement?.closest?.('[data-assistant-pending]') !== null && document.activeElement?.closest?.('[data-assistant-pending]') !== undefined);
    check(!focused, 'nothing in the card has the focus');
    const disabledAtFirst = await hook(() => document.querySelector('[data-assistant-pending] [data-decision="once"]').disabled);
    await page.keyboard.press('Enter');
    await page.waitForTimeout(150);
    check(disabledAtFirst && (await count('[data-assistant-pending] [data-approval]')) === 1, 'Enter does not approve; the buttons ignore clicks for a moment');
    await decide('deny');
    await turnDone();
    check((await app.state()).grid.name === null, 'Deny changes nothing (no grid)');
    check((await page.locator('[data-item="change"]').last().getAttribute('data-decision')) === 'deny', 'the change row says denied');

    await ask('Load the 3D grid');
    await decide('once');
    await turnDone();
    s = await app.state();
    check(s.grid.name !== null, `Allow once loads it, and the shell shows the grid loaded (${s.grid.name})`);

    // model run, "for this conversation", then no card
    await ask('Run porosity modelling for Valysar with range 800 m');
    await page.waitForSelector('[data-assistant-pending] [data-decision="session"]', { timeout: 20_000 });
    check(true, 'a model run offers "Allow for this conversation"');
    await shot(`approval-card-${theme}`);
    await decide('session');
    await turnDone(120_000);
    await page.waitForSelector('[data-model-strip] [data-chain-chip="porosity"]', { timeout: 20_000 }).catch(() => null);
    s = await app.state();
    const chip = await count('[data-model-strip] [data-chain-chip="porosity"]');
    check(s.chain.nodes.some((n) => n.stage === 'porosity') && chip === 1, `after the run the model strip shows the step (${s.chain.nodes.map((n) => n.id).join(', ')})`);
    const asks0 = await count('[data-item="change"]');
    await ask('Run porosity modelling for Valysar with range 900 m');
    await turnDone(120_000);
    const sawCard = await count('[data-assistant-pending] [data-approval]');
    const lastChange = page.locator('[data-item="change"]').last();
    check(sawCard === 0 && (await count('[data-item="change"]')) === asks0 + 1 && (await lastChange.getAttribute('data-decision')) === 'granted', 'the second run asks nothing ("for this conversation")');
    clean('changes');

    // ---------------------------------------------------------------- new conversation
    await page.click('[data-assistant-new]');
    await page.waitForFunction(() => window.__logatlas.assistant().items === 0, null, { timeout: 15_000 });
    check((await count('[data-item]')) === 0 && (await count('[data-start]')) > 0, 'New conversation empties the panel (starting points again)');

    // ---------------------------------------------------------------- the question card
    await ask('#ask Model porosity');
    await page.waitForSelector('[data-assistant-pending] [data-question]', { timeout: 20_000 });
    const choices = await page.locator('[data-assistant-pending] [data-choice]').allInnerTexts();
    check(choices.join(',') === 'Valysar,Therys,Volon', `the question card offers the choices (${choices.join(', ')})`);
    const choice = page.locator('[data-assistant-pending] [data-choice="Volon"]');
    await page.waitForFunction(() => !document.querySelector('[data-assistant-pending] [data-choice="Volon"]')?.disabled);
    await choice.click();
    await page.waitForSelector('[data-assistant-pending] [data-approval]', { timeout: 20_000 });
    const s2 = await page.locator('[data-assistant-pending] [data-sentence]').innerText();
    check(s2.includes('Volon'), 'the answer reached the assistant (the run it asks for is in Volon)');

    // ---------------------------------------------------------------- a pending approval survives closing / scrolling; Stop
    await closePanel();
    check((await hook(() => document.querySelector('.ask')?.classList.contains('waiting'))) === true, 'closed: the button shows that something waits');
    await openPanel();
    check((await count('[data-assistant-pending] [data-approval]')) === 1, 'the approval is still there after closing and reopening the panel');
    await hook(() => (document.querySelector('[data-assistant-log]').scrollTop = 0));
    const inView = await hook(() => {
      const r = document.querySelector('[data-assistant-pending] [data-approval]').getBoundingClientRect();
      return r.top >= 0 && r.bottom <= window.innerHeight;
    });
    check(inView, 'and visible with the conversation scrolled up');
    await page.click('[data-assistant-stop]');
    await turnDone();
    check((await count('[data-assistant-pending] [data-approval]')) === 0 && (await page.locator('[data-item="end"]').last().innerText()) === 'Stopped', 'Stop cancels the turn mid-way (card gone, "Stopped")');
    clean('question, pending, stop');

    // ---------------------------------------------------------------- the model's text never becomes markup
    if (first) {
      await page.click('[data-assistant-new]');
      await page.waitForFunction(() => window.__logatlas.assistant().items === 0);
      // the scripted model cannot be made to write HTML, so the bridge's poll answers are rewritten
      // in the page: the panel's own code path gets a hostile message, tool summary, sent text and chart
      await hook(() => {
        const api = window.pywebview.api;
        const orig = api.call;
        const evil = '<img src=x onerror="window.__pwned=1"><script>window.__pwned=2</script> **bold** [x](javascript:window.__pwned=3)';
        api.call = async (m, p) => {
          const text = await orig(m, p);
          if (m !== 'assistant_poll') return text;
          const env = JSON.parse(text);
          for (const e of env.result?.events ?? []) {
            if (e.type === 'message') e.text = evil + '\n' + e.text;
            if (e.type === 'tool_end') {
              e.summary = evil;
              e.sent = evil;
            }
            if (e.type === 'chart') e.svg = e.svg.replace('<title>', `<script>window.__pwned=4</script><foreignObject><img xmlns="http://www.w3.org/1999/xhtml" src="x" onerror="window.__pwned=5"/></foreignObject><title onclick="window.__pwned=6">`).replace('<svg ', '<svg onload="window.__pwned=7" ');
          }
          return JSON.stringify(env);
        };
      });
      await ask('Plot a histogram of PHIT by zone');
      await turnDone();
      await page.locator('[data-item="reads"]').last().locator('button.row').click();
      await page.locator('[data-item="reads"]').last().locator('summary', { hasText: 'Sent to the model' }).first().click();
      const r = await hook(() => {
        const panel = document.querySelector('[data-assistant-panel]');
        return {
          img: panel.querySelectorAll('img, script, foreignObject, a').length,
          onattrs: [...panel.querySelectorAll('*')].filter((el) => [...el.attributes].some((a) => a.name.startsWith('on'))).length,
          text: panel.innerText.includes('<img src=x onerror="window.__pwned=1"><script>window.__pwned=2</script>'),
          sent: panel.querySelector('[data-sent]')?.textContent.startsWith('<img src=x'),
          pwned: window.__pwned ?? null,
          marks: panel.querySelectorAll('[data-item="chart"] svg .mark').length,
        };
      });
      check(r.img === 0 && r.onattrs === 0 && r.pwned === null, `HTML in the model's text, a tool's summary / sent and a chart creates no element and runs nothing (img/script/a: ${r.img}, on*: ${r.onattrs}, __pwned: ${r.pwned})`);
      check(r.text && r.sent, 'it is shown as the text it is');
      check(r.marks === 90, 'the chart is still drawn without the injected parts');
    }
    clean('simulated');
    await app.close();
    app = null;
  }

  // ================================================================== 2. off
  log('\nassistant off');
  app = await launch({ pythonEnv: { ...CLEAR, ...ENV, LOGATLAS_ASSISTANT: 'off' } });
  page = app.page;
  reported = 0;
  await app.idle();
  await page.keyboard.press('Control+i');
  await page.waitForTimeout(300);
  check((await count('[data-assistant-toggle]')) === 0 && (await count('[data-assistant-panel]')) === 0, '"off": no button, no panel (Ctrl+I does nothing)');
  clean('off');
  await app.close();

  // ================================================================== 3. unavailable
  log('\nassistant unavailable (auto, no authentication)');
  for (const theme of shotsDir ? ['light', 'dark'] : ['light']) {
    // the user's own HOME: what is missing is then what is missing on this machine (nothing is written)
    app = await launch({ theme, pythonEnv: { ...CLEAR, LOGATLAS_ASSISTANT_CONFIG: ENV.LOGATLAS_ASSISTANT_CONFIG, LOGATLAS_ASSISTANT_REPORTS: ENV.LOGATLAS_ASSISTANT_REPORTS, LOGATLAS_ASSISTANT: 'auto' } });
    page = app.page;
    reported = 0;
    await app.openSample('drogon');
    await app.view('map');
    await openPanel();
    const missing = await page.locator('[data-assistant-missing] li').allInnerTexts();
    check(missing.length >= 1 && (await count('[data-assistant-demo]')) === 1, `"unavailable": what is missing (${missing.length}: ${missing.map((m) => m.slice(0, 40)).join(' | ')}) and the demo button`);
    await shot(`unavailable-${theme}`);
    if (theme === 'light') {
      await page.click('[data-assistant-demo]');
      await page.waitForSelector('[data-assistant-input]');
      check((await page.locator('[data-assistant-label]').innerText()) === 'Simulated - no language model', 'the demo button switches to the scripted demo, labelled so');
      await ask('What is the average porosity in Valysar?');
      await turnDone();
      check((await lastAnswer()).includes('(scripted)'), 'and it answers');
    }
    clean('unavailable');
    await app.close();
  }
  app = null;
} catch (e) {
  failures.push(String(e?.stack ?? e));
  log(`  FAIL ${e?.stack ?? e}`);
  if (app) {
    try {
      await app.shot(join(tmp, 'failure.png'));
      log(`  (screenshot ${join(tmp, 'failure.png')})`);
      log(app.problems().join('\n'));
    } catch {
      /* the page is gone */
    }
  }
} finally {
  if (app) await app.close();
  if (!keep && failures.length === 0) rmSync(tmp, { recursive: true, force: true });
  else log(`\nkept ${tmp}`);
}

log(`\n${failures.length ? `FAILED ${failures.length}` : 'all assistant checks passed'} (${((Date.now() - t0) / 1000).toFixed(0)} s)`);
process.exit(failures.length ? 1 : 0);
