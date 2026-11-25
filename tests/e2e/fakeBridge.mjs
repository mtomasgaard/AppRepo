/**
 * In-memory stand-in for `python -m logatlas --stdio`, for UI work while backend
 * endpoints are missing (`--fake` in shot.mjs / smoke.mjs).
 *
 * Implements ping, api_methods, app_info, open_sample, open_project, project_summary,
 * well_logs and export_csv with a plausible 12-well, 5-zone, 10-curve project that
 * conforms to frontend/src/lib/api/types.ts. Anything else answers with a user error.
 * Responses are envelope strings exactly like the real bridge (incl. `$nd` arrays).
 */

function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 2 ** 32;
  };
}

function nd(arr, dtype) {
  const buf = Buffer.from(arr.buffer, arr.byteOffset, arr.byteLength);
  return { $nd: { dtype, shape: [arr.length], b64: buf.toString('base64') } };
}

const ZONES = ['Draupne Fm.', 'Heather Fm.', 'Hugin Fm.', 'Sleipner Fm.', 'Skagerrak Fm.'];
const CURVES = [
  { name: 'GR', family: 'gr', unit: 'API', scale: 'linear', displayMin: 0, displayMax: 150, description: 'Gamma ray' },
  { name: 'PHIT', family: 'porosity', unit: 'v/v', scale: 'linear', displayMin: 0, displayMax: 0.35, description: 'Total porosity' },
  { name: 'SW', family: 'sw', unit: 'v/v', scale: 'linear', displayMin: 0, displayMax: 1, description: 'Water saturation' },
  { name: 'VSH', family: 'vsh', unit: 'v/v', scale: 'linear', displayMin: 0, displayMax: 1, description: 'Shale volume' },
  { name: 'KLOGH', family: 'perm', unit: 'mD', scale: 'log', displayMin: 0.01, displayMax: 10000, description: 'Horizontal permeability' },
  { name: 'RHOB', family: 'density', unit: 'g/cm3', scale: 'linear', displayMin: 1.95, displayMax: 2.95, description: 'Bulk density' },
  { name: 'NPHI', family: 'neutron', unit: 'v/v', scale: 'linear', displayMin: 0.45, displayMax: -0.15, description: 'Neutron porosity' },
  { name: 'RT', family: 'resistivity', unit: 'ohm.m', scale: 'log', displayMin: 0.2, displayMax: 2000, description: 'Deep resistivity' },
  { name: 'DT', family: 'sonic', unit: 'us/ft', scale: 'linear', displayMin: 140, displayMax: 40, description: 'Compressional slowness' },
  { name: 'FACIES', family: 'facies', unit: '', scale: 'linear', displayMin: null, displayMax: null, description: 'Facies' },
];
const FACIES = [
  { code: 0, name: 'Offshore shale' },
  { code: 1, name: 'Lower shoreface' },
  { code: 2, name: 'Upper shoreface' },
  { code: 3, name: 'Channel' },
];

function buildProject(id) {
  const r = rng(id === 'drogon' ? 7 : 42);
  const wells = [];
  const nW = 12;
  const zoneWells = ZONES.map(() => 0);
  let total = 0;
  for (let i = 0; i < nW; i++) {
    const name = `15/9-F-${i + 1}${i % 4 === 3 ? ' A' : ''}`;
    const x = 433000 + r() * 4500;
    const y = 6477000 + r() * 6000;
    const kb = 54;
    const top = 2400 + r() * 300;
    const hasLogs = i !== 9;
    const mdMin = hasLogs ? top : null;
    const mdMax = hasLogs ? top + 300 + r() * 500 : null;
    const nSamples = hasLogs ? Math.round(((mdMax - mdMin) / 0.15) * 1) : 0;
    total += nSamples;
    const curves = hasLogs ? CURVES.filter((c, k) => k < 5 || r() > 0.35).map((c) => c.name) : [];
    const firstZone = Math.floor(r() * 2);
    const lastZone = Math.min(ZONES.length - 1, firstZone + 2 + Math.floor(r() * 3));
    const zones = hasLogs ? ZONES.slice(firstZone, lastZone + 1) : [];
    zones.forEach((z) => zoneWells[ZONES.indexOf(z)]++);
    const incl = i % 3 === 0 ? 2 + r() * 5 : 25 + r() * 50;
    const curveSamples = Object.fromEntries(curves.map((c) => [c, Math.round(nSamples * (0.55 + r() * 0.45))]));
    wells.push({
      name,
      x,
      y,
      kb,
      mdMin,
      mdMax,
      tvdssMin: hasLogs ? mdMin * 0.93 - kb : null,
      tvdssMax: hasLogs ? mdMax * (incl > 20 ? 0.8 : 0.97) - kb : null,
      nSamples,
      curves,
      curveSamples,
      zones,
      tops: zones.map((z, k) => ({ name: z, md: top + k * 90, tvdss: (top + k * 90) * 0.93 - kb, x, y })),
      maxInclination: incl,
      meta: { field: 'Fake field', operator: 'Test' },
    });
  }
  const curves = CURVES.map((c) => {
    const carriers = wells.filter((w) => w.curves.includes(c.name));
    return {
      ...c,
      kind: c.name === 'FACIES' ? 'discrete' : 'continuous',
      codes: c.name === 'FACIES' ? FACIES : [],
      nWells: carriers.length,
      nSamples: carriers.reduce((s, w) => s + w.curveSamples[c.name], 0),
      min: c.displayMin,
      max: c.displayMax,
      mean: c.displayMin != null ? (c.displayMin + c.displayMax) / 2 : null,
    };
  });
  const xs = wells.map((w) => w.x);
  const ys = wells.map((w) => w.y);
  const outline = { x: [], y: [] };
  for (let a = 0; a <= 32; a++) {
    const t = (a / 32) * Math.PI * 2;
    outline.x.push(435300 + Math.cos(t) * 3200 + Math.sin(3 * t) * 300);
    outline.y.push(6480000 + Math.sin(t) * 4200);
  }
  return {
    name: id === 'drogon' ? 'Drogon (fake)' : 'Volve (fake)',
    path: `/fake/${id}`,
    description: 'Synthetic stand-in project served by tests/e2e/fakeBridge.mjs.',
    attribution: 'Fake data for UI development - not real wells.',
    crs: 'ED50 / UTM zone 31N',
    wells,
    curves,
    zones: ZONES.map((name, code) => ({ code, name, color: null, nWells: zoneWells[code] })),
    focusZones: ['Hugin Fm.', 'Sleipner Fm.'],
    bounds: {
      xmin: Math.min(...xs),
      xmax: Math.max(...xs),
      ymin: Math.min(...ys),
      ymax: Math.max(...ys),
      zmin: 2300,
      zmax: 3300,
    },
    polylines: [
      { name: 'Field outline', closed: true, x: nd(Float64Array.from(outline.x), 'f8'), y: nd(Float64Array.from(outline.y), 'f8') },
    ],
    grid: null,
    warnings: [
      'Well 15/9-F-10 has no log curves; it is shown on the map only.',
      'Skipped file F-13_raw.las: unknown depth unit "ft?".',
    ],
    _total: total,
  };
}

function wellLogs(projectObj, well) {
  const w = projectObj.wells.find((x) => x.name === well);
  if (!w || !w.mdMin) throw userError(`Well ${well} has no logs.`);
  const n = Math.min(2000, w.nSamples);
  const r = rng(n);
  const md = new Float32Array(n);
  const tvdss = new Float32Array(n);
  const zone = new Int16Array(n);
  const curves = {};
  for (const c of w.curves) curves[c] = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    md[i] = w.mdMin + ((w.mdMax - w.mdMin) * i) / (n - 1);
    tvdss[i] = w.tvdssMin + ((w.tvdssMax - w.tvdssMin) * i) / (n - 1);
    const zi = Math.min(w.zones.length - 1, Math.floor((i / n) * w.zones.length));
    zone[i] = ZONES.indexOf(w.zones[zi]);
    const sand = Math.sin(i / 37) + r() * 0.6;
    for (const c of w.curves) {
      const v = {
        GR: 60 - sand * 35,
        PHIT: 0.15 + sand * 0.06,
        SW: 0.5 - sand * 0.2,
        VSH: 0.4 - sand * 0.25,
        KLOGH: 10 ** (1 + sand * 1.2),
        RHOB: 2.4 - sand * 0.1,
        NPHI: 0.25 - sand * 0.06,
        RT: 10 ** (0.8 + sand * 0.7),
        DT: 85 + sand * 10,
        FACIES: sand > 0.6 ? 3 : sand > 0.2 ? 2 : sand > -0.3 ? 1 : 0,
      }[c];
      curves[c][i] = i % 211 < 4 ? NaN : v;
    }
  }
  return {
    well,
    md: nd(md, 'f4'),
    tvdss: nd(tvdss, 'f4'),
    x: nd(new Float64Array(n).fill(w.x), 'f8'),
    y: nd(new Float64Array(n).fill(w.y), 'f8'),
    zone: nd(zone, 'i2'),
    curves: Object.fromEntries(Object.entries(curves).map(([k, a]) => [k, nd(a, 'f4')])),
    tops: w.tops,
    zoneIntervals: [],
    decimated: n < w.nSamples,
  };
}

function userError(message) {
  const e = new Error(message);
  e.kind = 'user';
  return e;
}

export function createFakeBridge({ startupSample = null } = {}) {
  let current = null;
  const samples = [
    { id: 'volve', name: 'Volve', description: 'Equinor Volve field, North Sea - fake stand-in.', available: true, hasGrid: false },
    { id: 'drogon', name: 'Drogon', description: 'Synthetic Equinor Drogon field - fake stand-in.', available: true, hasGrid: true },
  ];
  const strip = (p) => {
    if (!p) return p;
    const { _total, ...rest } = p;
    return rest;
  };
  const methods = {
    ping: ({ echo } = {}) => ({ pong: true, echo: echo ?? null, version: 'fake' }),
    api_methods: () =>
      Object.fromEntries(Object.keys(methods).map((m) => [m, { params: [], cache: false, doc: 'fake' }])),
    app_info: () => ({
      version: '0.1.0-fake',
      samples,
      capabilities: { grid: true, dialogs: false },
      startup: { project: null, sample: startupSample },
      project: strip(current),
    }),
    open_sample: ({ id }) => {
      if (!samples.some((s) => s.id === id)) throw userError(`Unknown sample ${id}.`);
      current = buildProject(id);
      return strip(current);
    },
    open_project: ({ path }) => {
      throw userError(`No project found at ${path}: the fake bridge only serves samples.`);
    },
    project_summary: () => {
      if (!current) throw userError('No project is open.');
      return strip(current);
    },
    well_logs: ({ well }) => {
      if (!current) throw userError('No project is open.');
      return wellLogs(current, well);
    },
    export_csv: ({ defaultName }) => ({ path: `/tmp/${defaultName || 'export.csv'}` }),
    pick_path: () => ({ paths: [] }),
  };

  return {
    /** same contract as the stdio bridge: returns a JSON envelope string */
    async call(method, paramsJson) {
      const t0 = Date.now();
      try {
        const fn = methods[method];
        if (!fn) throw userError(`Unknown API method '${method}' (fake bridge).`);
        const result = fn(paramsJson ? JSON.parse(paramsJson) : {});
        return JSON.stringify({ ok: true, ms: Date.now() - t0, result });
      } catch (e) {
        return JSON.stringify({
          ok: false,
          error: { kind: e.kind ?? 'internal', message: e.message, trace: e.kind ? null : e.stack },
        });
      }
    },
    close() {},
    pid: null,
  };
}
