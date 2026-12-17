/**
 * End-to-end harness: the real UI bundle (simatlas/web/index.html, file://) in headless Chromium,
 * wired to `python -m simatlas --stdio` through Playwright - no TCP port anywhere.
 *
 *   const app = await launch({ width: 1560, height: 960, theme: 'dark' });
 *   await app.openSample('synthetic'); await app.view('map'); await app.shot('/tmp/map.png');
 *   app.problems(); await app.close();
 *
 * Env: SIMATLAS_PYTHON overrides the interpreter (default <repo>/.venv/bin/python).
 */
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { existsSync, readdirSync, readlinkSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createInterface } from 'node:readline';

const HERE = dirname(fileURLToPath(import.meta.url));
export const ROOT = resolve(HERE, '../..'); // simatlas/
export const INDEX = resolve(ROOT, 'simatlas/web/index.html');
const PYTHON = process.env.SIMATLAS_PYTHON || resolve(ROOT, '../.venv/bin/python');

function loadPlaywright() {
  const require = createRequire(import.meta.url);
  for (const c of ['playwright', ...(process.env.NODE_PATH ?? '').split(':').filter(Boolean).map((p) => resolve(p, 'playwright')),
    '/opt/node22/lib/node_modules/playwright', '/usr/local/lib/node_modules/playwright', '/usr/lib/node_modules/playwright']) {
    try {
      return require(c);
    } catch {
      /* next */
    }
  }
  throw new Error('playwright not found');
}

export function startPythonBridge({ python = PYTHON, args = [] } = {}) {
  const proc = spawn(python, ['-m', 'simatlas', '--stdio', ...args], { cwd: ROOT, stdio: ['pipe', 'pipe', 'pipe'], env: { ...process.env, PYTHONUNBUFFERED: '1' } });
  const waiting = new Map();
  let nextId = 1;
  let stderr = '';
  let exited = null;
  proc.stderr.on('data', (d) => (stderr = (stderr + d.toString()).slice(-100_000)));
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
    if (w) waiting.delete(id), w.resolve(line);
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
        proc.on('exit', () => (clearTimeout(t), r()));
      });
    },
  };
}

/** TCP sockets in LISTEN state owned by pid (the no-port guarantee: must be empty). */
export function listeningTcpSockets(pid) {
  const inodes = new Set();
  for (const fd of readdirSync(`/proc/${pid}/fd`)) {
    try {
      const m = /^socket:\[(\d+)\]$/.exec(readlinkSync(`/proc/${pid}/fd/${fd}`));
      if (m) inodes.add(m[1]);
    } catch {
      /* closed */
    }
  }
  const found = [];
  for (const file of ['tcp', 'tcp6']) {
    const path = `/proc/${pid}/net/${file}`;
    if (!existsSync(path)) continue;
    for (const line of readFileSync(path, 'utf8').split('\n').slice(1)) {
      const cols = line.trim().split(/\s+/);
      if (cols.length >= 10 && cols[3] === '0A' && inodes.has(cols[9])) found.push(`${file} ${cols[1]}`);
    }
  }
  return found;
}

export async function launch({ width = 1560, height = 960, scale = 1, theme = 'dark', chromiumArgs = [] } = {}) {
  if (!existsSync(INDEX)) throw new Error(`UI bundle missing: ${INDEX} (cd simatlas/frontend && npm run build)`);
  const backend = startPythonBridge();
  const { chromium } = loadPlaywright();
  const browser = await chromium.launch({ args: chromiumArgs });
  const context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: scale, colorScheme: theme });
  const page = await context.newPage();
  const consoleErrors = [];
  const pageErrors = [];
  const failedCalls = [];
  const calls = [];
  page.on('console', (m) => m.type() === 'error' && consoleErrors.push(m.text()));
  page.on('pageerror', (e) => pageErrors.push(String(e?.stack ?? e)));
  await page.exposeFunction('__simatlasBridgeCall', async (method, paramsJson) => {
    const t0 = Date.now();
    const text = await backend.call(method, paramsJson);
    calls.push({ method, ms: Date.now() - t0, bytes: text.length });
    try {
      const env = JSON.parse(text);
      if (!env.ok && env.error?.kind !== 'user') failedCalls.push({ method, params: paramsJson, message: env.error?.message, trace: env.error?.trace });
    } catch {
      failedCalls.push({ method, message: 'unparseable envelope' });
    }
    return text;
  });
  await page.addInitScript(() => {
    const install = () => {
      window.pywebview = window.pywebview || {};
      window.pywebview.api = { call: (m, p) => window.__simatlasBridgeCall(m, p) };
      window.dispatchEvent(new Event('pywebviewready'));
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install);
    else install();
  });
  await page.goto(pathToFileURL(INDEX).href);
  await page.waitForFunction(() => window.__simatlas?.ready === true, null, { timeout: 30_000 });
  await page.evaluate((t) => window.__simatlas.setTheme(t), theme);
  const app = {
    page,
    backend,
    calls,
    problems: () => [
      ...consoleErrors.map((m) => `console: ${m}`),
      ...pageErrors.map((m) => `pageerror: ${m}`),
      ...failedCalls.map((c) => `api ${c.method}: ${c.message}${c.trace ? '\n' + c.trace : ''}`),
    ],
    async idle(timeout = 120_000) {
      await page.waitForFunction(() => window.__simatlas.pending() === 0, null, { timeout });
      await page.evaluate(() => window.__simatlas.idle());
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    },
    async openSample(id) {
      await page.evaluate((s) => window.__simatlas.openSample(s), id);
      await app.idle();
    },
    async openProject(p) {
      await page.evaluate((s) => window.__simatlas.openProject(s), p);
      await app.idle();
    },
    async view(id) {
      await page.evaluate((v) => window.__simatlas.setView(v), id);
      await app.idle();
    },
    async set(patch) {
      await page.evaluate((p) => window.__simatlas.set(p), patch);
      await app.idle();
    },
    async shot(path) {
      await app.idle();
      await page.screenshot({ path });
      return path;
    },
    async close() {
      await browser.close();
      await backend.close();
    },
  };
  return app;
}
