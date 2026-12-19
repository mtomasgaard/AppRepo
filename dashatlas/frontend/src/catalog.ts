/**
 * The plot catalog as plain JSON (ids, roles, options, sample bindings) for the engine and the
 * AI layer: `npm run catalog` writes dashatlas/dashatlas/plots.json. Built with Vite in SSR mode.
 */
import { PLOT_LIST } from '$lib/plots/registry';
import { GROUPS } from '$lib/plots/types';

export function catalog() {
  return {
    format: 'dashatlas-plots/1',
    groups: GROUPS.map(([id, name]) => ({ id, name })),
    widgets: [
      { kind: 'plot', blurb: 'Any plot of the library, bound to a dataset' },
      { kind: 'text', blurb: 'Markdown text: # heading, **bold**, - bullets; live values {{sum(col)}} on its dataset', fields: ['text'], options: { size: ['s', 'm', 'l', 'xl'], align: ['left', 'center', 'right'], valign: ['top', 'middle', 'bottom'] } },
      { kind: 'kpi', blurb: 'Hero number with sparkline (distinct counts categories, e.g. wells)', roles: [{ key: 'value', kind: 'any' }, { key: 'x', kind: 'numdate' }], options: { agg: ['sum', 'mean', 'max', 'min', 'count', 'distinct', 'median', 'last'], at: ['last', 'all'], format: ['auto', 'int', 'dec1', 'dec2', 'pct', 'compact'], delta: ['auto', 'off'] }, fields: ['unit', 'caption'] },
      { kind: 'table', blurb: 'Sortable table; click rows to mark', roles: [{ key: 'columns', kind: 'any', multi: true }] },
      { kind: 'crosstab', blurb: 'Category x category heat table', roles: [{ key: 'rows', kind: 'cat' }, { key: 'cols', kind: 'cat' }, { key: 'value', kind: 'num' }], options: { agg: ['sum', 'mean', 'max', 'min', 'count', 'distinct', 'median', 'last'] } },
      { kind: 'filter', blurb: 'Checklists and range sliders; filters are shared by column name', roles: [{ key: 'columns', kind: 'any', multi: true }] },
      { kind: 'image', blurb: 'A picture (data URI or URL): logo, photo, schematic', fields: ['image'], options: { fit: ['contain', 'cover'] } },
      { kind: 'section', blurb: 'A background panel that groups the tiles on it; never pushes tiles', fields: ['text'] },
    ],
    plots: PLOT_LIST.map((p) => ({
      id: p.id, name: p.name, group: p.group, blurb: p.blurb, interaction: p.interaction ?? 'xy',
      roles: p.roles.map((r) => ({ key: r.key, label: r.label, kind: r.kind, required: !!r.required, multi: !!r.multi })),
      second: p.second ? { label: p.second.label, grid: !!p.second.grid, roles: p.second.roles.map((r) => ({ key: r.key, label: r.label, kind: r.kind, required: !!r.required, multi: !!r.multi })) } : null,
      options: (p.options ?? []).map((o) => ({ key: o.key, label: o.label, type: o.type, default: o.default, ...(o.options ? { choices: o.options.map(([v]) => v) } : {}), ...(o.min !== undefined ? { min: o.min } : {}), ...(o.max !== undefined ? { max: o.max } : {}) })),
      sample: p.sample,
    })),
  };
}
