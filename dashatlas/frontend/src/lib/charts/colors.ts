/**
 * Theme colours (from the CSS custom properties in app.css) and colour maps for grid properties.
 *
 *   const c = chartTheme();          // reactive on app.theme
 *   const lut = colormap('turbo');   // Uint8Array(256 * 3)
 *   defaultColormap('SWAT', false)   // 'water'
 *   runColor(i)                      // categorical colour of the i-th run
 */
import { app } from '$lib/state/app.svelte';

export interface ChartTheme {
  mode: 'light' | 'dark';
  page: string;
  surface: string;
  surface2: string;
  ink: string;
  ink2: string;
  ink3: string;
  grid: string;
  axis: string;
  border: string;
  accent: string;
  cat: string[];
  other: string;
  mark: string;
  divNeg: string;
  divMid: string;
  divPos: string;
  fontFamily: string;
  /** fixed colours per category: column name -> label -> css (dashboard-wide, colour follows the entity) */
  fixed?: Record<string, Record<string, string>>;
  /** a tile's look options that every plot honours: no legend, own axis titles ('' hides one) */
  look?: { legend?: boolean; xTitle?: string; yTitle?: string };
}

const cache = new Map<string, ChartTheme>();

export function chartTheme(): ChartTheme {
  const mode = app.theme;
  const hit = cache.get(mode);
  if (hit) return hit;
  const cs = getComputedStyle(document.documentElement);
  const v = (n: string) => cs.getPropertyValue(n).trim();
  const t: ChartTheme = {
    mode,
    page: v('--page'),
    surface: v('--surface'),
    surface2: v('--surface-2'),
    ink: v('--ink'),
    ink2: v('--ink-2'),
    ink3: v('--ink-3'),
    grid: v('--grid'),
    axis: v('--axis'),
    border: v('--border'),
    accent: v('--accent'),
    cat: Array.from({ length: 8 }, (_, i) => v(`--cat-${i + 1}`)),
    other: v('--cat-other'),
    mark: v('--mark'),
    divNeg: v('--div-neg'),
    divMid: v('--div-mid'),
    divPos: v('--div-pos'),
    fontFamily: v('--font-sans') || 'system-ui, sans-serif',
  };
  if (t.page) cache.set(mode, t);
  return t;
}

/** Drop resolved colours (after the theme attribute changed). */
export function resetTheme(): void {
  cache.clear();
}

// ------------------------------------------------------------ palette themes
/** The eight categorical hues in their base slot order (app.css --cat-1..8). */
export const HUES = ['blue', 'orange', 'aqua', 'yellow', 'magenta', 'green', 'violet', 'red'] as const;

/**
 * Palette themes: slot orders of the same eight hues. Every order here passed the dataviz palette
 * validator in light and dark mode (adjacent pairs: CVD and normal-vision floors), and its first
 * three slots pass all-pairs (scatter, maps). One theme per dashboard - never mixed within one.
 */
export const PALETTES: { id: string; label: string; order: number[] }[] = [
  { id: 'atlas', label: 'Atlas', order: [0, 1, 2, 3, 4, 5, 6, 7] },
  { id: 'ember', label: 'Ember', order: [1, 0, 2, 3, 4, 5, 6, 7] },
  { id: 'forest', label: 'Forest', order: [5, 0, 4, 3, 2, 1, 6, 7] },
  { id: 'lagoon', label: 'Lagoon', order: [2, 1, 0, 3, 4, 5, 6, 7] },
  { id: 'dusk', label: 'Dusk', order: [6, 5, 4, 3, 2, 1, 0, 7] },
  { id: 'bloom', label: 'Bloom', order: [4, 5, 0, 3, 2, 1, 6, 7] },
];

/** A fixed colour value: a hue name (stepped for the mode) or a #hex. */
export function fixedCss(th: ChartTheme, base: string[], v: string): string {
  const k = (HUES as readonly string[]).indexOf(v);
  if (k >= 0) return base[k];
  return /^#[0-9a-f]{6}$/i.test(v) ? v : th.other;
}

const themedCache = new Map<string, ChartTheme>();
/** The theme with a dashboard's palette order and fixed category colours applied. */
export function themed(th: ChartTheme, palette?: string | null, fixed?: Record<string, Record<string, string>> | null): ChartTheme {
  const key = `${th.mode}|${palette ?? ''}|${fixed ? JSON.stringify(fixed) : ''}`;
  const hit = themedCache.get(key);
  if (hit && hit.surface === th.surface) return hit;
  const order = PALETTES.find((p) => p.id === palette)?.order ?? PALETTES[0].order;
  const out: ChartTheme = { ...th, cat: order.map((i) => th.cat[i]) };
  if (fixed && Object.keys(fixed).length) {
    out.fixed = Object.fromEntries(Object.entries(fixed).map(([col, m]) => [col, Object.fromEntries(Object.entries(m).map(([lab, v]) => [lab, fixedCss(th, th.cat, v)]))]));
  }
  if (themedCache.size > 64) themedCache.clear();
  themedCache.set(key, out);
  return out;
}

export function runColor(i: number): string {
  const c = chartTheme().cat;
  return c[i % c.length];
}

// ---------------------------------------------------------------- colour maps
type Poly = number[][]; // 7 coefficient triples, t in [0,1]

const POLY: Record<string, Poly> = {
  viridis: [
    [0.2777273272234177, 0.005407344544966578, 0.3340998053353061],
    [0.1050930431085774, 1.404613529898575, 1.384590162594685],
    [-0.3308618287255563, 0.214847559468213, 0.09509516302823659],
    [-4.634230498983486, -5.799100973351585, -19.33244095627987],
    [6.228269936347081, 14.17993336680509, 56.69055260068105],
    [4.776384997670288, -13.74514537774601, -65.35303263337234],
    [-5.435455855934631, 4.645852612178535, 26.3124352495832],
  ],
  magma: [
    [-0.002136485053939582, -0.000749655052795221, -0.005386127855323933],
    [0.2516605407371642, 0.6775232436837668, 2.494026599312351],
    [8.353717279216625, -3.577719514958484, 0.3144679030132573],
    [-27.66873308576866, 14.26473078096533, -13.64921318813922],
    [52.17613981234068, -27.94360607168351, 12.94416944238394],
    [-50.76852536473588, 29.04658282127291, 4.23415299384598],
    [18.65570506591883, -11.48977351997711, -5.601961508734096],
  ],
};

function turbo(x: number): [number, number, number] {
  const r = 0.13572138 + x * (4.6153926 + x * (-42.66032258 + x * (132.13108234 + x * (-152.94239396 + x * 59.28637943))));
  const g = 0.09140261 + x * (2.19418839 + x * (4.84296658 + x * (-14.18503333 + x * (4.27729857 + x * 2.82956604))));
  const b = 0.1066733 + x * (12.64194608 + x * (-60.58204836 + x * (110.36276771 + x * (-89.90310912 + x * 27.34824973))));
  return [r, g, b];
}

function hex(h: string): [number, number, number] {
  const s = h.replace('#', '');
  return [parseInt(s.slice(0, 2), 16) / 255, parseInt(s.slice(2, 4), 16) / 255, parseInt(s.slice(4, 6), 16) / 255];
}

function ramp(stops: string[]): (t: number) => [number, number, number] {
  const cs = stops.map(hex);
  return (t) => {
    const x = Math.min(0.99999, Math.max(0, t)) * (cs.length - 1);
    const i = Math.floor(x);
    const f = x - i;
    const a = cs[i];
    const b = cs[i + 1];
    return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
  };
}

const RAMPS: Record<string, string[]> = {
  blues: ['#cce3fd', '#9dc8f7', '#6aabf1', '#338ced', '#2370cd', '#1757ac', '#0e3d7e'],
  depth: ['#fff7d6', '#f2c879', '#d98a3d', '#a3502a', '#5e2a2a', '#2b1530'],
  water: ['#eef5fb', '#b9d6ee', '#6aa7d8', '#2f6fb4', '#123d7a'],
  oil: ['#f7f1dc', '#e8cf7a', '#c68a2c', '#8a4d12', '#3e2106'],
  gas: ['#fbeaea', '#f3a6a0', '#e05a4f', '#a8231d', '#5c0a08'],
  diverging: ['#1757ac', '#6a9ad8', '#efefef', '#e0786f', '#c62f30'],
  gray: ['#f2f2f2', '#121212'],
};

export const COLORMAPS = ['blues', 'viridis', 'magma', 'depth', 'water', 'oil', 'gas', 'diverging', 'gray', 'turbo'] as const;
export type ColormapName = (typeof COLORMAPS)[number];

const LUTS = new Map<string, Uint8Array>();

/** 256-entry RGB lookup table. */
export function colormap(name: string): Uint8Array {
  const hit = LUTS.get(name);
  if (hit) return hit;
  const lut = new Uint8Array(256 * 3);
  const poly = POLY[name];
  const f = name === 'turbo' ? turbo : poly ? null : ramp(RAMPS[name] ?? RAMPS.gray);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let c: [number, number, number];
    if (f) c = f(t);
    else {
      c = [0, 0, 0];
      for (let ch = 0; ch < 3; ch++) {
        let acc = 0;
        for (let p = poly!.length - 1; p >= 0; p--) acc = acc * t + poly![p][ch];
        c[ch] = acc;
      }
    }
    for (let ch = 0; ch < 3; ch++) lut[i * 3 + ch] = Math.round(255 * Math.min(1, Math.max(0, c[ch])));
  }
  LUTS.set(name, lut);
  return lut;
}


export function lutCss(lut: Uint8Array, t: number): string {
  const i = Math.min(255, Math.max(0, Math.round(t * 255))) * 3;
  return `rgb(${lut[i]},${lut[i + 1]},${lut[i + 2]})`;
}

/** Categorical colours for integer properties (regions); index by value. */
export function categoricalRgb(v: number): [number, number, number] {
  const c = chartTheme().cat;
  const h = hex(c[((Math.round(v) % c.length) + c.length) % c.length]);
  return [Math.round(h[0] * 255), Math.round(h[1] * 255), Math.round(h[2] * 255)];
}

/** CSS gradient for a colour bar. */
export function gradientCss(name: string, steps = 12): string {
  const lut = colormap(name);
  const parts = Array.from({ length: steps }, (_, i) => `${lutCss(lut, i / (steps - 1))} ${((i / (steps - 1)) * 100).toFixed(1)}%`);
  return `linear-gradient(90deg, ${parts.join(', ')})`;
}
