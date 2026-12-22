/**
 * Colour helpers - the ONLY place chart code should get colours from.
 *
 * All values come from the CSS custom properties in src/app.css (the Basin palette,
 * shared with SimAtlas and DashAtlas) and are resolved for the current theme. Every function here
 * reads `ui.theme`, so calling it inside a template, `$derived` or `$effect`
 * re-runs your code when the theme flips.
 *
 *   const c = chartTheme();             // { surface, ink, ink2, grid, axis, cat[8], other, ... }
 *   zoneColor('Hugin Fm.')              // stable zone colour (gray when not a focus zone)
 *   curveColor('PHIT')                  // per curve family, composite-log conventions (GR green, density red, ...)
 *   codeColor('FACIES', 3)              // lithology colours by name (sand yellow, shale grey-green, coal black)
 *   const phi = propertyScale('PHIT');  // colour map a property is usually shown in (porosity viridis, Sw water, ...)
 *   const seq = sequential();           // (t in [0,1]) -> css colour, one hue: counts, densities, probabilities
 *   const div = diverging();            // (t in [0,1]) -> blue / gray(0.5) / red
 *   labelInk('#08799b')                 // '#ffffff' | '#0b0b0b' for text on that fill
 */
import { color as d3color, lab } from 'd3-color';
import { interpolateLab, piecewise } from 'd3-interpolate';
import type { CurveInfo } from '$lib/api/types';
import { project } from '$lib/state/project.svelte';
import { filter } from '$lib/state/filter.svelte';
import { ui } from '$lib/state/ui.svelte';

export const MAX_CATEGORICAL = 8;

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
  /** the 8 categorical slots in their fixed order */
  cat: string[];
  /** neutral gray for "other" / non-focus entities */
  other: string;
  /** emphasis colour for the highlighted well */
  highlight: string;
  /** the marking colour: brush shapes, casings, bands, flags - never a data colour */
  mark: string;
  /** fluid colours by meaning: oil green, water blue, gas red */
  fluid: { oil: string; water: string; gas: string };
  /** sequential steps 100..700 (13 steps, light -> dark) */
  seqSteps: string[];
  divNeg: string;
  divMid: string;
  divPos: string;
  status: { good: string; warning: string; serious: string; critical: string };
  fontFamily: string;
}

const SEQ_KEYS = ['100', '150', '200', '250', '300', '350', '400', '450', '500', '550', '600', '650', '700'];
const cache = new Map<string, ChartTheme>();

/** Resolved theme colours (reactive on `ui.theme`). */
export function chartTheme(): ChartTheme {
  const mode = ui.theme;
  const hit = cache.get(mode);
  if (hit) return hit;
  const cs = getComputedStyle(document.documentElement);
  const v = (name: string) => cs.getPropertyValue(name).trim();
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
    cat: Array.from({ length: MAX_CATEGORICAL }, (_, i) => v(`--cat-${i + 1}`)),
    other: v('--cat-other'),
    highlight: v('--ink'),
    mark: v('--mark'),
    fluid: { oil: v('--fl-oil'), water: v('--fl-water'), gas: v('--fl-gas') },
    seqSteps: SEQ_KEYS.map((k) => v(`--seq-${k}`)),
    divNeg: v('--div-neg'),
    divMid: v('--div-mid'),
    divPos: v('--div-pos'),
    status: {
      good: v('--status-good'),
      warning: v('--status-warning'),
      serious: v('--status-serious'),
      critical: v('--status-critical'),
    },
    fontFamily: v('--font-sans'),
  };
  if (t.surface) cache.set(mode, t); // don't cache before the stylesheet is applied
  return t;
}

/** Categorical slot `i` (0-based); anything past slot 8 folds to the neutral "other". */
export function categorical(i: number): string {
  const t = chartTheme();
  return i >= 0 && i < MAX_CATEGORICAL ? t.cat[i] : t.other;
}

// ------------------------------------------------------------------ zones
/**
 * Slots the zones take. Ochre (slot 6) is left out while there are 7 zones or fewer: it is next to
 * the sand yellow of the log tracks and facies, and a zone must not read as sand. Both orders pass
 * the palette checks in both themes; eight zones need the full validated order.
 */
const ZONE_SLOTS = [0, 1, 2, 3, 4, 6, 7];
const zoneSlots = (n: number): number[] =>
  n > ZONE_SLOTS.length ? Array.from({ length: Math.min(n, MAX_CATEGORICAL) }, (_, i) => i) : ZONE_SLOTS.slice(0, n);

/**
 * Zones that own a categorical slot, in stratigraphic order:
 *  1. the project's focusZones, else
 *  2. every zone when the project has <= 8, else
 *  3. the zones selected in the global filter (first 7 in stratigraphic order).
 * All other zones are neutral gray. Slots follow stratigraphic order, so a zone
 * keeps its colour while the user toggles others.
 */
export function colouredZones(): string[] {
  const s = project.summary;
  if (!s) return [];
  const strat = s.zones.map((z) => z.name);
  if (s.focusZones.length) return strat.filter((z) => s.focusZones.includes(z)).slice(0, MAX_CATEGORICAL);
  if (strat.length <= MAX_CATEGORICAL) return strat;
  return filter.activeZones.slice(0, ZONE_SLOTS.length);
}

/** Colour of a zone, identical in every view; gray for zones without a slot. */
export function zoneColor(name: string | null | undefined): string {
  if (!name) return chartTheme().other;
  const zones = colouredZones();
  const i = zones.indexOf(name);
  return i < 0 ? chartTheme().other : categorical(zoneSlots(zones.length)[i]);
}

/** Zone colour by integer code (the `ZONE` column / `zone` Int16Array; -1 = none). */
export function zoneColorByCode(code: number): string {
  const z = project.summary?.zones.find((zz) => zz.code === code);
  return zoneColor(z?.name);
}

// ----------------------------------------------------------------- curves
/**
 * Curve family -> colour (light, dark) by composite-log convention, the same as DashAtlas: GR green,
 * density red with neutron blue, resistivity red, sonic purple, Sw water blue, permeability magenta.
 * Porosity is a near-ink line: its meaning is in the fill (water and hydrocarbon in the pore space),
 * and no zone colour is ever that dark, so a curve cannot be read as a zone.
 */
const FAMILY: Record<string, [string, string]> = {
  gr: ['#2f6b3a', '#7fbf8a'],
  porosity: ['#3d4148', '#c9ccd1'],
  neutron: ['#2c6fbb', '#5b9be8'],
  sw: ['#2a6fd6', '#4b8bee'],
  vsh: ['#56634f', '#a3ad99'],
  perm: ['#a8457f', '#d888b8'],
  density: ['#c0392b', '#ef6b5b'],
  resistivity: ['#c0392b', '#ef6b5b'],
  sonic: ['#7d4fb3', '#a885d6'],
};

/** Stable log-track colour for a curve (by family); neutral for caliper/flags/other. */
export function curveColor(curve: string | CurveInfo | undefined): string {
  const info = typeof curve === 'string' ? project.curve(curve) : curve;
  const family = info?.family ?? (typeof curve === 'string' ? curve.toLowerCase() : '');
  return familyColor(family);
}

export function familyColor(family: string): string {
  const t = chartTheme();
  return FAMILY[family]?.[t.mode === 'dark' ? 1 : 0] ?? t.ink2;
}

/**
 * Slots discrete codes (facies, net flags) may use: those no coloured zone holds, from the END of
 * the order (8, 7, 6 ...), so a facies never wears a zone's colour on the screens where both are
 * read together (log tracks, crossplots, Grid QC; UX-03). Consecutive slots stay adjacent pairs of
 * the validated order. Project-level (not filter-dependent below 9 zones): the colour follows the
 * code in every view.
 */
export function codeSlots(): number[] {
  const taken = new Set(zoneSlots(colouredZones().length));
  const out: number[] = [];
  for (let i = MAX_CATEGORICAL - 1; i >= 0; i--) if (!taken.has(i)) out.push(i);
  // brick and ochre alone are too close in the dark theme: one of them, then the neutral shades
  return out.length === 2 && out[0] === 7 && out[1] === 5 ? [7] : out;
}

/**
 * Neutral shades for the codes past the free hue slots (the hue budget stays at 8): the "other"
 * gray first, then a dark and a light one, so that e.g. three shoreface facies in one zone still
 * differ from each other on a log track. Lightness between the surface and the ink of the theme.
 */
const NEUTRAL_STEPS = [0.72, 0.2, 0.55, 0.32];
function neutralShade(k: number): string {
  const t = chartTheme();
  if (k <= 0) return t.other;
  return d3color(interpolateLab(t.surface, t.ink)(NEUTRAL_STEPS[(k - 1) % NEUTRAL_STEPS.length]))?.formatHex() ?? t.other;
}

/** Slot-based colour for the code at `index` of its code list; past the free slots: neutral shades. */
export function codeColorAt(index: number): string {
  const slots = codeSlots();
  if (index < 0) return chartTheme().other;
  return index < slots.length ? categorical(slots[index]) : neutralShade(index - slots.length);
}

/*
 * Lithology and net colours by name, the geological convention (same table as DashAtlas): sands in
 * yellows, shales in grey-greens, coal near-black, limestone blue, ... Several sands are shades of one
 * family, so the legend with the names is always shown. Used only when EVERY code of the curve is
 * recognised; otherwise the free palette slots apply.
 */
type Shades = [string, string][];
const LITHO: { id: string; re: RegExp; shades: Shades }[] = [
  { id: 'nonnet', re: /^(non.?net|not net|non.?reservoir|non.?pay)$/, shades: [['#8a8f96', '#7d838b']] },
  { id: 'net', re: /^(net|reservoir|pay)( sand)?$/, shades: [['#ecc94b', '#e2c252']] },
  { id: 'hetero', re: /hetero|interbed|shaly sand|sandy shale|thin.?bed|crevasse|splay|tidal/, shades: [['#9a9a3e', '#a8a84a'], ['#b0a868', '#bdb574']] },
  { id: 'shale', re: /shale|mud|clay|flood.?plain|overbank|offshore|lagoon|marsh|pro.?delta/, shades: [['#6f7f6a', '#8c9b86'], ['#5b6770', '#7d8a93'], ['#93a08a', '#a6b29d'], ['#4b5548', '#6a7566']] },
  { id: 'sand', re: /sand|sst|shore.?face|channel|beach|\bbar\b|turbid|fluvial|delta|dune|eolian/, shades: [['#e0a800', '#d9a412'], ['#c98a12', '#c98d1e'], ['#ecc94b', '#e2c252'], ['#b9a25a', '#b3a062']] },
  { id: 'silt', re: /silt/, shades: [['#a8a060', '#b0a86a']] },
  { id: 'chalk', re: /chalk/, shades: [['#8fbbe6', '#8fbbe6']] },
  { id: 'lime', re: /lime|carbonate|grainstone|packstone|wackestone|boundstone|reef/, shades: [['#3f86d0', '#5b9be0'], ['#6aa3dc', '#7cb1e6']] },
  { id: 'dolo', re: /dolo/, shades: [['#9a58c4', '#a874d0']] },
  { id: 'marl', re: /marl/, shades: [['#79a7b8', '#86b2c2']] },
  { id: 'cement', re: /cement|tight|calcite/, shades: [['#4f9cb5', '#62aac2']] },
  { id: 'coal', re: /coal|lignite/, shades: [['#2b2a28', '#9a948a']] },
  { id: 'anhydrite', re: /anhyd|gypsum/, shades: [['#e384ad', '#e48fb4']] },
  { id: 'salt', re: /salt|halite/, shades: [['#b39ae0', '#b9a3e3']] },
  { id: 'congl', re: /congl|breccia|gravel/, shades: [['#d27a36', '#d68545']] },
  { id: 'volcanic', re: /volcan|basalt|tuff|igneous/, shades: [['#8e3b3b', '#b05a5a']] },
  { id: 'basement', re: /basement|granite|metamorph/, shades: [['#c46b6b', '#cc7a7a']] },
];
const NEUTRAL_LABEL = /^(unknown|other|n\/?a|none|undefined|background|-)$/;
const lithoCache = new Map<string, string[] | null>();

/** Lithology colours for a list of code names, in its order; null when a name is not recognised. */
export function lithologyColors(names: string[]): string[] | null {
  const t = chartTheme();
  if (names.length < 2) return null;
  const key = `${t.mode}|${names.join('\u0001')}`;
  const hit = lithoCache.get(key);
  if (hit !== undefined) return hit;
  const m = t.mode === 'dark' ? 1 : 0;
  const used = new Map<string, number>();
  let out: string[] | null = [];
  for (const raw of names) {
    const l = raw.trim().toLowerCase().replace(/_/g, ' ');
    if (NEUTRAL_LABEL.test(l)) {
      out.push(t.other);
      continue;
    }
    const fam = LITHO.find((f) => f.re.test(l));
    const k = fam ? (used.get(fam.id) ?? 0) : 0;
    if (!fam || k >= fam.shades.length) {
      out = null;
      break;
    }
    used.set(fam.id, k + 1);
    out.push(fam.shades[k][m]);
  }
  if (lithoCache.size > 200) lithoCache.clear();
  lithoCache.set(key, out);
  return out;
}

/** First shade of a lithology family ('sand', 'shale', ...), for log fills. */
export function lithoColor(id: string): string {
  const t = chartTheme();
  return LITHO.find((f) => f.id === id)?.shades[0][t.mode === 'dark' ? 1 : 0] ?? t.other;
}

/** Colour of `code` in a code list: lithology by name when every name is known, else the free slots. */
export function codeColorIn(codes: { code: number; name: string }[], code: number): string {
  const i = codes.findIndex((c) => c.code === code);
  if (i < 0) return chartTheme().other;
  return lithologyColors(codes.map((c) => c.name))?.[i] ?? codeColorAt(i);
}

/** Colour for a discrete-curve code (facies, net flags...), the same in every view. */
export function codeColor(curve: string, code: number): string {
  return codeColorIn(project.curve(curve)?.codes ?? [], code);
}

// ------------------------------------------------------- continuous scales
export type Interpolator = (t: number) => string;

function orangeStops(t: ChartTheme): string[] {
  // One-hue ramp derived from categorical slot 2 (amber) in Lab space.
  const base = lab(t.cat[1]);
  const light = lab(92, base.a * 0.25, base.b * 0.25).formatHex();
  const dark = lab(28, base.a * 0.75, base.b * 0.7).formatHex();
  return [light, t.cat[1], dark];
}

/**
 * Sequential one-hue scale for magnitude (maps, heatmaps, 3D). `t` in [0,1], 0 = low.
 * Low values recede toward the surface: light steps in light mode, dark steps in
 * dark mode. `hue: 'orange'` is the second simultaneous scale.
 */
export function sequential(hue: 'blue' | 'orange' = 'blue'): Interpolator {
  const t = chartTheme();
  let stops = hue === 'blue' ? t.seqSteps : orangeStops(t);
  if (t.mode === 'dark') stops = [...stops].reverse();
  const f = piecewise(interpolateLab, stops);
  return (x) => f(clamp01(x));
}

/*
 * Property colour maps, the ones SimAtlas and DashAtlas use: a porosity map looks the same in all
 * three apps. They do not flip with the theme (a map's colours mean values, not emphasis).
 */
const VIRIDIS = ['#440154', '#482878', '#3e4a89', '#31688e', '#26828e', '#1f9e89', '#35b779', '#6ece58', '#b5de2b', '#fde725'];
const MAGMA = ['#000004', '#180f3d', '#440f76', '#721f81', '#9e2f7f', '#cd4071', '#f1605d', '#fd9668', '#feca8d', '#fcfdbf'];
const PROPERTY_MAPS: Record<string, string[]> = {
  viridis: VIRIDIS,
  magma: MAGMA.slice(1),
  depth: ['#fff7d6', '#f2c879', '#d98a3d', '#a3502a', '#5e2a2a', '#2b1530'],
  water: ['#eef5fb', '#b9d6ee', '#6aa7d8', '#2f6fb4', '#123d7a'],
  oil: ['#f7f1dc', '#e8cf7a', '#c68a2c', '#8a4d12', '#3e2106'],
  shale: ['#f3efd9', '#d5cf9f', '#a5a878', '#6f7f6a', '#3f4a42'],
};

/** Name of the map a property is shown in, from its curve family or its name; null = the plain sequential ramp. */
export function propertyMap(name: string | null | undefined): string | null {
  if (!name) return null;
  const fam = project.curve(name)?.family;
  const t = name.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  const has = (...w: string[]) => w.some((x) => t.includes(x));
  if (fam === 'porosity' || has('phi', 'phie', 'phit', 'poro', 'porosity', 'ntg', 'net')) return 'viridis';
  if (fam === 'sw' || has('sw', 'swat', 'swe', 'swt', 'bvw', 'swl', 'swirr')) return 'water';
  if (fam === 'perm' || has('perm', 'permx', 'permy', 'permz', 'kh', 'klogh', 'klogv', 'k')) return 'magma';
  if (fam === 'vsh' || has('vsh', 'vshale', 'vcl', 'vphyl')) return 'shale';
  if (has('so', 'soil', 'shc', 'hcpv', 'stoiip', 'oil')) return 'oil';
  if (has('tvd', 'tvdss', 'depth')) return 'depth';
  return null;
}

/** Colour scale of a property (0 = low). Reactive on the theme only for the plain ramp. */
export function propertyScale(name: string | null | undefined): Interpolator {
  const id = propertyMap(name);
  if (!id) return sequential();
  const f = piecewise(interpolateLab, PROPERTY_MAPS[id]);
  return (x) => f(clamp01(x));
}

/** Diverging blue <-> gray <-> red for residuals / anomalies. 0.5 = neutral (e.g. zero). */
export function diverging(): Interpolator {
  const t = chartTheme();
  const f = piecewise(interpolateLab, [t.divNeg, t.divMid, t.divPos]);
  return (x) => f(clamp01(x));
}

/** Sample an interpolator into `n` CSS colours (for legends / Plot `range`). */
export function ramp(interp: Interpolator, n = 9): string[] {
  return Array.from({ length: n }, (_, i) => interp(n === 1 ? 0.5 : i / (n - 1)));
}

/**
 * Pre-computed RGBA lookup table (256 entries x 4 bytes) for canvas / WebGL
 * rendering: `lut[4 * Math.round(t * 255) + k]`.
 */
export function colorLUT(interp: Interpolator): Uint8ClampedArray {
  const out = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const c = d3color(interp(i / 255))?.rgb();
    if (!c) continue;
    out[i * 4] = c.r;
    out[i * 4 + 1] = c.g;
    out[i * 4 + 2] = c.b;
    out[i * 4 + 3] = Math.round((c.opacity ?? 1) * 255);
  }
  return out;
}

// ------------------------------------------------------------------- text
/** Text colour for a label sitting inside a coloured fill: white or near-black. */
export function labelInk(fill: string): string {
  const c = d3color(fill)?.rgb();
  if (!c) return '#ffffff';
  const lin = (u: number) => {
    const s = u / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  const L = 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  // Threshold calibrated to the palette's APCA picks: white on every categorical
  // hue except yellow (and status warning); near-black on light ramp steps.
  return L > 0.4 ? '#0b0b0b' : '#ffffff';
}

/** A dark halo for white text on a light-ish fill (relative luminance 0.25-0.4), else null. */
export function labelHalo(fill: string): string | null {
  const c = d3color(fill)?.rgb();
  if (!c) return null;
  const lin = (u: number) => {
    const s = u / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  const L = 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  return L > 0.25 && L <= 0.4 ? 'rgba(0, 0, 0, 0.35)' : null;
}

/** `color` with alpha (0..1) as an rgba() string. */
export function withAlpha(color: string, alpha: number): string {
  const c = d3color(color);
  if (!c) return color;
  c.opacity = alpha;
  return c.formatRgb();
}

function clamp01(x: number) {
  return x < 0 ? 0 : x > 1 ? 1 : Number.isFinite(x) ? x : 0;
}
