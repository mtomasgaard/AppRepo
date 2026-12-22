/**
 * Theme colours (from the CSS custom properties in app.css) and colour maps for grid properties.
 *
 *   const c = chartTheme();          // reactive on app.theme
 *   const lut = colormap('turbo');   // Uint8Array(256 * 3)
 *   defaultColormap('SWAT', false)   // 'water'
 *   runColor(i)                      // categorical colour of the i-th run
 */
import { app } from '$lib/state/app.svelte';
import type { Column } from '$lib/data/types';

/**
 * A reference line or band on one axis: a value, a date (time axes), a statistic of the axis's
 * column (mean, median, min, max, p10 / p50 / p90: P10 is the high case, as on S-curves), or a
 * [from, to] band of those.
 */
export interface RefSpec {
  x?: number | string | (number | string)[];
  y?: number | string | (number | string)[];
  label?: string;
  color?: string;
}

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
  /** domain colours on (fluids, lithology, well type by meaning; the dashboard's "Domain colours" switch) */
  semantic?: boolean;
  /**
   * a tile's look options that every plot honours: no legend, own axis titles ('' hides one),
   * highlight (category labels brought forward, lower case; the rest go grey) and reference
   * lines / bands (frame() draws them)
   */
  look?: { legend?: boolean; xTitle?: string; yTitle?: string; highlight?: string[]; refs?: RefSpec[] };
  /** columns and rows that stat references (mean, P50...) are taken from: the tile's bound columns, matched by axis title */
  refData?: { cols: Column[]; rows: Int32Array };
  /** trellis panels: frame() hands its category legend here instead of drawing it (one shared legend) */
  legendSink?: (items: { label: string; color: string; kind?: 'dot' | 'line' | 'box' | 'dash' }[]) => void;
}

const cache = new Map<string, ChartTheme>();

export function chartTheme(): ChartTheme {
  const mode = app.theme;
  const key = `${mode}|${app.tint}`; // both reactive: charts redraw on a theme or tint change
  const hit = cache.get(key);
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
  if (t.page) cache.set(key, t);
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
/**
 * Palette themes, one per dashboard (never mixed within one). A palette either has hues of its own
 * (light and dark steps, listed by hue name in HUES order, plus the slot order they are taken in)
 * or re-orders the base hues of app.css. Each brings a neutral tint (page, ink, grid) that suits it.
 * Every palette here passed the dataviz palette validator in light and dark mode (adjacent pairs:
 * CVD and normal-vision floors, lightness band, chroma floor), and its first three slots pass
 * all-pairs (scatter, maps). Jewel's slots 7-8 sit in the 6-8 CVD band: legal because a legend
 * always shows at eight series.
 */
export interface Palette {
  id: string;
  label: string;
  /** slot order: indices into the hue list (HUES order) */
  order: number[];
  /** own hues by HUES name order; absent = the base hues of app.css */
  hues?: { light: string[]; dark: string[] };
  tint: 'warm' | 'cool' | 'neutral';
}

export const PALETTES: Palette[] = [
  {
    id: 'basin', label: 'Basin', tint: 'warm', order: [2, 1, 6, 5, 4, 3, 0, 7],
    // sky, amber, petrol, ochre, berry, moss, indigo, brick
    hues: {
      light: ['#2d8fd9', '#e2762a', '#08799b', '#c79a00', '#c2478f', '#4c9a2a', '#6a4bd4', '#c0412f'],
      dark: ['#4a9ee4', '#dc7330', '#1a96bb', '#c09210', '#d95c9f', '#55a832', '#8a76ea', '#df5e4c'],
    },
  },
  {
    id: 'jewel', label: 'Jewel', tint: 'cool', order: [0, 1, 2, 6, 5, 4, 3, 7],
    // cobalt, tangerine, jade, gold, magenta, olive, violet, red
    hues: {
      light: ['#2753c9', '#e06c1f', '#0a9488', '#d39a00', '#b93a8f', '#7d9b00', '#7a4fd6', '#d23b3b'],
      dark: ['#4f7ff0', '#dc7330', '#14ad9f', '#c09210', '#dc5fb0', '#86a414', '#9a7cf0', '#f26472'],
    },
  },
  { id: 'atlas', label: 'Atlas', tint: 'neutral', order: [0, 1, 2, 3, 4, 5, 6, 7] },
  { id: 'ember', label: 'Ember', tint: 'neutral', order: [1, 0, 2, 3, 4, 5, 6, 7] },
  { id: 'forest', label: 'Forest', tint: 'neutral', order: [5, 0, 4, 3, 2, 1, 6, 7] },
  { id: 'lagoon', label: 'Lagoon', tint: 'neutral', order: [2, 1, 0, 3, 4, 5, 6, 7] },
  { id: 'dusk', label: 'Dusk', tint: 'neutral', order: [6, 5, 4, 3, 2, 1, 0, 7] },
  { id: 'bloom', label: 'Bloom', tint: 'neutral', order: [4, 5, 0, 3, 2, 1, 6, 7] },
];
/** the palette of a dashboard that names none */
export const DEFAULT_PALETTE = 'basin';

export function paletteOf(id?: string | null): Palette {
  return PALETTES.find((p) => p.id === (id || DEFAULT_PALETTE)) ?? PALETTES[0];
}

/** a palette's hues in HUES order for the theme's mode (what hue names in fixed colours mean) */
export function paletteHues(th: ChartTheme, id?: string | null): string[] {
  const p = paletteOf(id);
  return p.hues ? p.hues[th.mode] : th.cat;
}

/** Set the page's neutral tint for a palette (before charts read the custom properties). */
export function applyTint(id?: string | null): void {
  if (typeof document === 'undefined') return;
  const tint = paletteOf(id).tint;
  if (document.documentElement.dataset.tint === tint && app.tint === tint) return;
  document.documentElement.dataset.tint = tint; // before charts read the custom properties
  cache.clear();
  app.tint = tint;
}

/** A fixed colour value: a hue name (stepped for the mode) or a #hex. */
export function fixedCss(th: ChartTheme, base: string[], v: string): string {
  const k = (HUES as readonly string[]).indexOf(v);
  if (k >= 0) return base[k];
  return /^#[0-9a-f]{6}$/i.test(v) ? v : th.other;
}

const themedCache = new Map<string, ChartTheme>();
/** The theme with a dashboard's palette order and fixed category colours applied. */
export function themed(th: ChartTheme, palette?: string | null, fixed?: Record<string, Record<string, string>> | null, semantic = true): ChartTheme {
  const key = `${th.mode}|${th.page}|${th.ink}|${palette ?? ''}|${semantic ? 1 : 0}|${fixed ? JSON.stringify(fixed) : ''}`;
  const hit = themedCache.get(key);
  if (hit && hit.surface === th.surface) return hit;
  const hues = paletteHues(th, palette);
  const out: ChartTheme = { ...th, cat: paletteOf(palette).order.map((i) => hues[i]), semantic };
  if (fixed && Object.keys(fixed).length) {
    out.fixed = Object.fromEntries(Object.entries(fixed).map(([col, m]) => [col, Object.fromEntries(Object.entries(m).map(([lab, v]) => [lab, fixedCss(th, hues, v)]))]));
  }
  if (themedCache.size > 64) themedCache.clear();
  themedCache.set(key, out);
  return out;
}

// ------------------------------------------------------------ domain colours
/*
 * Colours subsurface people read by meaning, applied when a column's labels are all of one kind
 * (dashboard switch "Domain colours", on by default; fixed category colours still win):
 *   fluids and well type  gas red, oil green, water blue (also producer / injector)
 *   lithology             sand yellows, shale grey-greens, limestone blue, dolomite purple, ...
 * Gas and oil are separated by lightness (bright red vs dark green): the trio passed the palette
 * validator all-pairs for CVD in light and dark mode. Lithology follows the geological convention
 * (legend always shown), so several sands are shades of yellow rather than separate hues.
 */
const FLUID: Record<string, [string, string]> = {
  gas: ['#f0614f', '#ec7260'],
  oil: ['#1f6b2a', '#277a2e'],
  water: ['#2a6fd6', '#4b8bee'],
  injection: ['#5aa9e6', '#6fb8ec'],
  condensate: ['#e2762a', '#dc7330'],
  neutral: ['#8a8f96', '#7d838b'],
};

const toks = (s: string) => s.toLowerCase().split(/[^a-z0-9&]+/).filter(Boolean);

/** the fluid (or well type) a label or column name means, if any */
export function fluidOf(s: string): string | null {
  const t = toks(s);
  const has = (...w: string[]) => w.some((x) => t.includes(x));
  if (t.some((x) => x.startsWith('inject') || x === 'inj' || x === 'wi' || x === 'gi')) return has('gas', 'gi') ? 'gas' : 'injection';
  if (has('condensate', 'cond')) return 'condensate';
  if (has('gas', 'gor', 'sg', 'sgas', 'giip')) return 'gas';
  if (has('oil', 'so', 'soil', 'stoiip', 'producer', 'production')) return 'oil';
  if (has('water', 'wat', 'wct', 'wor', 'sw', 'swat', 'aquifer')) return 'water';
  if (has('unknown', 'other', 'na', 'none', 'p&a', 'dry') || t.some((x) => /^(explor|apprais|observ|abandon|suspend)/.test(x))) return 'neutral';
  return null;
}

type Family = { re: RegExp; shades: [string, string][] };
const LITHO: [string, Family][] = [
  ['hetero', { re: /hetero|interbed|shaly sand|sandy shale|thin.?bed/, shades: [['#9a9a3e', '#a8a84a'], ['#b0a868', '#bdb574']] }],
  ['sand', { re: /sand|sst|shoreface|channel|beach|\bbar\b|turbid|fluvial|delta|dune|eolian/, shades: [['#e0a800', '#d9a412'], ['#c98a12', '#c98d1e'], ['#ecc94b', '#e2c252'], ['#b9a25a', '#b3a062']] }],
  ['silt', { re: /silt/, shades: [['#a8a060', '#b0a86a']] }],
  ['shale', { re: /shale|mud|clay/, shades: [['#6f7f6a', '#86a08a'], ['#5b6770', '#66819a'], ['#93a08a', '#c0cab6'], ['#4b5548', '#5f6b5a']] }],
  ['chalk', { re: /chalk/, shades: [['#8fbbe6', '#8fbbe6']] }],
  ['lime', { re: /lime|carbonate|grainstone|packstone|wackestone|boundstone|reef/, shades: [['#3f86d0', '#5b9be0'], ['#6aa3dc', '#7cb1e6']] }],
  ['dolo', { re: /dolo/, shades: [['#9a58c4', '#a874d0']] }],
  ['marl', { re: /marl/, shades: [['#79a7b8', '#86b2c2']] }],
  ['cement', { re: /cement|tight|calcite/, shades: [['#4f9cb5', '#62aac2']] }],
  ['coal', { re: /coal|lignite/, shades: [['#2b2a28', '#8a5638']] }],
  ['anhydrite', { re: /anhyd|gypsum/, shades: [['#e384ad', '#e48fb4']] }],
  ['salt', { re: /salt|halite/, shades: [['#b39ae0', '#b9a3e3']] }],
  ['congl', { re: /congl|breccia|gravel/, shades: [['#d27a36', '#d68545']] }],
  ['volcanic', { re: /volcan|basalt|tuff|igneous/, shades: [['#8e3b3b', '#b05a5a']] }],
  ['basement', { re: /basement|granite|metamorph/, shades: [['#c46b6b', '#cc7a7a']] }],
];
const LITHO_COLUMN = /facies|litho|(^|_)lith(_|$)|rock.?type|(^|_)rt(_|$)/i;
const NEUTRAL_LABEL = /^(unknown|other|n\/?a|none|undefined|-)$/i;

const domCache = new Map<string, Record<string, string> | null>();

/**
 * Domain colours for a category column: label -> css, or null when its labels are not all of one
 * kind (then the palette applies). Fluids and well type for any column; lithology only for columns
 * named like facies / lithology / rock type (zone names such as "Sand A" keep the palette).
 */
export function domainColors(th: ChartTheme, column: string, labels: string[]): Record<string, string> | null {
  if (!th.semantic || labels.length < 2) return null;
  const key = `${th.mode}|${column}|${labels.join('\u0001')}`;
  if (domCache.has(key)) return domCache.get(key)!;
  const m = th.mode === 'dark' ? 1 : 0;
  let out: Record<string, string> | null = null;
  const fl = labels.map(fluidOf);
  if (fl.every(Boolean) && fl.filter((f) => f !== 'neutral').length >= 1 && new Set(fl).size >= 2) {
    out = Object.fromEntries(labels.map((l, i) => [l, FLUID[fl[i]!][m]]));
  } else if (LITHO_COLUMN.test(column)) {
    const used = new Map<string, number>();
    const res: Record<string, string> = {};
    let ok = true;
    for (const l of labels) {
      if (NEUTRAL_LABEL.test(l.trim())) {
        res[l] = FLUID.neutral[m];
        continue;
      }
      const fam = LITHO.find(([, f]) => f.re.test(l.toLowerCase()));
      if (!fam) {
        ok = false;
        break;
      }
      const k = used.get(fam[0]) ?? 0;
      if (k >= fam[1].shades.length) {
        ok = false;
        break;
      }
      used.set(fam[0], k + 1);
      res[l] = fam[1].shades[k][m];
    }
    if (ok) out = res;
  }
  if (domCache.size > 256) domCache.clear();
  domCache.set(key, out);
  return out;
}

/** a fluid's domain colour (gas, oil, water, injection, condensate, neutral) in the theme's mode */
export function fluidColor(th: ChartTheme, fluid: string): string {
  const f = FLUID[fluid] ?? FLUID.neutral;
  return f[th.mode === 'dark' ? 1 : 0];
}

/** domain colours for numeric series named by fluid (oil_rate, gas_rate, water_rate...): null unless every one maps to a different fluid */
export function fluidSeriesColors(th: ChartTheme, names: string[]): string[] | null {
  if (!th.semantic || names.length < 2) return null;
  const fl = names.map(fluidOf);
  if (!fl.every((f) => f && f !== 'neutral') || new Set(fl).size !== fl.length) return null;
  const m = th.mode === 'dark' ? 1 : 0;
  return fl.map((f) => FLUID[f!][m]);
}

// ------------------------------------------------------------ log curves
/*
 * Composite-log curve colours by convention (light, dark). Curves that share a track are told apart by
 * colour AND dash: resistivity deep red solid, medium blue dashed, shallow orange dotted (the trio passed
 * the palette validator in both modes); density red solid with neutron blue dashed.
 */
const CURVE: Record<string, [string, string]> = {
  gr: ['#2f6b3a', '#7fbf8a'],
  sp: ['#5f646b', '#a3a8ae'],
  cal: ['#8a6d3b', '#c2a26a'],
  resD: ['#c0392b', '#ef6b5b'],
  resM: ['#2c6fbb', '#5b9be8'],
  resS: ['#b8701a', '#d4882e'],
  den: ['#c0392b', '#ef6b5b'],
  neu: ['#2c6fbb', '#5b9be8'],
  pef: ['#8e44ad', '#b583d0'],
  dt: ['#7d4fb3', '#a885d6'],
  vsh: ['#56634f', '#a3ad99'],
  phi: ['#1f7a8c', '#5cc0d0'],
  sw: ['#2a6fd6', '#4b8bee'],
  perm: ['#a8457f', '#d888b8'],
  // pressure gradients (PPFG plots): pore pressure red, fracture gradient blue, mud weight orange (the validated
  // resistivity trio), overburden near-ink, hydrostatic grey
  pp: ['#c0392b', '#ef6b5b'],
  fg: ['#2c6fbb', '#5b9be8'],
  mw: ['#b8701a', '#d4882e'],
  ob: ['#3d4148', '#c9ccd1'],
  hyd: ['#7a8088', '#8f959c'],
};
export function curveColor(th: ChartTheme, key: string): string | null {
  const c = CURVE[key];
  return c ? c[th.mode === 'dark' ? 1 : 0] : null;
}

/** a lithology's first shade (sand, shale, lime, ...) in the theme's mode, for log fills; null with domain colours off */
export function lithoColor(th: ChartTheme, family: string): string | null {
  if (!th.semantic) return null;
  const f = LITHO.find(([k]) => k === family);
  return f ? f[1].shades[0][th.mode === 'dark' ? 1 : 0] : null;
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

/**
 * The colour map a property is usually shown in, from its column name: depth and structure maps in
 * the depth ramp, porosity and net-to-gross in viridis, water saturation and water cut in the water
 * ramp, oil (saturation, pay, volumes) in the oil ramp, gas in the gas ramp, permeability, pressure
 * and temperature in magma. Null when the name says nothing (the plot's own default applies).
 */
export function autoColormap(name: string): ColormapName | null {
  const t = name.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  const has = (...w: string[]) => w.some((x) => t.includes(x));
  if (has('tvd', 'tvdss', 'md', 'depth', 'top', 'base', 'z', 'elevation', 'elev', 'structure', 'twt')) return 'depth';
  if (has('sw', 'swat', 'swe', 'water', 'wct', 'bvw', 'wor')) return 'water';
  if (has('sg', 'sgas', 'gas', 'giip', 'gor')) return 'gas';
  if (has('oil', 'so', 'soil', 'stoiip', 'pay', 'hcpv')) return 'oil';
  if (has('phi', 'phie', 'phit', 'poro', 'porosity', 'ntg') || t.some((x) => x.startsWith('poro'))) return 'viridis';
  if (has('perm', 'permx', 'permy', 'permz', 'kh', 'k', 'klogh', 'pressure', 'bhp', 'whp', 'pres', 'fpr', 'temp', 'temperature')) return 'magma';
  return null;
}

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
