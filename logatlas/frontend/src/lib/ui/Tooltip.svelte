<!--
  HTML tooltip for canvas / SVG charts. Place it inside the chart's positioned
  container (position: relative) and feed it pointer coordinates relative to it.

  <div class="plot" style="position: relative" onpointermove={...} onpointerleave={() => (tip = null)}>
    <canvas ...></canvas>
    <Tooltip x={tip?.x} y={tip?.y} open={!!tip} title={tip?.well}
             rows={[{ label: 'PHIT', value: fmt.num(v), color: curveColor('PHIT') }]} />
  </div>

  Rows: value leads (strong), label follows; `color` draws a short line key
  (`key: 'dot' | 'rect'` for point / area marks). Or pass `children` for custom content.
  The tooltip flips to stay inside the container and never takes pointer events.
-->
<script lang="ts" module>
  export interface TipRow {
    label: string;
    value: string;
    color?: string;
    key?: 'line' | 'dot' | 'rect';
  }
</script>

<script lang="ts">
  import type { Snippet } from 'svelte';

  interface Props {
    x?: number;
    y?: number;
    open?: boolean;
    title?: string;
    subtitle?: string;
    rows?: TipRow[];
    children?: Snippet;
  }
  let { x = 0, y = 0, open = false, title, subtitle, rows = [], children }: Props = $props();

  let el = $state<HTMLDivElement>();
  let w = $state(0);
  let h = $state(0);
  const OFFSET = 14;

  const pos = $derived.by(() => {
    const parent = el?.offsetParent as HTMLElement | null;
    const pw = parent?.clientWidth ?? Infinity;
    const ph = parent?.clientHeight ?? Infinity;
    let left = x + OFFSET;
    let top = y + OFFSET;
    if (left + w > pw - 4) left = x - OFFSET - w;
    if (top + h > ph - 4) top = y - OFFSET - h;
    return { left: Math.max(4, left), top: Math.max(4, top) };
  });
</script>

<div
  class="tip"
  class:open
  bind:this={el}
  bind:clientWidth={w}
  bind:clientHeight={h}
  style:left="{pos.left}px"
  style:top="{pos.top}px"
  role="tooltip"
>
  {#if title}<div class="title">{title}</div>{/if}
  {#if subtitle}<div class="subtitle">{subtitle}</div>{/if}
  {#if rows.length}
    <table>
      <tbody>
        {#each rows as r, i (i)}
          <tr>
            <td class="key">
              {#if r.color}<span class="k {r.key ?? 'line'}" style:background={r.color}></span>{/if}
            </td>
            <td class="v num">{r.value}</td>
            <td class="l">{r.label}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}
  {#if children}{@render children()}{/if}
</div>

<style>
  .tip {
    position: absolute;
    z-index: 40;
    pointer-events: none;
    min-width: 96px;
    max-width: 300px;
    padding: 7px 10px;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    box-shadow: var(--shadow-pop);
    font-size: var(--fs-sm);
    color: var(--ink);
    opacity: 0;
    visibility: hidden;
    transition: opacity 0.08s;
    white-space: nowrap;
  }
  .tip.open {
    opacity: 1;
    visibility: visible;
  }
  .title {
    font-weight: 600;
  }
  .subtitle {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .title + table,
  .subtitle + table {
    margin-top: 4px;
  }
  table {
    border-collapse: collapse;
  }
  td {
    padding: 1px 0;
    vertical-align: middle;
  }
  .key {
    width: 16px;
  }
  .k {
    display: block;
  }
  .k.line {
    width: 10px;
    height: 2px;
    border-radius: 1px;
  }
  .k.dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
  }
  .k.rect {
    width: 10px;
    height: 10px;
    border-radius: 2px;
  }
  .v {
    font-weight: 600;
    text-align: right;
    padding-right: 8px;
  }
  .l {
    color: var(--ink-2);
  }
</style>
