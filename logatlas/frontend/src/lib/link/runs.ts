/**
 * Measured-depth runs: how the marked samples of a well travel from the engine
 * (`marking_intervals`: flat [start0, end0, start1, end1, ...], ascending, never overlapping).
 * Every display tests its own samples or splits its own path against them.
 */

/** Index of the run containing `md`, or -1. */
export function runAt(runs: ArrayLike<number> | null | undefined, md: number): number {
  if (!runs || runs.length < 2) return -1;
  let lo = 0;
  let hi = runs.length / 2 - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (md < runs[2 * mid]) hi = mid - 1;
    else if (md > runs[2 * mid + 1]) lo = mid + 1;
    else return mid;
  }
  return -1;
}

export function inRuns(runs: ArrayLike<number> | null | undefined, md: number): boolean {
  return runAt(runs, md) >= 0;
}

/**
 * Per row of `md` (any order): 1 when the sample lies in a run. Runs end halfway between
 * samples, so float32 depths of actual samples (decimated log rows, crossplot points) test
 * exactly.
 */
export function maskByRuns(md: ArrayLike<number>, runs: ArrayLike<number> | null | undefined): Uint8Array {
  const out = new Uint8Array(md.length);
  if (!runs || runs.length < 2) return out;
  for (let i = 0; i < md.length; i++) if (runAt(runs, md[i]) >= 0) out[i] = 1;
  return out;
}

/** Runs separated by less than `gap` metres merged into one (for displays that cannot show finer detail). */
export function mergeRuns(runs: ArrayLike<number> | null | undefined, gap: number): Float64Array {
  if (!runs || runs.length < 2) return new Float64Array(0);
  const out: number[] = [runs[0], runs[1]];
  for (let i = 2; i < runs.length; i += 2) {
    if (runs[i] - out[out.length - 1] < gap || runs[i] <= out[out.length - 1]) out[out.length - 1] = Math.max(out[out.length - 1], runs[i + 1]);
    else out.push(runs[i], runs[i + 1]);
  }
  return Float64Array.from(out);
}

/**
 * Runs widened (about their middle) to at least `minLength` metres, then merged where they
 * now touch - so a single marked sample still has a length a 3D tube or a thick line can show.
 */
export function padRuns(runs: ArrayLike<number> | null | undefined, minLength: number): Float64Array {
  if (!runs || runs.length < 2) return new Float64Array(0);
  const padded = new Float64Array(runs.length);
  for (let i = 0; i < runs.length; i += 2) {
    const short = minLength - (runs[i + 1] - runs[i]);
    padded[i] = short > 0 ? runs[i] - short / 2 : runs[i];
    padded[i + 1] = short > 0 ? runs[i + 1] + short / 2 : runs[i + 1];
  }
  return mergeRuns(padded, 0);
}

/**
 * Split the measured-depth segment [m0, m1] by runs: consecutive [a, b, inside] pieces that
 * cover the segment (b > a).
 */
export function splitByRuns(m0: number, m1: number, runs: ArrayLike<number> | null | undefined): [number, number, boolean][] {
  if (!(m1 > m0)) return [];
  if (!runs || runs.length < 2) return [[m0, m1, false]];
  const out: [number, number, boolean][] = [];
  let cur = m0;
  // first run that ends after m0
  let lo = 0;
  let hi = runs.length / 2;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (runs[2 * mid + 1] <= m0) lo = mid + 1;
    else hi = mid;
  }
  for (let k = lo; k < runs.length / 2 && runs[2 * k] < m1; k++) {
    const a = Math.max(m0, runs[2 * k]);
    const b = Math.min(m1, runs[2 * k + 1]);
    if (b <= a) continue;
    if (a > cur) out.push([cur, a, false]);
    out.push([a, b, true]);
    cur = b;
  }
  if (cur < m1) out.push([cur, m1, false]);
  return out;
}

/** Summed length of the runs, metres. */
export function runsLength(runs: ArrayLike<number> | null | undefined): number {
  let s = 0;
  if (runs) for (let i = 0; i < runs.length; i += 2) s += runs[i + 1] - runs[i];
  return s;
}
