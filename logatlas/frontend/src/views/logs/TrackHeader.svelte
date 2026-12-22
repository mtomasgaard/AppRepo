<!--
  Header of one log track: per curve a line key, name, unit and the edge values of its scale
  (lin/log). Clicking the header opens the track editor (scales, fills, curves, order).
-->
<script lang="ts">
  import type { CurveInfo } from '$lib/api/types';
  import { codeColor, curveColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Icon from '$lib/ui/Icon.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Button from '$lib/ui/Button.svelte';
  import { keepInViewport } from '$lib/ui/popover';
  import { sameScale } from './draw';
  import { defaultCurve, FILL_LABEL, type FillMode, type Track, type TrackCurve } from './tracks';

  interface Props {
    track: Track;
    width: number;
    /** curves the current well carries */
    present: Set<string>;
    curves: CurveInfo[];
    cutoffCurves: Set<string>;
    first: boolean;
    last: boolean;
    onchange: (t: Track) => void;
    onremove: () => void;
    onmove: (dir: -1 | 1) => void;
  }
  let { track, width, present, curves, cutoffCurves, first, last, onchange, onremove, onmove }: Props = $props();

  let open = $state(false);
  let btn = $state<HTMLButtonElement>();
  let pop = $state<HTMLDivElement>();
  let pos = $state({ left: 0, top: 0 });

  const info = (name: string) => curves.find((c) => c.name === name);
  const addable = $derived(
    track.kind === 'discrete'
      ? []
      : curves.filter((c) => c.kind === 'continuous' && !track.curves.some((tc) => tc.curve === c.name)),
  );
  const hasDN = $derived(
    track.curves.some((tc) => info(tc.curve)?.family === 'density') &&
      track.curves.some((tc) => info(tc.curve)?.family === 'neutron'),
  );

  function toggle() {
    if (!open && btn) {
      const r = btn.getBoundingClientRect();
      pos = { left: r.left, top: r.bottom + 4 };
    }
    open = !open;
  }
  function outside(e: PointerEvent) {
    if (!open) return;
    const t = e.target as Node;
    if (pop?.contains(t) || btn?.contains(t)) return;
    // native <select> dropdowns report the document as target in some engines
    if (t === document.documentElement) return;
    open = false;
  }

  function patchCurve(i: number, patch: Partial<TrackCurve>) {
    const next = track.curves.map((tc, k) => (k === i ? { ...tc, ...patch } : tc));
    onchange({ ...track, curves: next });
  }
  function removeCurve(i: number) {
    const next = track.curves.filter((_, k) => k !== i);
    if (!next.length) {
      open = false;
      onremove();
      return;
    }
    onchange({ ...track, curves: next, crossover: track.crossover && next.length > 1 });
  }
  function addCurve(name: string) {
    const ci = info(name);
    if (!ci) return;
    let tc = defaultCurve(ci);
    // a curve of the same family/unit joins the track's scale; otherwise it brings its own
    const host = track.curves.find((h) => info(h.curve)?.family === ci.family);
    if (host) tc = { ...host, curve: ci.name, fill: 'none' };
    const next = [...track.curves, tc];
    const dn =
      next.some((c) => info(c.curve)?.family === 'density') && next.some((c) => info(c.curve)?.family === 'neutron');
    onchange({ ...track, curves: next, crossover: track.crossover || dn });
  }
  function fillOptions(): { value: FillMode; label: string }[] {
    return (Object.keys(FILL_LABEL) as FillMode[]).map((k) => ({ value: k, label: FILL_LABEL[k] }));
  }
  function codesPresent(tc: TrackCurve) {
    return info(tc.curve)?.codes ?? [];
  }
  /** compact unit text for narrow headers: deg -> °, ohm.m -> Ω·m, g/cm3 -> g/cm³ */
  function shortUnit(u: string): string {
    const m: Record<string, string> = { deg: '°', degrees: '°', 'ohm.m': 'Ω·m', ohmm: 'Ω·m', 'ohm-m': 'Ω·m', 'g/cm3': 'g/cm³', 'g/cc': 'g/cm³', 'us/ft': 'µs/ft' };
    return m[u.toLowerCase()] ?? u;
  }
</script>

<svelte:window onpointerdown={outside} onkeydown={(e) => e.key === 'Escape' && (open = false)} />

<button
  type="button"
  class="head"
  class:open
  style:width="{width}px"
  bind:this={btn}
  onclick={toggle}
  aria-haspopup="dialog"
  aria-expanded={open}
  title="Edit track: scales, fills, curves"
>
  {#each track.curves as tc, i (tc.curve)}
    {@const ci = info(tc.curve)}
    {@const missing = !present.has(tc.curve)}
    <div class="curve" class:missing>
      {#if track.kind === 'discrete'}
        <div class="name-row">
          <span class="swatches">
            {#each codesPresent(tc).slice(0, Math.max(0, Math.min(8, Math.floor((width - 20 - 8.5 * tc.curve.length) / 9)))) as c (c.code)}<i style:background={codeColor(tc.curve, c.code)}></i>{/each}
          </span>
          <span class="cname">{tc.curve}</span>
        </div>
        <div class="scale-row"><span class="muted">{missing ? 'not logged' : 'discrete codes'}</span></div>
      {:else}
        <div class="name-row">
          <span class="cname">{tc.curve}</span>
          {#if ci?.unit}<span class="unit" title={ci.unit}>{shortUnit(ci.unit)}</span>{/if}
          {#if cutoffCurves.has(tc.curve)}<span class="badge" title="A global-filter cutoff applies to this curve (dashed line)">cut</span>{/if}
        </div>
        <svg class="key" width="100%" height="4" aria-hidden="true">
          <line
            x1="0"
            x2="100%"
            y1="2"
            y2="2"
            stroke={curveColor(ci ?? tc.curve)}
            stroke-width="2"
            stroke-dasharray={i > 0 && sameScale(track.curves[0], tc) ? '5 2' : undefined}
          />
        </svg>
        <div class="scale-row num">
          {#if missing}
            <span class="muted wide" title="This curve is not logged in the selected well">not logged</span>
          {:else}
            <span>{fmt.num(tc.left)}</span>
            <span class="lin">{tc.log ? 'log' : ''}</span>
            <span>{fmt.num(tc.right)}</span>
          {/if}
        </div>
      {/if}
    </div>
  {/each}
  {#if track.crossover && hasDN}
    <div class="xover"><i></i>crossover</div>
  {/if}
  <span class="edit"><Icon name="chevronDown" size={12} /></span>
</button>

{#if open}
  <div
    class="pop"
    role="dialog"
    aria-label="Track settings"
    bind:this={pop}
    style:left="{pos.left}px"
    style:top="{pos.top}px"
    use:keepInViewport
  >
    {#each track.curves as tc, i (tc.curve)}
      {@const ci = info(tc.curve)}
      <div class="ed">
        <div class="ed-head">
          <strong>{tc.curve}</strong>
          <span class="muted">{ci?.description || ci?.family}{ci?.unit ? ` · ${ci.unit}` : ''}</span>
          <IconButton icon="x" size="sm" label="Remove {tc.curve} from this track" onclick={() => removeCurve(i)} />
        </div>
        {#if track.kind === 'curves'}
          <div class="ed-row">
            <NumberField
              label="Left"
              value={tc.left}
              width="78px"
              onchange={(v) => v != null && (!tc.log || v > 0) && patchCurve(i, { left: v })}
            />
            <NumberField
              label="Right"
              value={tc.right}
              width="78px"
              onchange={(v) => v != null && (!tc.log || v > 0) && patchCurve(i, { right: v })}
            />
            <IconButton
              icon="refresh"
              size="sm"
              label="Swap left and right (reverse the scale)"
              onclick={() => patchCurve(i, { left: tc.right, right: tc.left })}
            />
          </div>
          <div class="ed-row">
            <Toggle
              label="Log scale"
              checked={tc.log}
              onchange={(c) =>
                patchCurve(i, c ? { log: true, left: tc.left > 0 ? tc.left : 0.1, right: tc.right > 0 ? tc.right : 1000 } : { log: false })}
            />
            <Select
              label="Fill"
              value={tc.fill}
              options={fillOptions()}
              onchange={(v) => patchCurve(i, { fill: v, cut: tc.cut ?? (tc.left + tc.right) / 2 })}
            />
            {#if tc.fill === 'cutLow' || tc.fill === 'cutHigh'}
              <NumberField label="at" value={tc.cut} width="70px" onchange={(v) => patchCurve(i, { cut: v })} />
            {/if}
          </div>
        {:else}
          <ul class="codes">
            {#each codesPresent(tc) as c (c.code)}
              <li><i style:background={codeColor(tc.curve, c.code)}></i>{c.name} <span class="muted">({c.code})</span></li>
            {/each}
          </ul>
        {/if}
      </div>
    {/each}
    {#if hasDN}
      <div class="ed-row">
        <Toggle label="Shade density–neutron crossover" checked={track.crossover} onchange={(c) => onchange({ ...track, crossover: c })} />
      </div>
    {/if}
    <div class="ed-foot">
      {#if addable.length}
        <Select
          label="Add curve"
          hideLabel
          value=""
          options={[{ value: '', label: 'Add curve to track…' }, ...addable.map((c) => ({ value: c.name, label: `${c.name}${c.unit ? ` (${c.unit})` : ''}` }))]}
          onchange={(v) => v && addCurve(v)}
        />
      {/if}
      <span class="spacer"></span>
      <IconButton icon="chevronRight" label="Move track left" class="flip" disabled={first} onclick={() => onmove(-1)} />
      <IconButton icon="chevronRight" label="Move track right" disabled={last} onclick={() => onmove(1)} />
      <Button size="sm" variant="ghost" icon="x" onclick={() => { open = false; onremove(); }}>Remove track</Button>
    </div>
  </div>
{/if}

<style>
  .head {
    position: relative;
    display: flex;
    flex-direction: column;
    justify-content: flex-end;
    gap: 2px;
    height: 100%;
    padding: 4px 6px 4px;
    border: 0;
    border-right: 1px solid var(--axis);
    background: transparent;
    color: var(--ink);
    text-align: left;
    cursor: pointer;
    flex: none;
    min-width: 0;
    overflow: hidden;
  }
  .head:hover,
  .head.open {
    background: var(--surface-hover);
  }
  .curve {
    padding-bottom: 1px;
  }
  .curve.missing {
    opacity: 0.6;
  }
  .name-row {
    display: flex;
    align-items: baseline;
    justify-content: center;
    gap: 4px;
    min-width: 0;
    font-size: var(--fs-sm);
    line-height: 16px;
  }
  .key {
    display: block;
  }
  .cname {
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  /* the curve name keeps its width; the unit gives way first (UX-20) */
  .cname {
    flex: 0 0 auto;
    max-width: 100%;
  }
  .unit {
    flex: 0 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    white-space: nowrap;
  }
  .badge {
    padding: 0 4px;
    border: 1px dashed var(--ink-2);
    border-radius: 3px;
    color: var(--ink-2);
    font-size: 10px;
    line-height: 13px;
  }
  .scale-row {
    display: flex;
    justify-content: space-between;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 14px;
  }
  .lin {
    font-style: italic;
  }
  .wide {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .swatches {
    display: inline-flex;
    gap: 1px;
  }
  .swatches i,
  .codes i,
  .xover i {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 2px;
  }
  .xover {
    display: flex;
    align-items: center;
    gap: 4px;
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .xover i {
    background: color-mix(in srgb, #e0a800 55%, transparent);
  }
  .edit {
    position: absolute;
    top: 3px;
    right: 4px;
    color: var(--ink-3);
  }
  .head:hover .edit {
    color: var(--ink-2);
  }
  .pop {
    position: fixed;
    z-index: 30;
    width: 340px;
    padding: 10px 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .ed {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding-bottom: 10px;
    border-bottom: 1px solid var(--border);
  }
  .ed-head {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .ed-head .muted {
    flex: 1;
    min-width: 0;
    font-size: var(--fs-sm);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ed-row {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .ed-foot {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .spacer {
    flex: 1;
  }
  .codes {
    list-style: none;
    margin: 0;
    padding: 0;
    columns: 2;
    font-size: var(--fs-sm);
  }
  .codes li {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  :global(.ibtn.flip) {
    transform: scaleX(-1);
  }
</style>
