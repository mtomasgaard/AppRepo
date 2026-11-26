/**
 * Colour helpers - the ONLY place chart code should get colours from.
 *
 * All values come from the CSS custom properties in src/app.css (the data-viz
 * reference palette) and are resolved for the current theme. Every function here
 * reads `ui.theme`, so calling it inside a template, `$derived` or `$effect`
 * re-runs your code when the theme flips.
 *
 *   const c = chartTheme();             // { surface, ink, ink2, grid, axis, cat[8], other, ... }
 *   zoneColor('Hugin Fm.')              // stable zone colour (gray when not a focus zone)
 *   curveColor('PHIT')                  // per curve family (GR green, porosity blue, ...)
 *   const seq = sequential();           // (t in [0,1]) -> css colour, one-hue blue
 *   const div = diverging();            // (t in [0,1]) -> blue / gray(0.5) / red
 *   labelInk('#257de0')                 // '#ffffff' | '#0b0b0b' for text on that fill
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
  /** sequential blue steps 100..700 (13 steps, light -> dark) */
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
 * Zones that own a categorical slot, in stratigraphic order:
 *  1. the project's focusZones, else
 *  2. every zone when the project has <= 8, else
 *  3. the zones selected in the global filter (first 8 in stratigraphic order).
 * All other zones are neutral gray. Slots follow stratigraphic order, so a zone
 * keeps its colour while the user toggles others.
 */
export function colouredZones(): string[] {
  const s = project.summary;
  if (!s) return [];
  const strat = s.zones.map((z) => z.name);
  if (s.focusZones.length) return strat.filter((z) => s.focusZones.includes(z)).slice(0, MAX_CATEGORICAL);
  if (strat.length <= MAX_CATEGORICAL) return strat;
  return filter.activeZones.slice(0, MAX_CATEGORICAL);
}

/** Colour of a zone, identical in every view; gray for zones without a slot. */
export function zoneColor(name: string | null | undefined): string {
  if (!name) return chartTheme().other;
  return categorical(colouredZones().indexOf(name));
}

/** Zone colour by integer code (the `ZONE` column / `zone` Int16Array; -1 = none). */
export function zoneColorByCode(code: number): string {
  const z = project.summary?.zones.find((zz) => zz.code === code);
  return zoneColor(z?.name);
}

// ----------------------------------------------------------------- curves
/**
 * Curve family -> categorical slot (0-based). Petrophysical conventions mapped
 * onto the palette: GR green, porosity/neutron blue, Sw aqua, Vsh yellow (ochre),
 * permeability violet, density red, resistivity orange, sonic magenta.
 */
const FAMILY_SLOT: Record<string, number> = {
  gr: 5,
  porosity: 0,
  neutron: 0,
  sw: 2,
  vsh: 3,
  perm: 6,
  density: 7,
  resistivity: 1,
  sonic: 4,
};

/** Stable log-track colour for a curve (by family); neutral for caliper/flags/other. */
export function curveColor(curve: string | CurveInfo | undefined): string {
  const info = typeof curve === 'string' ? project.curve(curve) : curve;
  const family = info?.family ?? (typeof curve === 'string' ? curve.toLowerCase() : '');
  return familyColor(family);
}

export function familyColor(family: string): string {
  const slot = FAMILY_SLOT[family];
  return slot === undefined ? chartTheme().ink2 : categorical(slot);
}

/**
 * Slots discrete codes (facies, net flags) may use: those no coloured zone holds, from the END of
 * the order (8, 7, 6 ...), so a facies never wears a zone's colour on the screens where both are
 * read together (log tracks, crossplots, Grid QC; UX-03). Consecutive slots stay adjacent pairs of
 * the validated order. Project-level (not filter-dependent below 9 zones): the colour follows the
 * code in every view.
 */
export function codeSlots(): number[] {
  const taken = colouredZones().length;
  const out: number[] = [];
  for (let i = MAX_CATEGORICAL - 1; i >= taken; i--) out.push(i);
  return out;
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

/**
 * Colour for a discrete-curve code (facies...): codes take the free slots (`codeSlots`) in the
 * order of `CurveInfo.codes`; codes beyond them take neutral shades (gray, dark, light).
 */
export function codeColor(curve: string, code: number): string {
  const codes = project.curve(curve)?.codes ?? [];
  return codeColorAt(codes.findIndex((c) => c.code === code));
}

// ------------------------------------------------------- continuous scales
export type Interpolator = (t: number) => string;

function orangeStops(t: ChartTheme): string[] {
  // One-hue ramp derived from categorical slot 2 (orange) in OKLab-ish Lab space.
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
