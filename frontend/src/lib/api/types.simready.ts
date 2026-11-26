/**
 * Wire types for the hand-over endpoints (logatlas/api/endpoints_simready.py): derived properties,
 * in-place volumes, the simulation-readiness checklist and the export of include files.
 * Owned by the saturation / simulation-readiness module; keep in sync with the Python return values.
 * Methods note: docs/simulation-ready.md.
 *
 * Conventions
 * - Everything needs a loaded 3D grid (and xtgeo); without one the methods fail with a user error.
 * - Volumes: bulk / GRV / NRV in m3, pore and hydrocarbon pore volume in rm3 (reservoir m3), STOIIP, GIIP
 *   and condensate in Sm3. Multiply by `units.stbPerSm3` (6.2898) for stock-tank barrels and by
 *   `units.scfPerSm3` (35.3147) for standard cubic feet.
 * - Permeability in mD, porosity / N/G / saturations as fractions, depths TVDSS in metres positive down.
 * - Fluid contacts, regions, Bo and Bg are those of the saturation set-up (sat_setup); every endpoint here
 *   also takes a `contacts` override (types.saturation.ts ContactsSpec) to show an effect before saving.
 * - K ranges and I / J ranges are 1-based inclusive pairs.
 */
import type { Filter } from './types';
import type { GridPropertyInfo, GridSummary } from './types.grid';
import type { ContactsSpec, SaturationModelSpec } from './types.saturation';

// ------------------------------------------------------------------ roles

/** Simulator roles a grid property can play; also the Eclipse keyword it is exported as. */
export type SimRole =
  | 'PORO' | 'PERMX' | 'PERMY' | 'PERMZ' | 'NTG' | 'ACTNUM'
  | 'SWATINIT' | 'SWL' | 'SATNUM' | 'EQLNUM' | 'FIPNUM';

/**
 * Role -> grid property name. Omitted / null = not assigned. PERMY unassigned = exported as a copy of
 * PERMX. NTG may be a property name, a constant number, or unassigned (= 1: porosity and permeability
 * are net values). ACTNUM is a discrete 0 / 1 mask property (cells with 0 are treated as inactive).
 */
export type SimRoles = Partial<Record<SimRole, string | number | null>>;

/** `simready_defaults` result. */
export interface SimreadyDefaults {
  /** a first guess: PORO / PERMX / NTG = the model chain's porosity / permeability / N/G when it has
   * them (see SatSetup.defaults.grid), else by property name (PORO / PHIT..., PERMX / KLOGH..., SW_SHF, SATNUM...) */
  properties: Record<SimRole, string | null>;
  roles: {
    role: SimRole;
    /** deck section the keyword belongs to */
    section: 'GRID' | 'PROPS' | 'REGIONS';
    description: string;
    kind: 'continuous' | 'discrete';
  }[];
  operations: DeriveOperation[];
  /** default thresholds of the checklist (see SimreadyThresholds) */
  thresholds: Required<SimreadyThresholds>;
  formats: ('grdecl' | 'roff')[];
  contactRules: ('partial' | 'centre')[];
  /** SWATINIT export modes, default first: ['conserve', 'cellAverage', 'centre'] (see SwatinitMode) */
  swatinitModes: SwatinitMode[];
  /** what volumetrics can group by: 'zone' (when the grid has zones), 'region', discrete property names */
  groupBy: string[];
  /** xtgeo's handedness of the grid's (I, J, K) axes; exports keep the grid's indexing unchanged */
  handedness: string | null;
}

// ------------------------------------------------------------------ simready_derive

export type DeriveOperation = 'linear' | 'poroperm' | 'kvkh' | 'lookup' | 'cutoff' | 'regions';

/** A per-group table: one value set for all cells, per grid zone, or per code of a discrete property. */
export interface DeriveGrouping {
  by?: 'all' | 'zone' | 'property';
  /** the discrete property (by = 'property') */
  property?: string;
}

/** out = clip(scale * source + offset, min, max): copy, rescale, clip a continuous property. */
export interface DeriveLinear {
  source: string;
  scale?: number;
  offset?: number;
  min?: number;
  max?: number;
}

/**
 * log10 K[mD] = a + b * porosity, coefficients per group; K = 0 where porosity <= 0. A deterministic
 * transform (no scatter): it understates permeability heterogeneity compared with a simulated permeability.
 * `table` rows: key = zone name (by 'zone') or integer code (by 'property'); ignored key for by 'all'.
 * Groups without a row use `default`. simready_poroperm_fit returns a ready `table` / `default`.
 */
export interface DerivePoroperm extends DeriveGrouping {
  porosity: string;
  table?: { key?: string | number; a: number | null; b: number | null }[];
  default?: { a: number; b: number } | null;
  /** clip the result, mD */
  min?: number;
  max?: number;
}

/** PERMZ = (Kv/Kh) x horizontal permeability: one `ratio`, or a table of ratios per zone / code. */
export interface DeriveKvkh extends DeriveGrouping {
  permeability: string;
  ratio?: number;
  table?: { key: string | number; ratio: number }[];
  default?: { ratio: number };
}

/** A value per zone or per code (N/G by facies...): one `value` for all, or a table. */
export interface DeriveLookup extends DeriveGrouping {
  value?: number;
  table?: { key: string | number; value: number }[];
  default?: { value: number };
  /** make the result a discrete property (values rounded) */
  discrete?: boolean;
  min?: number;
  max?: number;
}

/**
 * 1 where every condition holds, else 0 (discrete): a net flag, or an ACTNUM-style mask. With
 * `minPoreVolume` (m3) cells whose pore volume (bulk x N/G x porosity) is below it also get 0 (MINPV).
 */
export interface DeriveCutoff {
  conditions?: { property: string; min?: number; max?: number }[];
  minPoreVolume?: number;
  /** needed with minPoreVolume */
  porosity?: string;
  /** property name or constant, with minPoreVolume (default 1) */
  ntg?: string | number;
  /** labels of code 0 and code 1 (default ['Out', 'In']) */
  names?: [string, string];
}

/**
 * An integer region array (discrete property with code names):
 * - 'zones': 1..n by grid zone (FIPNUM by zone)
 * - 'contactRegions': fluid region index + 1 (EQLNUM); code 1 = the default fluid system
 * - 'rockTypes': 1..n by the saved saturation model's rock types (SATNUM); `property` overrides the
 *    rock-type property, `permeability` is needed for permeability classes
 * - 'boxes': `default` everywhere, then each box in order ({code, name?, i?, j?, k?} 1-based inclusive ranges)
 * - 'polygons': `default` everywhere, then columns whose centre is inside each polygon
 *    ({code, name?, polygon: [x, y][] absolute map coordinates, k?: [k0, k1]})
 * - 'cross': one code per occurring pair of two discrete properties `a` x `b` (zone x segment for FIPNUM)
 */
export interface DeriveRegions {
  source: 'zones' | 'contactRegions' | 'rockTypes' | 'boxes' | 'polygons' | 'cross';
  default?: number;
  defaultName?: string;
  boxes?: { code: number; name?: string; i?: [number, number]; j?: [number, number]; k?: [number, number] }[];
  polygons?: { code: number; name?: string; polygon: [number, number][]; k?: [number, number] }[];
  a?: string;
  b?: string;
  property?: string;
  permeability?: string;
}

export interface SimreadyDeriveParams {
  /** name of the property to create or replace */
  name: string;
  operation: DeriveOperation;
  params: DeriveLinear | DerivePoroperm | DeriveKvkh | DeriveLookup | DeriveCutoff | DeriveRegions;
  /** link the result to a log curve (so logs-vs-grid views can compare them) */
  curve?: string;
  contacts?: ContactsSpec;
}

export interface SimreadyDeriveResult {
  created: string;
  property: GridPropertyInfo;
  /** the recipe as recorded on the property ({method: 'derived', operation, ...parameters}) */
  meta: Record<string, unknown>;
  grid: GridSummary;
}

// ------------------------------------------------------------------ simready_poroperm_fit

export interface SimreadyPoropermFitParams {
  porosityCurve: string;
  permeabilityCurve: string;
  /** one transform for all samples, per zone, or per code of the discrete log `curve` (facies) */
  by?: 'all' | 'zone' | 'curve';
  curve?: string;
  /**
   * 'linear' (default): ordinary least squares of log10 K on porosity - the unbiased predictor of log K
   * for a given porosity, which is what a transform applied to a modelled porosity is for; with a weak
   * correlation it flattens toward the mean log K.
   * 'rma': reduced major axis, slope sign(r) * s_logK / s_phi whatever r is. It keeps the spread of log K
   * but is not a predictor: with weak correlation its magnitude is arbitrary and its sign set by noise.
   */
  method?: 'rma' | 'linear';
  filter?: Filter;
  /** groups with fewer samples get no transform of their own (default 10) */
  minSamples?: number;
  /**
   * Correlation guard (default 0.3). An OLS ('linear') fit with r2 below minR2 and a positive slope is kept
   * with a `note` (it predicts close to the group's mean log K). An RMA fit with r2 below minR2 is replaced
   * by the group's OLS fit (`fallback` 'ols'). A fit with slope <= 0 is never used: the group takes the
   * pooled transform (`fallback` 'pooled').
   */
  minR2?: number;
}

export interface SimreadyPoropermFit {
  porosityCurve: string;
  permeabilityCurve: string;
  by: 'all' | 'zone' | 'curve';
  curve: string | null;
  method: 'rma' | 'linear';
  /** the r2 threshold that was applied */
  minR2: number;
  /** samples with porosity > 0 and permeability > 0 */
  n: number;
  /**
   * log10 K[mD] = a + b * porosity per group, usable as DerivePoroperm.table.
   * key = zone name (by 'zone'), code (by 'curve') or 0 (by 'all').
   * `a` / `b`: the coefficients to use - the group's own fit when it passes the guard (see minR2), else its
   * OLS fit (`fallback` 'ols', RMA only), else the pooled fit (`fallback` 'pooled'), else null (`fallback`
   * 'none': enter coefficients).
   * `fitA` / `fitB` / `r2`: the group's own fit, shown for reference whatever was used (null when the
   * group has too few samples). `note`: why a fallback was used, or that a kept OLS fit is weak; '' otherwise.
   */
  table: {
    key: string | number; label: string; n: number; a: number | null; b: number | null; r2: number | null;
    fitA: number | null; fitB: number | null; fallback: 'ols' | 'pooled' | 'none' | null; note: string;
  }[];
  /** the pooled transform over all samples (DerivePoroperm.default); null when it fails the guard
   *  (fewer than 3 samples, slope <= 0, or RMA with r2 < minR2) */
  default: { a: number; b: number; r2: number } | null;
  /** the pooled fit whatever its quality (null with fewer than 3 samples) */
  pooled: { a: number; b: number; r2: number } | null;
  /** e.g. the pooled transform is not meaningful: enter coefficients by hand */
  warnings: string[];
}

// ------------------------------------------------------------------ simready_volumetrics

export type VolumeQuantity =
  | 'bulk' | 'grv' | 'nrv' | 'pv' | 'hcpv' | 'hcpvOil' | 'hcpvGas'
  | 'stoiip' | 'giipFree' | 'giipSolution' | 'giip' | 'condensate'
  /**
   * What Eclipse / OPM initialise when the Sw property is exported unchanged as SWATINIT: whole-cell pore
   * volume x (1 - Sw) where the cell CENTRE is above the FWL (Sw raised to `swl` where below it), nothing
   * where the centre is at or below the FWL; gas where the centre is above the GOC. rm3 / Sm3 / Sm3.
   * giipSimulator = free gas / Bg + stoiipSimulator x Rs.
   */
  | 'hcpvSimulator' | 'stoiipSimulator' | 'giipSimulator';

/** Tool vs simulator-equivalent hydrocarbon pore volume (rm3), per fluid region and in total. */
export interface SimulatorComparisonRow {
  hcpvTool: number;
  hcpvSimulator: number;
  /** hcpvSimulator - hcpvTool */
  difference: number;
  /** hcpvSimulator / hcpvTool - 1; null when the tool has no hydrocarbon */
  relative: number | null;
  /** cells whose centre is at / below the FWL with Sw < 1: SWATINIT ignored there */
  nCellsIgnored: number;
  /** whole-cell PV x (1 - Sw) of those cells */
  hcpvInIgnoredCells: number;
  /** cells where Sw < SWL: raised to SWL */
  nCellsRaisedToSwl: number;
}
export interface SimulatorComparison {
  byRegion: (SimulatorComparisonRow & { region: string })[];
  total: SimulatorComparisonRow;
}

export interface SimreadyVolumetricsParams {
  porosity: string;
  /** property name, constant, or omitted (= 1) */
  ntg?: string | number | null;
  /** water saturation property; without it only bulk / GRV / NRV / PV are computed */
  sw?: string | null;
  /** gas saturation property (cell average, as written by sat_grid_apply outputs.sg); without it gas is
   *  the part of each cell's hydrocarbon above the GOC */
  sg?: string | null;
  /** 'zone', 'region' (fluid regions) and / or discrete property names; default ['zone'] when the grid has zones */
  groupBy?: string[];
  /**
   * 'partial' (default): GRV / NRV / PV use the geometric fraction of each cell above the contact (OWC when
   * given, else FWL). 'centre': a cell counts in full when its centre is above the contact, else not at all.
   */
  contactRule?: 'partial' | 'centre';
  /**
   * What Sw means in a cell cut by the contact. 'aboveContact': the saturation of the part above the contact
   * (HCPV = PV above contact x (1 - Sw)). 'cellAverage': a whole-cell average that already contains the water
   * leg, as written by sat_grid_apply with integration 'cell' (HCPV = bulk x N/G x phi x (1 - Sw)).
   * 'auto' (default): from the property's record when sat_grid_apply made it; else from its values (a cell
   * average holds hydrocarbon in >= 10 % of the contact-cut cells whose centre is below the contact and is
   * water in the cells wholly below it; a centre value is 1 there); else aboveContact with a note.
   * The result's `swKindBasis` says which.
   */
  swKind?: 'auto' | 'cellAverage' | 'aboveContact';
  /** SWL property for the simulator-equivalent quantities (Sw raised to it where below) */
  swl?: string | null;
  /**
   * Live loop: compute Sw (and Sg) on the fly from the saturation-height model (`model` override, else the
   * saved one) and `contacts`, without registering a property; `sw` / `sg` / `realisations` are ignored.
   * Same inputs as sat_grid_preview. Use it while a contact is dragged; apply with sat_grid_apply when done.
   */
  swModel?: {
    model?: SaturationModelSpec; porosity?: string; permeability?: string | null;
    rockTypeProperty?: string | null; integration?: 'cell' | 'centre';
  };
  /** restrict to grid columns whose centre is inside this polygon (absolute map coordinates) */
  polygon?: [number, number][];
  /** restrict to cells where this discrete property is non-zero (an ACTNUM-style mask) */
  mask?: string;
  /** each case overrides some of the base property names; adds `realisations` to the result (max 500) */
  realisations?: { label?: string; porosity?: string; ntg?: string | number | null; sw?: string | null; sg?: string | null }[];
  contacts?: ContactsSpec;
}

export type VolumeTotals = Record<VolumeQuantity, number> & { nCells: number };

export interface SimreadyVolumetrics {
  groupBy: string[];
  contactRule: 'partial' | 'centre';
  /** how Sw was read; null when no Sw was given */
  swKind: 'cellAverage' | 'aboveContact' | null;
  /** how swKind was decided: 'requested', 'provenance' (sat_grid_apply record), 'data' (from the values),
   *  'default' (undecided: aboveContact, see notes); null without Sw */
  swKindBasis: 'requested' | 'provenance' | 'data' | 'default' | null;
  /** why the Sw property no longer matches the contacts used here ([] = current, or not a model Sw) */
  swStale: string[];
  /**
   * Tool vs simulator-equivalent HCPV (see the *Simulator quantities); null without Sw. `rule` describes the
   * simulator rule in words; `swl` = the SWL property used. A difference means the exported unchanged Sw
   * would not initialise these volumes: simready_export with swatinitMode 'conserve' (default) matches them.
   */
  simulator: (SimulatorComparison & { swl: string | null; rule: string }) | null;
  /** sw / sg are '(saturation-height model)' with swModel */
  properties: { porosity: string; ntg: string | number | null; sw: string | null; sg: string | null; swl: string | null };
  /** one row per combination of the groupBy values that holds cells; keys[groupBy[i]] = zone / region / code name */
  rows: (VolumeTotals & { keys: Record<string, string> })[];
  totals: VolumeTotals;
  /** the fluid regions that hold counted cells, with the contacts and factors used */
  regions: {
    name: string; fwl: number | null; owc: number | null; goc: number | null;
    bo: number; bg: number; rs: number | null; rv: number | null;
  }[];
  /** unit of every quantity ('m3', 'rm3', 'Sm3') plus the conversion factors */
  units: Record<VolumeQuantity, string> & { stbPerSm3: number; scfPerSm3: number };
  /** e.g. a region without a free-water level (nothing is counted above contact there), how an Sw without
   *  a record was read, a stale Sw, a simulator-equivalent volume that differs by more than 0.1 % */
  notes: string[];
  realisations: {
    cases: {
      label: string;
      properties: { porosity: string; ntg: string | number | null; sw: string | null; sg: string | null };
      totals: VolumeTotals;
    }[];
    /**
     * Per quantity over the cases. p10 < p50 < p90 are plain statistical percentiles; the oil-industry
     * exceedance names are their mirror image and are given explicitly: lowP90 = p10, midP50 = p50,
     * highP10 = p90. std is the sample standard deviation (ddof = 1).
     */
    statistics: Partial<Record<VolumeQuantity, {
      n: number; mean: number; std: number; min: number; max: number;
      p10: number; p50: number; p90: number; lowP90: number; midP50: number; highP10: number;
    }>>;
  } | null;
}

// ------------------------------------------------------------------ simready_check

export interface SimreadyThresholds {
  /** porosity above this fails (default 0.5) */
  porosityMax?: number;
  /** permeability above this warns, mD (default 1e5) */
  permeabilityMax?: number;
  /** PERMZ / PERMX above this warns (default 1) */
  kvkhMax?: number;
  /** cells with less pore volume are reported as MINPV candidates, m3 (default 1) */
  minPoreVolume?: number;
  /** |log10 K - linear trend on porosity| beyond this is an outlier (default 3 decades) */
  poroPermOutlierDecades?: number;
  /** outlier share above which the poro-perm check warns (default 0.01) */
  poroPermOutlierFraction?: number;
  /** saturations this close to a bound count as on it (default 1e-4) */
  swTolerance?: number;
  /** hydrocarbon pore volume the simulator would drop (cells whose centre is at / below the FWL), as a share
   *  of the total, above which 'hc-below-fwl' fails instead of warns (default 0.001; cells wholly below the
   *  FWL always count, cut cells only with swatinitMode 'cellAverage'); also the share of unplaceable
   *  hydrocarbon above which 'swatinit-export' warns */
  hcBelowFwlFailShare?: number;
  /** |simulator-equivalent HCPV / tool HCPV - 1| above which 'simulator-hcpv' warns (default 0.001) */
  simulatorHcpvWarnShare?: number;
  /** isolated cells above this share of the cells warn (default 0.001) */
  isolatedWarnFraction?: number;
}

/**
 * How the export writes SWATINIT (see docs/simulation-ready.md):
 * - 'conserve' (default): the assigned Sw, except that the hydrocarbon of cells whose centre is at / below the
 *   FWL (which the simulator ignores) is moved into the nearest cell(s) above in the same column and fluid
 *   region (made drier, never below SWL); those cells are written as 1. With a cell-average Sw the
 *   simulator's initial HCPV then equals the tool's. Unplaceable hydrocarbon is reported.
 * - 'cellAverage': the assigned property unchanged; the simulator drops the hydrocarbon of FWL-cut cells whose
 *   centre is below the FWL (Drogon: -0.66 %; 10 m layers: -1.7 %).
 * - 'centre': Sw at the cell centre re-evaluated from the model recorded with the property (needs a
 *   sat_grid_apply property); the simulator reproduces it exactly, i.e. the tool's cell-centre volumes.
 */
export type SwatinitMode = 'conserve' | 'cellAverage' | 'centre';

export interface SimreadyCheckParams {
  /** default: SimreadyDefaults.properties */
  properties?: SimRoles;
  thresholds?: SimreadyThresholds;
  contacts?: ContactsSpec;
  /** the mode the export will use (default 'conserve'); the simulator items look at that array */
  swatinitMode?: SwatinitMode;
  /** how to read the SWATINIT property in contact-cut cells (default 'auto', see SimreadyVolumetricsParams) */
  swKind?: 'auto' | 'cellAverage' | 'aboveContact';
}

export interface SimreadyCheckItem {
  /**
   * Stable identifier, e.g. 'undefined-PORO', 'missing-PERMX', 'poro-range', 'poro-zero', 'permx-range',
   * 'perm-without-poro', 'poro-without-perm', 'poro-perm', 'kvkh', 'ntg-range', 'zero-bulk', 'pore-volume',
   * 'min-pore-volume', 'isolated', 'bodies', 'sw-range', 'sw-below-swl', 'swl-range', 'hc-below-fwl',
   * 'water-above-fwl', 'contact-cells', 'satnum-values', 'eqlnum-values', 'fipnum-values',
   * 'eqlnum-contacts', 'actnum', 'permy', 'ntg', and the hand-over items:
   * - 'hc-below-fwl': hydrocarbon in cells whose CENTRE is at / below the FWL (the simulator ignores SWATINIT
   *   there). value {hcpv, shareOfHcpv, nWhollyBelow, hcpvWhollyBelow, nCutCentreBelow, hcpvCutCentreBelow}.
   *   Wholly-below cells warn / fail; cut cells fail / warn with swatinitMode 'cellAverage', are 'info' with
   *   the other modes (handled by the export) - never 'pass' while any exist.
   * - 'swatinit-provenance': value {kind, basis, stale}; warn when the Sw is stale (contacts / model changed).
   * - 'swatinit-export': what the mode does; value {mode, kind, nAdjusted, nDonors, hcpvMoved, hcpvLost}.
   * - 'simulator-hcpv': simulator-equivalent vs tool HCPV of the array the export writes; value is a
   *   SimulatorComparison; warn above simulatorHcpvWarnShare.
   * - 'sw-below-table-swl': without an SWL property, SWATINIT below the first Sw (Swirr) of the exported J
   *   tables (fail); value {hcpvRemoved}.
   */
  id: string;
  label: string;
  /** fail = a simulator would reject it or run something else than intended; warn = legal but usually a
   *  mistake; info = a number worth reading; pass */
  status: 'pass' | 'info' | 'warn' | 'fail';
  /** cells concerned (null where the item is not a cell count) */
  n: number | null;
  /** n as a share of the cells checked */
  fraction: number | null;
  /** item-specific numbers ({min, max}, {total, unit}, {bodies, poreVolume}, {r, slope, intercept}...) */
  value: Record<string, unknown> | null;
  /** explanation and remedy, ready to show */
  detail: string;
}

export interface SimreadyCheck {
  /** the role mapping as used (every role present; null = unassigned) */
  properties: Record<SimRole, string | number | null>;
  thresholds: Required<SimreadyThresholds>;
  /** cells checked: grid-active cells minus those the ACTNUM mask switches off */
  nActive: number;
  items: SimreadyCheckItem[];
  counts: { pass: number; info: number; warn: number; fail: number };
  /** worst status present, info counted as pass */
  status: 'pass' | 'warn' | 'fail';
}

// ------------------------------------------------------------------ simready_export

export interface SimreadyExportParams {
  /** created if needed; a relative path is taken inside the project folder */
  folder: string;
  properties?: SimRoles;
  /** default both */
  formats?: ('grdecl' | 'roff')[];
  /** also write the grid geometry (eclipse/GRID.grdecl: SPECGRID, COORD, ZCORN, ACTNUM; roff/GRID.roff).
   *  Default true; the GRDECL geometry of a large grid is big (about 130 MB for 900 000 cells). */
  geometry?: boolean;
  /** export although the checklist has failing items (never possible with undefined values in active cells) */
  force?: boolean;
  /** first line of the index file (default: the project name) */
  title?: string;
  contacts?: ContactsSpec;
  /** how SWATINIT is written (default 'conserve': the simulator's initial HCPV equals the tool's) */
  swatinitMode?: SwatinitMode;
  swKind?: 'auto' | 'cellAverage' | 'aboveContact';
  /** EQUIL items 1-2: datum depth (m TVDSS) and pressure (bar), one for all regions or a list in EQLNUM
   *  order. Missing values are written as <DATUM_DEPTH> / <DATUM_PRESSURE>: a template that will not load. */
  equilDatum?: { depth?: number; pressure?: number } | { depth?: number; pressure?: number }[];
}

export interface SimreadyExport {
  folder: string;
  /** path of INCLUDES.txt: files, keywords, sections, INCLUDE statements, RUNSPEC context (ENDSCALE...),
   *  how SWATINIT was written and the simulator-equivalent volumes, EQUIL records, J tables */
  index: string;
  /** the text of INCLUDES.txt as written */
  indexText: string | null;
  /** text of the small text files as written, by relative path: 'eclipse/EQUIL.inc', 'eclipse/JFUNC.inc',
   *  'eclipse/JTABLES.txt' (when written) */
  texts: Record<string, string | null>;
  /** how SWATINIT was written (null without SWATINIT or contacts): mode, the kind the property was read as,
   *  cells adjusted, hydrocarbon moved / lost (rm3), an explanation, and the simulator comparison of the
   *  written array (null without PORO) */
  swatinit: {
    mode: SwatinitMode; kind: 'cellAverage' | 'aboveContact'; kindBasis: string;
    nAdjusted: number; nDonors: number; hcpvMoved: number; hcpvLost: number; note: string;
    simulator: SimulatorComparison | null;
  } | null;
  files: {
    /** path relative to `folder`, e.g. 'eclipse/PORO.grdecl' */
    file: string;
    format: 'grdecl' | 'roff';
    /** [] for eclipse/JTABLES.txt (data, not an include) */
    keywords: string[];
    section: 'GRID' | 'PROPS' | 'REGIONS' | 'SOLUTION';
    /** grid property (or 'constant 0.85', 'grid geometry') the values came from */
    source: string;
    note: string;
    /** read back after writing and equal to what was meant to be written; null for the geometry files and
     *  the text files (EQUIL.inc, JFUNC.inc, JTABLES.txt) */
    verified: boolean | null;
    nValues?: number;
    /** GRDECL property files only */
    min?: number;
    max?: number;
    activeMean?: number;
  }[];
  properties: Record<SimRole, string | number | null>;
  /**
   * One EQUIL record per fluid region (EQLNUM = eqlnum, written to eclipse/EQUIL.inc): datum depth, datum
   * pressure, the FWL as water contact with Pcow = 0, GOC (above the model when there is no gas cap), Pcgo 0,
   * 1* 1*, item 9 = 0 (block centre: each cell takes SWATINIT itself). `complete` false: the record holds
   * <DATUM_DEPTH> / <DATUM_PRESSURE> placeholders (see equilDatum) and will not load until replaced.
   */
  equil: { eqlnum: number; region: string; record: string | null; complete: boolean; note: string }[];
  /**
   * For a saved leverett_j model: the JFUNC keyword (eclipse/JFUNC.inc, needs ENDSCALE) and J(Sw) tables per
   * rock type (eclipse/JTABLES.txt - data to merge into SWOF / SWFN, which need relperm columns). Each table
   * starts at its Swirr (`swl`, the table's connate Sw) with J at Sw* = 0.001; else null.
   * `gasLegNotWritten`: gas-leg functions of a split model, not represented by JFUNC WATER.
   */
  jFunction: {
    sigmaCosOw: number;
    sigmaCosGw: number;
    keyword: string;
    tables: { satnum: number; label: string; rows: [number, number][] | null; swl: number | null; note: string }[];
    gasLegNotWritten: string[];
  } | null;
  handedness: string | null;
  /** every file that is verified at all passed */
  verified: boolean;
  checks: {
    status: 'pass' | 'warn' | 'fail';
    counts: { pass: number; info: number; warn: number; fail: number };
    failing: { id: string; label: string; n: number | null }[];
  };
}

// ------------------------------------------------------------------ method map

export interface SimreadyApi {
  simready_defaults: { params: Record<string, never>; result: SimreadyDefaults };
  simready_derive: { params: SimreadyDeriveParams; result: SimreadyDeriveResult };
  simready_poroperm_fit: { params: SimreadyPoropermFitParams; result: SimreadyPoropermFit };
  simready_volumetrics: { params: SimreadyVolumetricsParams; result: SimreadyVolumetrics };
  simready_check: { params: SimreadyCheckParams; result: SimreadyCheck };
  simready_export: { params: SimreadyExportParams; result: SimreadyExport };
}
