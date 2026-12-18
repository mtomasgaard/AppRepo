/**
 * End-to-end harness: the real UI bundle (logatlas/web/index.html, file://) in headless
 * Chromium, wired to `python -m logatlas --stdio` through Playwright - no TCP port.
 *
 *   import { launch } from './harness.mjs';
 *   const app = await launch({ fake: false, width: 1480, height: 940, theme: 'dark' });
 *   await app.openSample('drogon');
 *   await app.view('logs');
 *   await app.shot('/tmp/logs.png');
 *   app.problems();   // console errors, page errors, failed (non-user) API calls
 *   await app.close();
 *
 * Env: LOGATLAS_PYTHON overrides the interpreter (default: .venv/bin/python in this app's folder,
 * else in the repository root above it, where LogAtlas and SimAtlas share one environment).
 */
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { existsSync, readdirSync, readlinkSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createInterface } from 'node:readline';
import { createFakeBridge } from './fakeBridge.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
export const REPO = resolve(HERE, '../..');
export const INDEX = resolve(REPO, 'logatlas/web/index.html');
const PYTHON =
  process.env.LOGATLAS_PYTHON ||
  [resolve(REPO, '.venv/bin/python'), resolve(REPO, '../.venv/bin/python')].find((p) => existsSync(p)) ||
  resolve(REPO, '../.venv/bin/python');

/** Playwright is installed globally; ESM imports ignore NODE_PATH, so resolve it by hand. */
function loadPlaywright() {
  const require = createRequire(import.meta.url);
  const candidates = [
    'playwright',
    ...(process.env.NODE_PATH ?? '').split(':').filter(Boolean).map((p) => resolve(p, 'playwright')),
    '/opt/node22/lib/node_modules/playwright',
    '/usr/local/lib/node_modules/playwright',
    '/usr/lib/node_modules/playwright',
  ];
  for (const c of candidates) {
    try {
      return require(c);
    } catch {
      /* next */
    }
  }
  throw new Error('playwright not found (expected a global install)');
}

// ------------------------------------------------------------------ backends
/** `python -m logatlas --stdio` as a child process; newline-delimited JSON. */
export function startPythonBridge({ python = PYTHON, args = [], env = {} } = {}) {
  // `env` adds to this process's environment; a key set to null is removed from it
  const childEnv = { ...process.env, PYTHONUNBUFFERED: '1', ...env };
  for (const [k, v] of Object.entries(childEnv)) if (v === null || v === undefined) delete childEnv[k];
  const proc = spawn(python, ['-m', 'logatlas', '--stdio', ...args], {
    cwd: REPO,
    stdio: ['pipe', 'pipe', 'pipe'],
    env: childEnv,
  });
  const waiting = new Map();
  let nextId = 1;
  let stderr = '';
  let exited = null;
  proc.stderr.on('data', (d) => {
    stderr += d.toString();
    if (stderr.length > 200_000) stderr = stderr.slice(-100_000);
  });
  proc.on('exit', (code, signal) => {
    exited = { code, signal };
    for (const [, w] of waiting) w.reject(new Error(`python bridge exited (${code ?? signal})\n${stderr.slice(-2000)}`));
    waiting.clear();
  });
  createInterface({ input: proc.stdout }).on('line', (line) => {
    if (!line.trim()) return;
    let id;
    try {
      id = JSON.parse(line).id;
    } catch {
      return;
    }
    const w = waiting.get(id);
    if (w) {
      waiting.delete(id);
      w.resolve(line); // the envelope with "id" spliced in; the client ignores the extra key
    }
  });
  return {
    pid: proc.pid,
    call(method, paramsJson) {
      if (exited) return Promise.reject(new Error('python bridge is not running'));
      const id = nextId++;
      return new Promise((res, rej) => {
        waiting.set(id, { resolve: res, reject: rej });
        proc.stdin.write(JSON.stringify({ id, method, params: paramsJson || '{}' }) + '\n');
      });
    },
    stderr: () => stderr,
    close() {
      if (!exited) proc.stdin.end();
      return new Promise((r) => {
        if (exited) return r();
        const t = setTimeout(() => proc.kill('SIGKILL'), 3000);
        proc.on('exit', () => {
          clearTimeout(t);
          r();
        });
      });
    },
  };
}

/** Does the real backend implement the project endpoints yet? */
export async function realBackendHasProjects() {
  const b = startPythonBridge();
  try {
    const env = JSON.parse(await b.call('api_methods', '{}'));
    return Boolean(env.ok && env.result.app_info && env.result.open_sample);
  } finally {
    await b.close();
  }
}

/**
 * TCP sockets in LISTEN state owned by `pid` (from /proc: the process's socket fds
 * matched against /proc/net/tcp{,6}). The product's headline guarantee: empty.
 */
export function listeningTcpSockets(pid) {
  const inodes = new Set();
  for (const fd of readdirSync(`/proc/${pid}/fd`)) {
    try {
      const m = /^socket:\[(\d+)\]$/.exec(readlinkSync(`/proc/${pid}/fd/${fd}`));
      if (m) inodes.add(m[1]);
    } catch {
      /* fd closed meanwhile */
    }
  }
  const found = [];
  for (const file of ['tcp', 'tcp6']) {
    const path = `/proc/${pid}/net/${file}`;
    if (!existsSync(path)) continue;
    for (const line of readFileSync(path, 'utf8').split('\n').slice(1)) {
      const cols = line.trim().split(/\s+/);
      if (cols.length < 10) continue;
      const [, local, , state] = cols;
      const inode = cols[9];
      if (state === '0A' && inodes.has(inode)) found.push(`${file} ${local} inode ${inode}`);
    }
  }
  return { socketFds: inodes.size, listening: found };
}

// ------------------------------------------------------------------- launch
/**
 * Launch the app. Options:
 *   fake         use tests/e2e/fakeBridge.mjs instead of Python (default false)
 *   width/height viewport in CSS px (default 1480x940)
 *   scale        deviceScaleFactor (default 1; shot.mjs uses 2)
 *   theme        'light' | 'dark' (sets the OS colour-scheme preference; default light)
 *   startupSample  sample id passed as --sample to the backend (opened at startup)
 *   bridgeDelayMs  install the bridge late, like pywebview does (default 0)
 *   noBridge     do not install a bridge at all (tests the "open in a browser" page)
 *   chromiumArgs extra Chromium command-line flags (e.g. ['--disable-gpu'] - tests/e2e/perf.mjs)
 *   pythonArgs   extra arguments for `python -m logatlas --stdio`
 *   pythonEnv    extra environment variables for that process (e.g. { LOGATLAS_ASSISTANT: 'simulated' };
 *                a key set to null is removed)
 */
export async function launch({
  fake = false,
  width = 1480,
  height = 940,
  scale = 1,
  theme = 'light',
  startupSample = null,
  bridgeDelayMs = 0,
  noBridge = false,
  python,
  chromiumArgs = [],
  pythonArgs = [],
  pythonEnv = {},
} = {}) {
  if (!existsSync(INDEX)) throw new Error(`UI bundle missing: ${INDEX} - run \`npm run build\` in frontend/`);
  const backend = noBridge
    ? null
    : fake
      ? createFakeBridge({ startupSample })
      : startPythonBridge({ python, args: [...(startupSample ? ['--sample', startupSample] : []), ...pythonArgs], env: pythonEnv });

  const { chromium } = loadPlaywright();
  const browser = await chromium.launch({ args: chromiumArgs });
  const context = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: scale,
    colorScheme: theme === 'dark' ? 'dark' : 'light',
  });
  const page = await context.newPage();

  const consoleErrors = [];
  const pageErrors = [];
  const failedCalls = [];
  const calls = [];
  page.on('console', (m) => {
    if (m.type() === 'error') consoleErrors.push(m.text());
  });
  page.on('pageerror', (e) => pageErrors.push(String(e?.stack ?? e)));

  if (backend) {
    await page.exposeFunction('__logatlasBridgeCall', async (method, paramsJson) => {
      const t0 = Date.now();
      let text;
      try {
        text = await backend.call(method, paramsJson);
      } catch (e) {
        failedCalls.push({ method, params: paramsJson, kind: 'transport', message: String(e.message ?? e) });
        throw e;
      }
      calls.push({ method, ms: Date.now() - t0 });
      try {
        const env = JSON.parse(text);
        if (!env.ok && env.error?.kind !== 'user') {
          failedCalls.push({ method, params: paramsJson, kind: env.error?.kind, message: env.error?.message, trace: env.error?.trace });
        }
      } catch {
        failedCalls.push({ method, params: paramsJson, kind: 'protocol', message: 'unparseable envelope' });
      }
      return text;
    });
    await page.addInitScript((delay) => {
      const install = () => {
        window.pywebview = window.pywebview || {};
        window.pywebview.api = { call: (m, p) => window.__logatlasBridgeCall(m, p) };
        window.dispatchEvent(new Event('pywebviewready'));
      };
      if (delay > 0) setTimeout(install, delay);
      else if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install);
      else install();
    }, bridgeDelayMs);
  }
  if (theme === 'light' || theme === 'dark') {
    await page.addInitScript((t) => {
      try {
        localStorage.setItem('logatlas.theme', t);
      } catch {
        /* file:// storage may be unavailable */
      }
    }, theme);
  }

  await page.goto(pathToFileURL(INDEX).href);
  if (!noBridge) await page.waitForFunction(() => window.__logatlas?.ready === true, null, { timeout: 30_000 });

  const app = {
    page,
    browser,
    backend,
    calls,
    /** everything that should fail a test */
    problems() {
      return [
        ...consoleErrors.map((m) => `console: ${m}`),
        ...pageErrors.map((m) => `pageerror: ${m}`),
        ...failedCalls.map((c) => `api ${c.method} ${c.kind}: ${c.message}${c.trace ? '\n' + c.trace : ''}`),
      ];
    },
    /** resolves when no API call is in flight and the UI has settled */
    async idle(timeout = 60_000) {
      await page.waitForFunction(() => window.__logatlas.pending() === 0, null, { timeout });
      await page.evaluate(() => window.__logatlas.idle());
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    },
    async openSample(id) {
      const ok = await page.evaluate((s) => window.__logatlas.openSample(s), id);
      if (!ok) {
        const err = await page.evaluate(() => window.__logatlas.state().openError);
        throw new Error(`open_sample(${id}) failed: ${err}`);
      }
      await app.idle();
    },
    async view(id) {
      await page.evaluate((v) => window.__logatlas.setView(v), id);
      await app.idle();
    },
    async theme(t) {
      await page.evaluate((x) => window.__logatlas.setTheme(x), t);
      await app.idle();
    },
    state() {
      return page.evaluate(() => window.__logatlas.state());
    },
    async shot(path, { fullPage = false } = {}) {
      await app.idle();
      let style;
      if (fullPage) {
        // the shell scrolls its content pane, not the page: unroll it for a full capture
        style = await page.addStyleTag({
          content: 'html,body,#app{height:auto!important;overflow:visible!important} .shell{height:auto!important;min-height:100vh} .content{overflow:visible!important}',
        });
        await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
      }
      await page.screenshot({ path, fullPage });
      if (style) await style.evaluate((el) => el.remove());
      return path;
    },
    async close() {
      await browser.close();
      await backend?.close?.();
    },
  };
  return app;
}
