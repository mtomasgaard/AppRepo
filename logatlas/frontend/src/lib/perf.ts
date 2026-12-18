/**
 * Performance settings of the UI: every threshold that trades speed against detail, in one
 * place. docs/performance-views.md ("Settings") says what each one trades and how to choose it
 * from the machine (CPU, software / hardware rendering, remote-display bandwidth, screen size)
 * and the data (wells, samples, grid cells). tests/e2e/perf.mjs records them with every result.
 *
 * Values are plain constants (no runtime switch): change them here and rebuild.
 */
export const PERF = {
  // ------------------------------------------------------------------ requests (createQuery)
  /** quiet time before a changed query is sent (the first request of a query goes at once), ms */
  queryDebounceMs: 120,
  /** the same for the linked-views marking evaluation and the marked-subset plots, ms */
  markingDebounceMs: 40,
  /** requests of one query in flight; newer ones wait and only the newest is sent (documents createQuery: fixed at 1, not read) */
  queryMaxInFlight: 1,
  /** while a brush is dragged, the marking is updated at most this often (ms) */
  brushLiveMs: 140,

  /** a loading veil adds the elapsed seconds once a first load has taken this long (ms) */
  elapsedAfterMs: 2000,

  // ------------------------------------------------------------------ Canvas 2D
  /**
   * Sub-paths per fill / stroke call when many shapes share a style (grid cells, coloured path
   * pieces). Skia's CPU rasteriser is far slower than linear in the sub-paths of ONE path:
   * 50,000 cells in one path 5.5 - 5.9 s, in paths of 500 0.15 s, of 100 0.07 s (measured).
   */
  canvasPathChunk: 128,

  // ------------------------------------------------------------------ map (Canvas 2D)
  /** a full map draw slower than this (ms) moves / scales the last bitmap while the view moves */
  mapSlowDrawMs: 12,
  /** the full map is redrawn this long (ms) after the view stopped moving */
  mapMotionRestMs: 140,
  /** curve values along hole: points closer than this (px) to the last drawn one are merged */
  mapSegmentMinPx: 1.5,

  // ------------------------------------------------------------------ 3D view (WebGL)
  /** drawing-buffer pixel ratio at rest when WebGL runs in software (no MSAA either) */
  view3dSoftwarePixelRatio: 1,
  /** pixel ratio while the camera moves under software rendering (fill rate ~ ratio squared) */
  view3dMotionPixelRatio: 0.5,
  /** full resolution again this long (ms) after the pointer is released */
  view3dMotionRestMs: 180,
  /**
   * points per along-hole curve for the whole 3D view (INCL, TVDUNC, the colouring curve):
   * per well this / wells, at least 100 (engine), never above the per-well caps (800 / 2,000).
   * 600 wells -> 400 per well; Drogon / Volve keep their per-well caps.
   */
  view3dCurvePoints: 240_000,
} as const;

export type PerfSettings = typeof PERF;
