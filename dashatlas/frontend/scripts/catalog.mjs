// Writes ../dashatlas/plots.json from the TypeScript plot registry (single source of truth).
import { build } from 'vite';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const out = mkdtempSync(join(tmpdir(), 'dashatlas-catalog-'));
try {
  await build({
    root, logLevel: 'warn', configFile: join(root, 'vite.config.ts'), ssr: { noExternal: true },
    build: { ssr: join(root, 'src/catalog.ts'), outDir: out, emptyOutDir: true, rollupOptions: { output: { format: 'es', entryFileNames: 'catalog.mjs' } } },
  });
  const { catalog } = await import(pathToFileURL(join(out, 'catalog.mjs')).href);
  const json = JSON.stringify(catalog(), null, 1);
  const dest = join(root, '..', 'dashatlas', 'plots.json');
  writeFileSync(dest, json + '\n');
  console.log(`plots.json: ${catalog().plots.length} plots -> ${dest}`);
} finally {
  rmSync(out, { recursive: true, force: true });
}
