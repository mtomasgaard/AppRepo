/**
 * Wire types for the saturation-height endpoints (logatlas/api/endpoints_saturation.py).
 * Owned by the saturation module; keep in sync with the Python return values.
 * Methods note: docs/saturation.md.
 *
 * Conventions
 * - Depths (fwl, owc, goc, tvdss) are TVDSS in metres, positive DOWN. "Above" = smaller number.
 *   `height` is metres above the free-water level (FWL - TVDSS); negative below it.
 * - Capillary pressure `pc` is in bar; permeability in mD; porosity and saturations are fractions;
 *   densities in kg/m3 at reservoir conditions; `sigmaCos*` = interfacial tension x cos(contact
 *   angle) in mN/m (= dyne/cm); Bo, Bg in rm3/Sm3; Rs, Rv in Sm3/Sm3.
 * - J is the dimensionless Leverett J: J = 3.141534 * pc[bar] * sqrt(k[mD] / phi) / sigmaCos[mN/m].
 *   (3.141534 = 1 / 0.318316, the METRIC constant of the Eclipse JFUNC keyword.)
 * - `x` is "the predictor" of the chosen function: J, pc (bar) or height (m), see `predictor`.
 * - Residuals and `bias` are always predicted minus log Sw, in saturation units (fraction).
 * - Grid indices are 1-based on the wire. Large arrays arrive as typed arrays; NaN = missing.
 * - Interactive loop: every analysis endpoint (sat_fit, sat_well_profile, sat_fwl_scan,
 *   sat_grid_preview, sat_grid_wells) is pure and cached. It uses the saved contacts / model unless
 *   `contacts` / `model` are passed, so a view can drag a contact or edit a parameter and re-query
 *   without saving. Only sat_set_contacts, sat_set_model and sat_grid_apply change state.
 */
import type { Filter } from './types';
import type { GridSummary } from './types.grid';

// ------------------------------------------------------------------ contacts and fluids

/** One fluid system. In a stored region every key is optional (missing = inherited from `default`). */
export interface FluidSystem {
  /** free-water level, m TVDSS: where water-hydrocarbon capillary pressure is zero. Heights count from here. */
  fwl: number | null;
  /** hydrocarbon-water contact (OWC, or GWC of a gas-water system), m TVDSS, optional, not deeper than the
   *  FWL. When given, Sw = 1 below it and rock volumes "above contact" are counted from it. */
  owc: number | null;
  /** gas-oil contact, m TVDSS, optional, shallower than the OWC / FWL: free gas above, oil below. */
  goc: number | null;
  /** phase directly above the FWL when there is no GOC: 'oil', or 'gas' for a gas-water system */
  hydrocarbon: 'oil' | 'gas';
  /** kg/m3 at reservoir conditions (gradient in bar/m = density * 9.80665e-5; 0.433 psi/ft = 998.8 kg/m3) */
  rhoWater: number;
  rhoOil: number;
  rhoGas: number;
  /** oil-water interfacial tension x cos(contact angle), mN/m, reservoir (typical 26) */
  sigmaCosOw: number;
  /** gas-water, mN/m (typical 50) */
  sigmaCosGw: number;
  /** oil formation volume factor, rm3/Sm3 */
  bo: number;
  /** gas formation volume factor, rm3/Sm3 */
  bg: number;
  /** solution gas-oil ratio, Sm3/Sm3 (optional: associated gas = STOIIP x Rs) */
  rs: number | null;
  /** vaporised oil-gas ratio, Sm3/Sm3 (optional: condensate = free GIIP x Rv) */
  rv: number | null;
}

/** A region as stored / sent: its name, what it covers, and the fluid keys it overrides. */
export interface RegionSpec extends Partial<FluidSystem> {
  name: string;
  /** regionBy = 'zone': zone names covered (grid cells by grid zone, log samples by the zone log) */
  zones?: string[];
  /** regionBy = 'property': codes of the discrete grid property covered */
  codes?: number[];
  /** wells whose samples all belong to this region, whatever regionBy says (per-well contact without a grid) */
  wells?: string[];
}

/** The `contacts` parameter of every endpoint, and SatSetup.contacts. */
export interface ContactsSpec {
  /** what a region covers: everything ('all'; regions can still list wells), zones, or codes of a grid property */
  regionBy?: 'all' | 'zone' | 'property';
  /** the discrete grid property (regionBy = 'property') */
  property?: string | null;
  /**
   * Water saturation in a gas cap (oil system with a GOC). 'oilWater' (default): the oil gradient and the
   * oil-water tension continue above the GOC - the three-phase Leverett convention for a water-wet rock with
   * oil spreading, and how Eclipse / OPM EQUIL computes Sw; Sw is continuous across the GOC.
   * 'gasWater': above the GOC capillary pressure grows with the water-gas density contrast and J uses the
   * gas-water tension; Pc stays continuous but J roughly halves, so a J- or Pc-based Sw JUMPS UP across the
   * GOC (a warning is returned in sat_setup.warnings). Height-based functions (sw_height, cuddy,
   * skelt_harrison) depend only on height above the FWL and are unaffected by this choice: they apply the
   * oil-leg curve in the gas cap unless the model has a gas-leg (fluid 'gas') function.
   * A region with hydrocarbon 'gas' always uses the gas-water contrast and tension.
   */
  gasCapSw?: 'gasWater' | 'oilWater';
  /** the fluid system used wherever no region applies; in results every key is filled in */
  default?: Partial<FluidSystem>;
  regions?: RegionSpec[];
}

/** A region with every default filled in. Index 0 is always the default system (name 'Default'). */
export interface ResolvedRegion extends FluidSystem {
  name: string;
  zones: string[];
  codes: number[];
  wells: string[];
}

// ------------------------------------------------------------------ functions and model

export type SatFunctionId = 'leverett_j' | 'brooks_corey' | 'sw_height' | 'cuddy' | 'skelt_harrison' | 'thomeer';

/**
 * Parameters per function (Sw* = (Sw - swirr) / (1 - swirr), clipped at 1 = below entry pressure):
 * - leverett_j:     { a, b, swirr }   Sw* = a J^b, b < 0
 * - brooks_corey:   { a, b, swirr }   Sw* = a pc^b = (Pe / pc)^lambda; Pe = a^(-1/b) bar, lambda = -b
 * - sw_height:      { a, b, swirr }   Sw* = a h^b
 * - cuddy:          { a, b }          BVW = phi Sw = a h^b  (FOIL function)
 * - skelt_harrison: { A, B, C, D }    Sw = 1 - A exp(-(B / (h + D))^C); B, D in m; 1 - A = irreducible Sw
 * - thomeer:        { pd, g, swirr }  Sw = 1 - (1 - swirr) exp(-g / log10(pc / pd)) for pc > pd (bar), else 1
 */
export type SatParams = Record<string, number>;

export interface SatFunctionInfo {
  id: SatFunctionId;
  label: string;
  /** the variable the function is written in: Leverett J, capillary pressure (bar) or height above FWL (m) */
  predictor: 'J' | 'PC' | 'H';
  formula: string;
  needsPermeability: boolean;
  /** regressions this function supports (others fall back to 'nonlinear') */
  regressions: SatRegression[];
  params: { name: string; label: string; unit: string }[];
}

export type SatRegression = 'nonlinear' | 'sw_on_x' | 'x_on_sw' | 'rma';

export interface RockTypeSpec {
  /** one function for everything; per project zone; per code of a discrete log; per permeability class */
  by: 'all' | 'zone' | 'curve' | 'permClass';
  /** discrete log curve (by = 'curve'), e.g. 'FACIES' */
  curve?: string | null;
  /** discrete grid property with the same codes; default: the property linked to `curve` */
  property?: string | null;
  /** class boundaries in mD (by = 'permClass'); class code = number of boundaries below the value */
  edges?: number[];
}

export interface SatFitOptions {
  /**
   * 'nonlinear' (default): weighted least squares on Sw itself incl. the clip at 1, soft-L1 loss. Unbiased in
   * the quantity volumes depend on: on synthetic data with 0.03 / 0.06 s.u. Gaussian Sw noise it recovers
   * the hydrocarbon volume within 0.1 %.
   * Log-log lines (power-law functions and cuddy only) are biased when Sw carries noise, and the direction
   * is fixed by which variable the error is put in (same synthetic test, Sw-height law, Swirr known,
   * hydrocarbon volume error at 0.03 / 0.06 s.u. noise):
   * - 'sw_on_x': straight line through (ln x, ln Sw*), error in Sw: about +0.6 % / +1.7 % (too much
   *   hydrocarbon). The swMax cut is on the response variable, which adds truncation bias.
   * - 'x_on_sw': error in the predictor (how core J data are usually fitted; "J = a Sw^b"): the slope comes
   *   out too steep, about -1.3 % / -5.7 % (too little hydrocarbon).
   * - 'rma': reduced major axis, between the two: about -0.3 % / -1.7 %.
   * Use log-log lines for core Pc data (little Sw noise) or to compare with other software, not for volumes.
   * Aliases 'sw_on_j' / 'j_on_sw' are accepted.
   */
  regression?: SatRegression;
  /**
   * Irreducible saturation: a fixed number (default 0) or 'fit'. 'fit' is always estimated by the
   * non-linear fit on Sw; a log-log regression then holds that value fixed (a log-log line cannot estimate
   * Swirr when Sw is noisy - its straightness is always best at Swirr = 0). A fitted Swirr at its lower
   * bound 0 is reported in the group's `message`; at its upper bound (0.98) the group is not usable.
   */
  swirr?: number | 'fit';
  /** log-log regressions ignore samples with Sw at or above this (default 0.999) */
  swMax?: number;
  /** soft-L1 loss in the non-linear fit (default true) */
  robust?: boolean;
  /** residual size (saturation units) at which the loss turns linear (default 0.05) */
  robustScale?: number;
  /** > 0: fit to that many bin medians along ln(x), each bin counting once (default 0 = fit to samples) */
  bins?: number;
}

export interface SatGroupFunction {
  /** rock type code: 0 for 'all', project zone code, discrete code, or permeability class index */
  code: number;
  label: string;
  /** which leg the function applies to; 'any' unless the model splits gas and oil legs */
  fluid: 'any' | 'oil' | 'gas';
  /** function parameters, or null when the rock type has no curve */
  params: SatParams | null;
  /** Sw used when there is no curve (e.g. 1 for tight rock) */
  constant: number | null;
}

/** The saturation-height model: `sat_fit().model`, the `model` parameter, SatSetup.model. */
export interface SaturationModelSpec {
  function: SatFunctionId;
  rockType: RockTypeSpec;
  /** separate functions for the gas leg and the oil leg of each rock type */
  splitByFluid: boolean;
  groups: SatGroupFunction[];
  /** parameters for a rock type that has no group (the fit over all samples), or null: then such cells stay undefined */
  fallback: SatParams | null;
  /** provenance; also tells evaluation endpoints which curves to use. {} for a hand-made model. */
  source: {
    swCurve?: string;
    porosityCurve?: string;
    permeabilityCurve?: string | null;
    fit?: Required<SatFitOptions>;
    weightBy?: 'thickness' | 'poreVolume';
    hMin?: number;
  };
}

// ------------------------------------------------------------------ sat_setup

/** `sat_setup`, `sat_set_contacts`, `sat_set_model` result. */
export interface SatSetup {
  /** as stored: regions carry only their overrides; `default` has every key */
  contacts: Required<Omit<ContactsSpec, 'default' | 'regions'>> & { default: FluidSystem; regions: RegionSpec[] };
  /** index 0 = default system, then the regions in order, defaults filled in */
  regions: ResolvedRegion[];
  model: SaturationModelSpec | null;
  /** where the set-up came from: the saved sidecar, the project manifest, the bundled-sample suggestion, or nothing */
  origin: 'saved' | 'manifest' | 'sample' | 'empty';
  /** sidecar file (logatlas.saturation.json), or null when nothing is saved yet */
  savedTo: string | null;
  /** source and reasoning of suggested contacts (show them next to the contact inputs) */
  notes: string[];
  /**
   * Region membership that matches nothing (unknown well / zone / property), and gas-cap warnings: the
   * 'gasWater' convention's Sw jump at the GOC, a height-based model without a gas-leg function used where a
   * gas cap exists.
   */
  warnings: string[];
  functions: SatFunctionInfo[];
  defaults: {
    curves: {
      sw: string | null;
      porosity: string | null;
      permeability: string | null;
      swCurves: string[];
      porosityCurves: string[];
      permeabilityCurves: string[];
      /** discrete logs usable as rock types (zone logs excluded) */
      discreteCurves: string[];
      /**
       * Porosity basis read from the curves' names and descriptions ('total' | 'effective' | null =
       * unknown). The default porosity is the one on the same basis as the default Sw curve: an Sw is a
       * fraction of the pore volume it was computed with (Archie without a shale term counts as total).
       */
      porosityBasis: { sw: 'total' | 'effective' | null; porosity: 'total' | 'effective' | null };
    };
    /**
     * Grid properties the grid endpoints use when none is named; null when no grid / no match.
     * The model chain's property for a role comes first (porosity / permeability / facies / N/G
     * modelled over >= 95 % of the active cells), then the one linked to the fitted curve, then
     * common names. `rockType` / `ntg`: the chain's facies / N/G property (null: none modelled);
     * `discrete` lists the chain's facies property first.
     */
    grid: { porosity: string | null; permeability: string | null; rockType: string | null; ntg: string | null; discrete: string[] };
  };
  /** project zone names / grid zone names (for region and rock-type pickers) */
  zones: string[];
  gridZones: string[];
  /**
   * Grid properties made by sat_grid_apply (Sw and its companions) and whether each still matches the saved
   * contacts and model. `stale` turns true when the contacts (depths, densities, tensions, regions, gas-cap
   * rule - not Bo / Bg / Rs / Rv) or the model (function, rock typing, parameters) are changed after the
   * property was made; `reasons` say which. Re-apply to clear it. simready_check reports it too.
   */
  gridSaturation: { name: string; quantity: string; integration: 'cell' | 'centre' | null; stale: boolean; reasons: string[] }[];
  constants: {
    /** J = jMetric * pc[bar] * sqrt(k[mD]/phi) / sigmaCos[mN/m]  (3.141534) */
    jMetric: number;
    /** same with pc in psi (0.216601) */
    jField: number;
    /** 1 / jMetric = 0.318316 and 1 / jField = 4.61678: the Eclipse JFUNC constants */
    jfuncMetric: number;
    jfuncField: number;
    gravity: number;
    /** typical sigma (mN/m), contact angle (deg) and their product for lab and reservoir fluid pairs */
    labSystems: Record<string, { sigma: number; thetaDeg: number; sigmaCos: number }>;
  };
}

export interface SatSetContactsParams {
  contacts: ContactsSpec;
  /** replaces the notes kept with the set-up (omit to keep them) */
  notes?: string[];
}
export interface SatSetModelParams {
  /** null clears the saved model */
  model: SaturationModelSpec | null;
}

// ------------------------------------------------------------------ sat_fit

/** What to fit. Curves default to the first curve of the family (SatSetup.defaults.curves). */
export interface SatFitSpecParams {
  swCurve?: string;
  porosityCurve?: string;
  /** needed by leverett_j and by rockType.by = 'permClass' */
  permeabilityCurve?: string;
  function?: SatFunctionId;
  rockType?: RockTypeSpec;
  splitByFluid?: boolean;
  fit?: SatFitOptions;
  /** 'thickness' (default): weights = the filter's sample weighting. 'poreVolume': x porosity (minimises
   *  error in bulk volume water, i.e. in hydrocarbon pore volume). */
  weightBy?: 'thickness' | 'poreVolume';
  /** samples closer than this (m) above the contact do not calibrate the function (default 0) */
  hMin?: number;
  /** a rock type with fewer calibrating samples gets no curve (default 10) */
  minSamples?: number;
}

export interface SatFitParams extends SatFitSpecParams {
  /** the app's global filter; geometry cutoffs ({curve: 'INCL', max: 60}, {curve: 'TVDUNC', max: 3}) and
   *  `weighting` ('md' | 'tvd' | 'equal') apply as everywhere else */
  filter?: Filter;
  contacts?: ContactsSpec;
  /** score these functions instead of fitting (hand-entered or saved parameters); curves and rock typing
   *  then come from the model */
  model?: SaturationModelSpec;
  /** points returned for the plots (default 6000, random subsample beyond that) */
  maxPoints?: number;
}

/** Agreement of predicted and log Sw over a set of samples (weighted like the fit). All null when n = 0. */
export interface SwStats {
  n: number;
  rmse: number | null;
  mae: number | null;
  /** mean(predicted - log) */
  bias: number | null;
  /** 1 - SSE / SST in saturation space (can be negative for a poor fit) */
  r2: number | null;
  /** predicted / log-derived hydrocarbon pore thickness: what carries through to in-place volumes */
  hcpvRatio: number | null;
  /** sum of along-hole length x porosity x (1 - Sw log), m */
  hcLog: number | null;
  hcPredicted: number | null;
}

export interface SatFitGroup {
  code: number;
  label: string;
  fluid: 'any' | 'oil' | 'gas';
  /** calibrating samples and their summed weight */
  n: number;
  weight: number;
  /** false: no usable curve (too few samples, all water, Sw not falling with height) - see `message`;
   *  the rock type then carries `constant` */
  ok: boolean;
  /** why there is no curve (ok false), or a note on a usable fit: how Swirr was estimated for a log-log
   *  line, or that a fitted Swirr sits at its lower bound 0; '' when there is nothing to say */
  message: string;
  params: SatParams | null;
  /**
   * Other spellings of the parameters. Power laws: `entry` (predictor value where Sw* = 1), `aInverse`,
   * `bInverse` (the "x = a' Sw*^b'" spelling: a' = entry, b' = 1/b); brooks_corey adds `entryPressure`
   * (bar) and `lambda`; skelt_harrison gives `swirr` = 1 - A. Empty when there is no curve.
   */
  derived: Record<string, number>;
  constant: number | null;
  /** samples or bins the parameters were estimated from (0 when scoring a given model) */
  nFit: number;
  /** r2 of the log-log line, where the function has one (not the quality measure to rely on) */
  r2Log: number | null;
  stats: SwStats;
  /** fitted Sw-versus-height family for the plot; null when there is no curve */
  curves: {
    /** the fluid region (the one holding most of the group's samples) the heights were converted with */
    region: string;
    /** m above FWL, 0 .. about the tallest calibrating sample */
    height: number[];
    /** one curve per label: P10 / P50 / P90 of sqrt(k/phi) (J-function), of porosity (cuddy), or one curve */
    labels: string[];
    /** sw[curve][i] at height[i]; null outside the group's fluid leg */
    sw: (number | null)[][];
  } | null;
  /** the fitted function against its predictor (for the log-log J-Sw plot) */
  line: { x: number[]; sw: number[] } | null;
  /**
   * leverett_j only, when there is a curve: the same function for the "simplified J" h * sqrt(k/phi)
   * (m sqrt(mD)) of RMS-style jobs, valid for a single-fluid column: J = kappa * h * sqrt(k/phi);
   * Sw* = a (h sqrt(k/phi))^b; h sqrt(k/phi) = aInverse * Sw*^bInverse. {} for other functions.
   */
  simplifiedJ?: { kappa: number; a: number; b: number; aInverse: number; bInverse: number } | Record<string, never>;
}

export interface SatFitResult {
  function: SatFunctionId;
  predictor: 'J' | 'PC' | 'H';
  /** false when a given model was scored */
  fitted: boolean;
  curves: { sw: string; porosity: string; permeability: string | null };
  weighting: { samples: 'md' | 'tvd' | 'equal'; weightBy: 'thickness' | 'poreVolume' };
  counts: {
    /** samples passing the filter */
    samples: number;
    /** ...with Sw, porosity > 0 (and permeability > 0 for a J-function) */
    valid: number;
    /** ...that calibrate the function (above the contact by more than hMin, known rock type) */
    used: number;
    belowContact: number;
    noRockType: number;
    /** wells contributing calibrating samples */
    wells: number;
  };
  /** fluid regions with their contacts and calibrating sample counts */
  regions: { index: number; name: string; n: number; fwl: number | null; owc: number | null; goc: number | null }[];
  groups: SatFitGroup[];
  /** over all calibrating samples with a prediction */
  overall: SwStats;
  residuals: {
    /** bins of height above FWL (m) with equal sample counts */
    byHeight: { h0: number; h1: number; n: number; bias: number | null; rmse: number | null }[];
    /** decades of permeability (mD) */
    byPermeability: { k0: number; k1: number; n: number; bias: number | null; rmse: number | null }[];
    byWell: {
      well: string; n: number; bias: number | null; rmse: number | null;
      hcLog: number | null; hcPredicted: number | null; hcpvRatio: number | null;
    }[];
  };
  /** effect of the indicative vertical position uncertainty (TVDUNC) of the calibrating samples */
  position: {
    n: number;
    tvdUncP50: number | null;
    tvdUncP90: number | null;
    /** half the change of predicted Sw when a sample is moved up and down by its TVDUNC: mean and P90 */
    swSigmaMean: number | null;
    swSigmaP90: number | null;
    /** share of samples whose height above FWL is uncertain by more than 25 % */
    fractionHeightUncertain: number | null;
  };
  /** valid samples for the plots (calibrating or not, see `used`) */
  points: {
    nTotal: number;
    decimated: boolean;
    /** project well names; `well` indexes this list */
    wells: string[];
    well: Int16Array;
    md: Float32Array;
    tvdss: Float32Array;
    height: Float32Array;
    pc: Float32Array;
    /** the predictor (J, pc or height) */
    x: Float32Array;
    sw: Float32Array;
    swPredicted: Float32Array;
    porosity: Float32Array;
    permeability: Float32Array;
    /** rock type code (-1 = unknown) */
    rockType: Int32Array;
    /** 0 = at / below the FWL, 1 = oil leg, 2 = gas leg */
    phase: Uint8Array;
    /** 1 = calibrates the function */
    used: Uint8Array;
    /** hole inclination from vertical, degrees */
    inclination: Float32Array;
  };
  /** ready for sat_set_model and for the `model` parameter of the other endpoints */
  model: SaturationModelSpec;
  rockType: Required<RockTypeSpec> & { labels: { code: number; name: string }[] };
  fit: Required<SatFitOptions>;
  /**
   * Present when the filter has cutoffs on INCL or TVDUNC (and a fit was made): what they change.
   * `removedSamples` scores the samples the cutoffs remove against the function fitted with the
   * cutoffs - how far high-angle / poorly positioned data sit from the low-angle trend.
   */
  filterEffect: {
    cutoffs: { curve: string; min: number | null; max: number | null }[];
    nUsedWith: number;
    nUsedWithout: number;
    withCutoffs: SwStats;
    removedSamples: SwStats;
    /** the fit over everything (cutoffs dropped), and its parameters per group */
    withoutCutoffs: SwStats | null;
    groupsWithout: { code: number; label: string; fluid: string; n: number; params: SatParams | null; ok: boolean }[];
  } | null;
  /** the Sw curve and the porosity curve are on different porosity bases (total vs effective) */
  warnings: string[];
}

// ------------------------------------------------------------------ sat_well_profile

export interface SatWellProfileParams {
  well: string;
  /** default: the saved model */
  model?: SaturationModelSpec;
  contacts?: ContactsSpec;
  /** decides which samples are flagged `used`; the whole log is returned regardless */
  filter?: Filter;
  swCurve?: string;
  porosityCurve?: string;
  permeabilityCurve?: string;
  /** default 8000 (evenly thinned beyond that) */
  maxSamples?: number;
}

/** Every sample of the well (manual exclusions included), in MD order. */
export interface SatWellProfile {
  well: string;
  n: number;
  decimated: boolean;
  md: Float32Array;
  tvdss: Float32Array;
  /** log Sw (NaN where missing) */
  sw: Float32Array;
  /** function Sw: 1 at / below the contact and in non-reservoir rock, NaN where porosity / permeability is missing */
  swPredicted: Float32Array;
  height: Float32Array;
  pc: Float32Array;
  x: Float32Array;
  rockType: Int32Array;
  phase: Uint8Array;
  /** 1 = passes the filter and calibrates the function */
  used: Uint8Array;
  inclination: Float32Array;
  /** indicative 1-sigma vertical position uncertainty, m */
  tvdUncertainty: Float32Array;
  /** over the calibrating samples of this well */
  stats: SwStats;
  /** contacts of the fluid regions the well passes through (draw them on the track) */
  contacts: { region: string; fwl: number | null; owc: number | null; goc: number | null }[];
  curves: { sw: string; porosity: string; permeability: string | null };
}

// ------------------------------------------------------------------ sat_fwl_scan

export interface SatFwlScanParams extends SatFitSpecParams {
  /** scan each fluid region, or each well separately (to spot a block with another contact) */
  by?: 'region' | 'well';
  /** m TVDSS; default: from the deepest sample with Sw < 0.95 to 100 m below it */
  fwlMin?: number;
  fwlMax?: number;
  /** 5 .. 201, default 41 */
  steps?: number;
  /** hold the saved model fixed while the FWL moves (sharp minimum; needs a trusted function).
   *  Otherwise the functions are refitted (log-log) at every step. */
  fixedModel?: boolean;
  /** hold this model fixed */
  model?: SaturationModelSpec;
  filter?: Filter;
  contacts?: ContactsSpec;
}

export interface SatFwlScan {
  by: 'region' | 'well';
  mode: 'fixed' | 'refit';
  /** candidate free-water levels, m TVDSS */
  fwl: number[];
  units: {
    /** region or well name */
    name: string;
    currentFwl: number | null;
    /** Sw RMSE of the unit's samples at each candidate (null where not computable) */
    rmse: (number | null)[];
    nUsed: number[];
    bestFwl: number | null;
    bestRmse: number | null;
    /** the minimum is at an end of the range: the logs do not bracket the contact (or the unit is all water) */
    atEdge: boolean;
    /** valid samples of the unit */
    n: number;
  }[];
}

// ------------------------------------------------------------------ grid

export interface SatGridInputs {
  /** grid porosity property; default: the one linked to the model's porosity curve, else PORO / PHIT / PHIE / PHIF */
  porosity?: string;
  /** grid permeability property (needed by leverett_j and permeability-class rock types) */
  permeability?: string;
  /** discrete grid property holding the rock-type codes (rock typing by curve); default: linked to that curve */
  rockTypeProperty?: string;
  /**
   * 'cell' (default): pore-volume-weighted cell average - Sw integrated along vertical lines sampled across
   * the cell, split exactly at FWL / OWC / GOC; bulk x phi x (1 - Sw) is then the cell's exact hydrocarbon
   * pore volume. 'centre': Sw at the cell-centre depth (what a simulator honours from SWATINIT).
   * A cell average exported unchanged as SWATINIT loses, in the simulator, the hydrocarbon of FWL-cut cells
   * whose centre is below the FWL; simready_export's default swatinitMode 'conserve' corrects for that.
   */
  integration?: 'cell' | 'centre';
  model?: SaturationModelSpec;
  contacts?: ContactsSpec;
}

export type SatGridOutput = 'sw' | 'sg' | 'so' | 'shc' | 'height' | 'pc';

export interface SatGridPreviewParams extends SatGridInputs {
  /** give exactly one of `k` (1-based layer) or `section` */
  k?: number;
  section?: { axis: 'I' | 'J'; index: number };
  /** sw; sg / so = gas / oil saturation; shc = 1 - sw; height (m above FWL, cell centre); pc (bar, cell centre) */
  output?: SatGridOutput;
}

/** Statistics of the previewed / applied Sw over the active cells concerned (one count per cell). */
export interface SatGridSummary {
  nCells: number;
  nDefined: number;
  /** active cells left undefined (porosity / permeability missing, or a rock type without function) */
  nUndefined: number;
  /** cells whose centre is above the FWL */
  nAboveFwl: number;
  /** cells with Sw < 0.999 */
  nHydrocarbon: number;
  swMean: number | null;
  swMeanAboveFwl: number | null;
  swMin: number | null;
}

interface SatGridPreviewBase {
  output: SatGridOutput;
  integration: 'cell' | 'centre';
  /** grid origin [x0, y0]; layer quads are offsets from it */
  origin: [number, number];
  porosity: string;
  permeability: string | null;
  /** always describes Sw, whatever `output` is */
  summary: SatGridSummary;
  /**
   * Things to know about this saturation: total / effective porosity mismatch between the Sw curve, the
   * fitted porosity curve and the grid porosity; gas-cap treatment (see ContactsSpec.gasCapSw); Sw below
   * 0.05 on the grid with Swirr = 0.
   */
  warnings: string[];
}

/** One K layer: same geometry as grid_layer (one quad per column with a value). */
export interface SatGridLayerPreview extends SatGridPreviewBase {
  kind: 'layer';
  k: number;
  n: number;
  /** (n, 4, 2) x,y offsets from origin */
  quads: Float32Array;
  values: Float32Array;
  /** (n, 2) 1-based I, J */
  ij: Int32Array;
  valueRange: [number | null, number | null];
}

/** One I or J slice: cells as quads in (distance along the slice in m, TVDSS). */
export interface SatGridSectionPreview extends SatGridPreviewBase {
  kind: 'section';
  axis: 'I' | 'J';
  /** 1-based slice index */
  index: number;
  n: number;
  /** (n, 4, 2): top-near, top-far, bottom-far, bottom-near; [distance, depth] */
  quads: Float32Array;
  values: Float32Array;
  /** 1-based J (I-slice) or I (J-slice) of each quad */
  along: Int32Array;
  k: Int32Array;
  /** length of the slice, m */
  length: number;
  valueRange: [number | null, number | null];
}

export type SatGridPreview = SatGridLayerPreview | SatGridSectionPreview;

export interface SatGridApplyParams extends SatGridInputs {
  /** name of the Sw property to create or replace (default 'SW_SHF'); linked to the model's Sw curve */
  name?: string;
  /** optional companion properties to register, by name. `swl` = the function `swlHeight` m above the FWL
   *  in the oil leg, never above the cell's Sw: a connate saturation for SWL. */
  outputs?: Partial<Record<'sg' | 'so' | 'shc' | 'height' | 'pc' | 'swl', string>>;
  /** metres above the FWL at which `swl` is evaluated (required with outputs.swl; e.g. 300) */
  swlHeight?: number;
}

export interface SatGridApplyResult {
  /** property names registered, Sw first */
  created: string[];
  summary: SatGridSummary;
  grid: GridSummary;
  /**
   * Things to know about this saturation: total / effective porosity mismatch between the Sw curve, the
   * fitted porosity curve and the grid porosity; gas-cap treatment (see ContactsSpec.gasCapSw); Sw below
   * 0.05 on the grid with Swirr = 0.
   */
  warnings: string[];
}

export interface SatGridWellsParams extends SatGridInputs {
  filter?: Filter;
  swCurve?: string;
  porosityCurve?: string;
  permeabilityCurve?: string;
}

/** function vs log, model vs log, model vs function - statistics weighted by logged length in the cell. */
export interface SatWellTriple {
  /** function evaluated on the log samples and upscaled, against the blocked log Sw: the function's own misfit */
  function: SwStats;
  /** model Sw (function with the grid's properties) against the blocked log Sw: what a logs-vs-grid QC shows */
  grid: SwStats;
  /** model Sw against the upscaled function: what the property model and the grid's fluid regions add */
  gridVsFunction: SwStats;
}

/** `sat_grid_wells` result: one row per (well, cell) pair. */
export interface SatGridWells {
  /** how logs were upscaled; `saturation` describes the pore-volume weighting of Sw */
  method: Record<string, string>;
  location: { nSamples: number; nActive: number; nInactive: number; nOutside: number; nNoCoordinates: number };
  /** cells penetrated by wells */
  nCells: number;
  /** ...of wells that have the Sw curve there (the statistics use these) */
  nCellsWithLog: number;
  wells: string[];
  overall: SatWellTriple;
  /** the same over cells whose grid rock type equals that of the blocked logs */
  sameRockType: SatWellTriple & { nCells: number };
  byWell: (SatWellTriple & { well: string; nCells: number })[];
  cells: {
    well: Int16Array;
    i: Int32Array;
    j: Int32Array;
    k: Int32Array;
    /** dominant rock type of the log samples in the cell / rock type of the grid cell (-1 = unknown) */
    rockTypeLog: Int32Array;
    rockTypeGrid: Int32Array;
    tvdss: Float32Array;
    /** logged along-hole length in the cell, m */
    length: Float32Array;
    /** log Sw upscaled pore-volume weighted (sum DMD phi Sw / sum DMD phi); NaN where the well has no Sw */
    swLog: Float32Array;
    swFunction: Float32Array;
    swGrid: Float32Array;
    porosityLog: Float32Array;
    porosityGrid: Float32Array;
  };
  curves: { sw: string; porosity: string; permeability: string | null };
  properties: { porosity: string; permeability: string | null };
}

// ------------------------------------------------------------------ method map

export interface SaturationApi {
  sat_setup: { params: Record<string, never>; result: SatSetup };
  sat_set_contacts: { params: SatSetContactsParams; result: SatSetup };
  sat_set_model: { params: SatSetModelParams; result: SatSetup };
  sat_fit: { params: SatFitParams; result: SatFitResult };
  sat_well_profile: { params: SatWellProfileParams; result: SatWellProfile };
  sat_fwl_scan: { params: SatFwlScanParams; result: SatFwlScan };
  sat_grid_preview: { params: SatGridPreviewParams; result: SatGridPreview };
  sat_grid_apply: { params: SatGridApplyParams; result: SatGridApplyResult };
  sat_grid_wells: { params: SatGridWellsParams; result: SatGridWells };
}
