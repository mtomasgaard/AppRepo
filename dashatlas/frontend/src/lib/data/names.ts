/**
 * Names a person reads for column names: `oil_rate` -> "Oil rate", `wct` -> "Water cut".
 * Names that hold a capital (log mnemonics GR, RHOB; "Net Pay") are the writer's own and stay.
 * A dataset can say its own: `title` in the column's metadata wins over this.
 * Plots, legends and tooltips show titles; bindings, formulas, filters and the agent use names.
 */
const WHOLE: Record<string, string> = {
  wct: 'Water cut', phi: 'Porosity', perm: 'Permeability', rf: 'Recovery factor', p_over_z: 'p/z',
  rocktype: 'Rock type', first_prod: 'First production', days_on: 'Days on stream', z: 'z', x: 'X', y: 'Y',
  net_pay: 'Net pay', frac_gradient: 'Fracture gradient', td_md: 'TD, MD', wct_last: 'Last water cut',
};
const WORD: Record<string, string> = {
  md: 'MD', tvd: 'TVD', tvdss: 'TVDSS', kb: 'KB', td: 'TD', gor: 'GOR', wor: 'WOR', glr: 'GLR', bhp: 'BHP', whp: 'WHP', thp: 'THP',
  stoiip: 'STOIIP', giip: 'GIIP', grv: 'GRV', ntg: 'N/G', eur: 'EUR', npv: 'NPV', irr: 'IRR', owc: 'OWC', goc: 'GOC', fwl: 'FWL', ip: 'IP',
  sw: 'Sw', so: 'So', sg: 'Sg', bo: 'Bo', bg: 'Bg', rs: 'Rs', gp: 'Gp', np: 'Np', wp: 'Wp', pc: 'Pc', krw: 'krw', kro: 'kro', krg: 'krg',
  kh: 'kh', kv: 'kv', cum: 'cumulative', avg: 'average', vsh: 'Vsh', x: 'X', y: 'Y', wct: 'water cut', phi: 'porosity', perm: 'permeability', inj: 'injection', res: 'reservoir', prod: 'production',
  frac: 'fracture', incl: 'inclination', pct: '%', qc: 'QC', id: 'ID', p10: 'P10', p50: 'P50', p90: 'P90',
};
/** words that belong before what they qualify: `oil_cum` -> "Cumulative oil" */
const LEAD: Record<string, string> = { cum: 'cumulative', avg: 'average', mean: 'mean', max: 'max', min: 'min', total: 'total' };

const cache = new Map<string, string>();

export function readable(name: string): string {
  const hit = cache.get(name);
  if (hit !== undefined) return hit;
  let out: string;
  if (/[A-Z]/.test(name) || !/^[a-z0-9_ ]+$/.test(name)) out = name;
  else if (WHOLE[name]) out = WHOLE[name];
  else {
    const words = name.split(/[_ ]+/).filter(Boolean);
    const last = words[words.length - 1];
    if (words.length > 1 && LEAD[last]) words.unshift(words.pop()!);
    // no vowel: an abbreviation (hcpv -> HCPV)
    const word = (w: string) => WORD[w] ?? (/^[b-df-hj-np-tv-xz]{2,5}$/.test(w) ? w.toUpperCase() : w);
    out = words.map((w, i) => (i === 0 && LEAD[w] ? LEAD[w] : word(w))).join(' ');
    // a unit-like or symbol word keeps its case (krw, Sw, MD)
    if (!WORD[words[0]] || /^[a-z]{4,}/.test(out)) out = out.charAt(0).toUpperCase() + out.slice(1);
    out ||= name;
  }
  cache.set(name, out);
  return out;
}

/** a column's title inside a sentence: "Sum of cumulative oil"; symbols and the writer's own names keep their case */
export function midTitle(c: { name: string; title?: string | null }): string {
  const t = c.title || c.name;
  return t !== c.name && /^[A-Z][a-z]{2,}(?![A-Za-z])/.test(t) && !/^\S+ [A-Z][a-z]{2,}/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t;
}

/** the titles of a dataset's columns; two columns that would read the same keep their names */
export function titlesOf(cols: readonly { name: string; title?: string | null }[]): Map<string, string> {
  const out = new Map(cols.map((c) => [c.name, c.title?.trim() || readable(c.name)]));
  const n = new Map<string, number>();
  for (const t of out.values()) n.set(t, (n.get(t) ?? 0) + 1);
  for (const [k, t] of out) if (n.get(t)! > 1) out.set(k, k);
  return out;
}
