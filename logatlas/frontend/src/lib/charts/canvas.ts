/**
 * HiDPI canvas helpers for custom-drawn views (log tracks, maps, heatmaps).
 *
 *   const ctx = setupCanvas(canvas, width, height);   // CSS px; handles devicePixelRatio
 *   ctx.strokeStyle = theme.grid; ctx.lineWidth = 1;
 *   ctx.beginPath(); ctx.moveTo(crisp(x), 0); ctx.lineTo(crisp(x), height); ctx.stroke();
 *
 * Draw in CSS pixels; the transform scales to device pixels. Call setupCanvas again
 * on every resize (it resets the context state and clears the canvas).
 */

/** Size the backing store for the current devicePixelRatio and return a 2D context in CSS px. */
export function setupCanvas(canvas: HTMLCanvasElement, width: number, height: number): CanvasRenderingContext2D {
  const dpr = Math.max(1, window.devicePixelRatio || 1);
  const w = Math.max(1, Math.round(width * dpr));
  const h = Math.max(1, Math.round(height * dpr));
  if (canvas.width !== w) canvas.width = w;
  if (canvas.height !== h) canvas.height = h;
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  const ctx = canvas.getContext('2d')!;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return ctx;
}

/** Snap a coordinate to the pixel grid so 1px hairlines stay sharp. */
export function crisp(v: number): number {
  return Math.round(v) + 0.5;
}

/**
 * Draw a polyline through (xs[i], ys[i]) skipping NaN gaps (missing log samples break the line).
 * `ctx` must already have strokeStyle / lineWidth set; this calls stroke() once.
 */
export function strokeGappedLine(
  ctx: CanvasRenderingContext2D,
  n: number,
  x: (i: number) => number,
  y: (i: number) => number,
): void {
  ctx.beginPath();
  let pen = false;
  for (let i = 0; i < n; i++) {
    const px = x(i);
    const py = y(i);
    if (!Number.isFinite(px) || !Number.isFinite(py)) {
      pen = false;
      continue;
    }
    if (pen) ctx.lineTo(px, py);
    else ctx.moveTo(px, py);
    pen = true;
  }
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  ctx.stroke();
}

/** A filled marker with the 2px surface ring (palette rule for dots). */
export function ringedDot(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, fill: string, surface: string) {
  ctx.beginPath();
  ctx.arc(x, y, r + 2, 0, Math.PI * 2);
  ctx.fillStyle = surface;
  ctx.fill();
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.fillStyle = fill;
  ctx.fill();
}
