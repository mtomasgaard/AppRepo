<!--
  Observable Plot, house style. Sized by its container, re-rendered on resize,
  theme change and whenever reactive state read inside `plot` changes.

  <PlotFigure height={280} plot={(ctx) => ({
    x: { label: 'PHIT (v/v)', grid: true },
    y: { label: 'Count' },
    marks: [
      Plot.rectY(rows, Plot.binX({ y: 'count' }, { x: 'phit', fill: ctx.theme.cat[0], inset: 1 })),
      Plot.ruleY([0], { stroke: ctx.theme.axis }),
      Plot.tip(rows, Plot.pointerX(Plot.binX({ y: 'count' }, { x: 'phit' }))),
    ],
  })} />

  ctx = { width, height, theme (resolved colours), color: { categorical, sequential, diverging } }
  - `height` is the TOTAL height including the axis bands (no nested scrollbars);
    'fill' takes the container's height (give the parent a height / flex).
  - Colour: Plot's default schemes are NOT house colours. Always set colour scales via
    ctx.color.* (or ctx.theme.cat[i] for a single series).
  - Tooltips: use Plot's `tip` mark / `tip: true` channel option; styled by app.css.
  - `onvalue` receives the datum under the pointer (Plot pointer interaction), or null.
-->
<script lang="ts" module>
  import * as Plot from '@observablehq/plot';
  import type { ChartTheme } from './colors';

  export interface PlotContext {
    width: number;
    height: number;
    theme: ChartTheme;
    color: {
      /** categorical scale: domain values get slots 1..8 in order; the rest fold to gray */
      categorical: (domain: readonly (string | number)[], colors?: readonly string[]) => Plot.ScaleOptions;
      /** one-hue sequential scale (blue, or orange for a second simultaneous scale) */
      sequential: (opts?: { domain?: [number, number]; hue?: 'blue' | 'orange'; type?: 'linear' | 'log' | 'sqrt' }) => Plot.ScaleOptions;
      /** blue-gray-red diverging scale centred on `pivot` (default 0) */
      diverging: (opts?: { domain?: [number, number]; pivot?: number }) => Plot.ScaleOptions;
    };
  }
  export type PlotSpec = (ctx: PlotContext) => Plot.PlotOptions | null | undefined;
</script>

<script lang="ts">
  import { untrack } from 'svelte';
  import { chartTheme, diverging, sequential } from './colors';

  interface Props {
    plot: PlotSpec;
    height?: number | 'fill';
    /** fade while refetching (keep the previous render) */
    stale?: boolean;
    /** accessible description of the figure */
    label?: string;
    onvalue?: (value: unknown) => void;
    class?: string;
  }
  let { plot, height = 260, stale = false, label, onvalue, class: cls = '' }: Props = $props();

  let mount: HTMLDivElement;
  let width = $state(0);
  let boxH = $state(0);
  let failure = $state<string | null>(null);

  const h = $derived(height === 'fill' ? boxH : height);

  function makeCtx(w: number, hh: number): PlotContext {
    const theme = chartTheme();
    return {
      width: w,
      height: hh,
      theme,
      color: {
        categorical: (domain, colors) => ({
          type: 'ordinal',
          domain: [...domain],
          range: domain.map((_, i) => (colors ?? theme.cat)[i] ?? theme.other),
          unknown: theme.other,
        }),
        sequential: (o = {}) => ({
          type: o.type ?? 'linear',
          domain: o.domain,
          interpolate: sequential(o.hue ?? 'blue'),
          unknown: theme.other,
        }),
        diverging: (o = {}) => ({
          type: 'diverging',
          domain: o.domain,
          pivot: o.pivot ?? 0,
          interpolate: diverging(),
          symmetric: true,
          unknown: theme.other,
        }),
      },
    };
  }

  function houseStyle(opts: Plot.PlotOptions, ctx: PlotContext): Plot.PlotOptions {
    const t = ctx.theme;
    const axisDefaults = { labelArrow: 'none' as const, tickSize: 4 };
    return {
      marginTop: 14,
      marginRight: 16,
      marginBottom: 34,
      marginLeft: 52,
      ...opts,
      width: opts.width ?? ctx.width,
      height: opts.height ?? ctx.height,
      style: {
        fontFamily: t.fontFamily,
        fontSize: '11px',
        color: t.ink2,
        background: 'transparent',
        overflow: 'visible',
        ...(typeof opts.style === 'object' ? opts.style : {}),
      },
      x: { ...axisDefaults, ...opts.x },
      y: { ...axisDefaults, ...opts.y },
    };
  }

  $effect(() => {
    const w = width;
    const hh = h;
    if (w < 20 || hh < 20) return;
    const ctx = makeCtx(w, hh); // reads ui.theme -> re-render on theme flip
    let el: (SVGSVGElement | HTMLElement) | null = null;
    try {
      const opts = plot(ctx); // reads the caller's reactive data
      failure = null;
      if (!opts) {
        mount.replaceChildren();
        return;
      }
      el = Plot.plot(houseStyle(opts, ctx)) as SVGSVGElement | HTMLElement;
    } catch (e) {
      console.error('PlotFigure: plot spec failed', e);
      failure = (e as Error).message ?? String(e);
      mount.replaceChildren();
      return;
    }
    el.classList.add('la-plot');
    if (label) el.setAttribute('aria-label', label);
    const onInput = () => untrack(() => onvalue?.((el as unknown as { value: unknown }).value ?? null));
    if (onvalue) el.addEventListener('input', onInput);
    mount.replaceChildren(el);
    return () => {
      el?.removeEventListener('input', onInput);
    };
  });
</script>

<div
  class="plot-host {cls}"
  class:fill={height === 'fill'}
  class:stale
  bind:clientWidth={width}
  bind:clientHeight={boxH}
  style:height={height === 'fill' ? undefined : `${height}px`}
>
  <div class="mount" bind:this={mount}></div>
  {#if failure}<div class="fail">Chart could not be drawn: {failure}</div>{/if}
</div>

<style>
  .plot-host {
    position: relative;
    width: 100%;
    min-width: 0;
    transition: opacity 0.2s;
  }
  .plot-host.fill {
    flex: 1;
    min-height: 0;
    height: 100%;
  }
  .plot-host.stale {
    opacity: 0.55;
  }
  .mount {
    position: absolute;
    inset: 0;
  }
  .fail {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    padding: 12px;
  }
</style>
