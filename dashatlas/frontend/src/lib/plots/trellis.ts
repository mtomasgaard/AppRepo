/**
 * Trellis for every plot: the same plot once per category of a column (small multiples), as
 * Spotfire's trellis. Each panel is the plot's own model on that category's rows; panels share
 * one legend at the top (frame() hands its items over through `theme.legendSink`), hover and
 * marking go to the panel under the pointer. Each panel scales to its own data.
 */
import { midTitle } from '$lib/data/names';
import { rowsBy } from '$lib/data/stats';
import type { Column } from '$lib/data/types';
import { codesOf } from './basic';
import { clip, drawLegend, drawModel, FONT, FONT_B, legendHeight, message, type LegendItem } from './kit';
import type { Hit, Model, PlotCtx, PlotDef, Selection } from './types';

export const TRELLIS_MAX = 24;
const GAP = 12;
const TITLE_H = 18;

interface Panel {
  name: string;
  model: Model;
  x: number;
  y: number;
  w: number;
  h: number;
}

/** columns × rows for n panels in w × h, panels near 1.4 : 1 */
export function trellisGrid(n: number, w: number, h: number): [number, number] {
  let best: [number, number] = [n, 1], bs = Infinity;
  for (let c = 1; c <= n; c++) {
    const r = Math.ceil(n / c);
    const pw = (w - (c - 1) * GAP) / c, ph = (h - (r - 1) * GAP) / r - TITLE_H;
    if (pw < 40 || ph < 30) continue;
    const s = Math.abs(Math.log(pw / ph / 1.4)) + (r * c - n) * 0.05;
    if (s < bs) (bs = s), (best = [c, r]);
  }
  return best;
}

export function trellis(def: PlotDef, ctx: PlotCtx, by: Column): Model {
  const codes = codesOf(by, ctx.rows);
  const groups = rowsBy(ctx.rows, by);
  const shown = codes.slice(0, TRELLIS_MAX);
  const more = codes.length - shown.length;
  // the shared legend: the longest panel legend in its own order (the plot's slot order), then the rest
  const lists: LegendItem[][] = [];
  const sink = (list: LegendItem[]) => void lists.push(list);
  const merged = () => {
    const out = new Map<string, LegendItem>();
    for (const l of [...lists].sort((a, b) => b.length - a.length)) for (const it of l) if (!out.has(it.label)) out.set(it.label, it);
    return [...out.values()];
  };
  const theme = { ...ctx.theme, legendSink: sink };
  const panels: Panel[] = shown.map((k) => {
    const rows = Int32Array.from(groups.get(k) ?? []);
    // stat references per panel (each panel's own mean / P50)
    const pt = theme.refData ? { ...theme, refData: { cols: theme.refData.cols, rows } } : theme;
    return { name: by.labels![k], x: 0, y: 0, w: 0, h: 0, model: def.build({ ...ctx, rows, theme: pt }) };
  });
  let measured = false;
  const th = ctx.theme;
  const at = (px: number, py: number) => panels.find((p) => px >= p.x && px <= p.x + p.w && py >= p.y && py <= p.y + p.h);
  return {
    draw(g, w, h, view) {
      if (!panels.length) return message(g, w, h, th, `No ${midTitle(by)} in view`);
      // the legend items are known once the panels have drawn: measure them once, off screen
      if (!measured) {
        const off = document.createElement('canvas').getContext('2d');
        if (off) for (const p of panels) if (!p.model.empty) drawModel(p.model, off, Math.max(60, w / 2), Math.max(60, h / 2), view);
        measured = true;
      }
      const legend = merged();
      lists.length = 0;
      const lh = legend.length > 1 ? legendHeight(g, w, legend) : 0;
      const top = lh ? lh + 6 : 0;
      const bottom = more > 0 ? 16 : 0;
      const [nc, nr] = trellisGrid(panels.length, w, h - top - bottom);
      const pw = (w - (nc - 1) * GAP) / nc;
      const ph = (h - top - bottom - (nr - 1) * GAP) / nr;
      panels.forEach((p, i) => {
        const c = i % nc, r = Math.floor(i / nc);
        p.x = Math.round(c * (pw + GAP));
        p.y = Math.round(top + r * (ph + GAP)) + TITLE_H;
        p.w = Math.floor(pw);
        p.h = Math.floor(ph - TITLE_H);
        g.font = FONT_B;
        g.fillStyle = th.ink;
        g.textAlign = 'left';
        g.textBaseline = 'middle';
        const nm = clip(g, p.name, p.w - 8);
        g.fillText(nm, p.x + 4, p.y - TITLE_H / 2 + 1);
        if (p.model.badge) {
          const x = p.x + 4 + g.measureText(nm).width;
          g.font = FONT;
          g.fillStyle = th.ink2;
          g.fillText(clip(g, ` · ${p.model.badge}`, p.x + p.w - 4 - x), x, p.y - TITLE_H / 2 + 1);
        }
        g.save();
        g.translate(p.x, p.y);
        g.beginPath();
        g.rect(0, 0, p.w, p.h);
        g.clip();
        if (p.model.empty) message(g, p.w, p.h, th, p.model.empty, false);
        else drawModel(p.model, g, p.w, p.h, view);
        g.restore();
      });
      if (legend.length > 1) drawLegend(g, w, th, legend, null, 4);
      if (more > 0) {
        g.font = FONT;
        g.fillStyle = th.ink3;
        g.textAlign = 'right';
        g.textBaseline = 'bottom';
        g.fillText(`+${more} more in ${midTitle(by)} not shown (filter to choose)`, w - 4, h - 2);
      }
    },
    hit(px, py): Hit | null {
      const p = at(px, py);
      const hit = p?.model.hit?.(px - p.x, py - p.y);
      if (!p || !hit) return null;
      return { ...hit, x: hit.x + p.x, y: hit.y + p.y, title: hit.title ? `${p.name} · ${hit.title}` : p.name };
    },
    pick(sel: Selection) {
      const out: number[] = [];
      for (const p of panels) {
        if (!p.model.pick) continue;
        const local: Selection = sel.kind === 'rect'
          ? { kind: 'rect', x0: sel.x0 - p.x, y0: sel.y0 - p.y, x1: sel.x1 - p.x, y1: sel.y1 - p.y }
          : { kind: 'poly', pts: sel.pts.map(([x, y]) => [x - p.x, y - p.y] as [number, number]) };
        // only the part of the selection over this panel
        if (sel.kind === 'rect') {
          const x0 = Math.max(Math.min(sel.x0, sel.x1), p.x), x1 = Math.min(Math.max(sel.x0, sel.x1), p.x + p.w);
          const y0 = Math.max(Math.min(sel.y0, sel.y1), p.y), y1 = Math.min(Math.max(sel.y0, sel.y1), p.y + p.h);
          if (x1 <= x0 || y1 <= y0) continue;
          Object.assign(local, { x0: x0 - p.x, y0: y0 - p.y, x1: x1 - p.x, y1: y1 - p.y });
        }
        const rows = p.model.pick(local);
        if (rows) for (let i = 0; i < rows.length; i++) out.push(rows[i]);
      }
      return out;
    },
  };
}
