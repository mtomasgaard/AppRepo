/**
 * End-to-end harness: the real UI bundle (dashatlas/web/index.html, file://) in headless Chromium,
 * wired over stdio to an engine through Playwright - no TCP port anywhere.
 *
 *   const app = await launch({ width: 1560, height: 960, theme: 'light', backend: 'python' });
 *   await app.load('field_overview'); await app.shot('/tmp/dash.png'); app.problems(); await app.close();
 *
 * backend: 'python' (python -m dashatlas --stdio) or 'dotnet' (the C# DashAtlas.Stdio host).
 * bridge:  'pywebview' (window.pywebview.api.call) or 'webview2' (a chrome.webview postMessage stand-in).
 * Env: DASHATLAS_PYTHON overrides the interpreter (default <repo>/.venv/bin/python);
 *      DASHATLAS_BACKEND / DASHATLAS_BRIDGE set the defaults; DASHATLAS_DOTNET the dotnet binary.
 */
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { existsSync, readdirSync, readlinkSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createInterface } from 'node:readline';

const HERE = dirname(fileURLToPath(import.meta.url));
export const ROOT = resolve(HERE, '../..'); // dashatlas/
// DASHATLAS_INDEX points at another bundle (e.g. a build being checked before it replaces web/index.html)
export const INDEX = process.env.DASHATLAS_INDEX ? resolve(process.env.DASHATLAS_INDEX) : resolve(ROOT, 'dashatlas/web/index.html');
const PYTHON = process.env.DASHATLAS_PYTHON || resolve(ROOT, '../.venv/bin/python');
const DOTNET = process.env.DASHATLAS_DOTNET || (existsSync('/root/.dotnet/dotnet') ? '/root/.dotnet/dotnet' : 'dotnet');
const STDIO_DLL = resolve(ROOT, 'csharp/DashAtlas.Stdio/bin/Release/net8.0/DashAtlas.Stdio.dll');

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

export function startBridge({ backend = process.env.DASHATLAS_BACKEND || 'python', env = {} } = {}) {
  let cmd, args;
  if (backend === 'dotnet') {
    if (!existsSync(STDIO_DLL)) throw new Error(`C# host missing: ${STDIO_DLL} (dotnet build -c Release dashatlas/csharp)`);
    (cmd = DOTNET), (args = [STDIO_DLL]);
  } else (cmd = PYTHON), (args = ['-m', 'dashatlas', '--stdio']);
  const proc = spawn(cmd, args, { cwd: ROOT, stdio: ['pipe', 'pipe', 'pipe'], env: { ...process.env, PYTHONUNBUFFERED: '1', ...env } });
  const waiting = new Map();
  let nextId = 1;
  let stderr = '';
  let exited = null;
  proc.stderr.on('data', (d) => (stderr = (stderr + d.toString()).slice(-100_000)));
  proc.on('exit', (code, signal) => {
    exited = { code, signal };
    for (const [, w] of waiting) w.reject(new Error(`engine exited (${code ?? signal})\n${stderr.slice(-2000)}`));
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
      if (exited) return Promise.reject(new Error('engine is not running'));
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

export async function launch({ width = 1560, height = 960, scale = 1, theme = 'light', chromiumArgs = [], backend: kind, bridge = process.env.DASHATLAS_BRIDGE || 'pywebview', env = {}, query = '' } = {}) {
  if (!existsSync(INDEX)) throw new Error(`UI bundle missing: ${INDEX} (cd dashatlas/frontend && npm run build)`);
  const backend = startBridge({ backend: kind, env });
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
  await page.exposeFunction('__dashatlasBridgeCall', async (method, paramsJson) => {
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
  if (bridge === 'webview2') {
    // The same message shapes WebView2 uses: page -> host postMessage({id, method, params}); host -> page {id, body}.
    await page.addInitScript(() => {
      const listeners = new Set();
      window.chrome = window.chrome || {};
      window.chrome.webview = {
        postMessage: (msg) => {
          window.__dashatlasBridgeCall(msg.method, msg.params).then((body) => {
            const ev = new MessageEvent('message', { data: { id: msg.id, body } });
            for (const l of listeners) l(ev);
          });
        },
        addEventListener: (t, l) => t === 'message' && listeners.add(l),
        removeEventListener: (t, l) => listeners.delete(l),
      };
    });
  } else {
    await page.addInitScript(() => {
      const install = () => {
        window.pywebview = window.pywebview || {};
        window.pywebview.api = { call: (m, p) => window.__dashatlasBridgeCall(m, p) };
        window.dispatchEvent(new Event('pywebviewready'));
      };
      if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install);
      else install();
    });
  }
  await page.goto(pathToFileURL(INDEX).href + query);
  await page.waitForFunction(() => window.__dashatlas?.ready === true, null, { timeout: 30_000 });
  await page.evaluate((t) => window.__dashatlas.setTheme(t), theme);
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
      await page.waitForFunction(() => window.__dashatlas.pending() === 0, null, { timeout });
      await page.evaluate(() => window.__dashatlas.idle());
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    },
    async run(fn, arg) {
      const r = await page.evaluate(fn, arg);
      await app.idle();
      return r;
    },
    async load(id) {
      await page.evaluate((s) => window.__dashatlas.load(s), id);
      await app.idle();
    },
    async view(id) {
      await page.evaluate((v) => window.__dashatlas.setView(v), id);
      await app.idle();
    },
    state: () => page.evaluate(() => window.__dashatlas.state()),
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
