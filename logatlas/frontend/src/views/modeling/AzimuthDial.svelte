<!--
  Azimuth of the major range: a compass dial (north up, clockwise) with the anisotropy ellipse
  (major / minor ranges) drawn on it, and the grid's I and J directions as hairlines. Drag on the
  dial or use the arrow keys (1°, Shift 10°). The axis is undirected: 0-180°.
-->
<script lang="ts">
  import NumberField from '$lib/ui/NumberField.svelte';

  interface Props {
    value: number;
    /** minor / major range, 0..1 */
    ratio: number;
    /** map direction of the grid's +I and +J axes (degrees from north) */
    iAzimuth?: number | null;
    jAzimuth?: number | null;
    badge?: string | null;
    onchange: (v: number) => void;
  }
  let { value, ratio, iAzimuth = null, jAzimuth = null, badge = null, onchange }: Props = $props();

  const S = 92;
  const C = S / 2;
  const R = S / 2 - 8;
  let dragging = false;

  const norm = (a: number) => ((Math.round(a) % 180) + 180) % 180;
  function fromEvent(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const dx = e.clientX - box.left - C;
    const dy = e.clientY - box.top - C;
    if (Math.hypot(dx, dy) < 4) return;
    onchange(norm((Math.atan2(dx, -dy) * 180) / Math.PI));
  }
  function key(e: KeyboardEvent) {
    const d = e.key === 'ArrowRight' || e.key === 'ArrowUp' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowDown' ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    onchange(norm(value + d * (e.shiftKey ? 10 : 1)));
  }
  const rad = $derived((value * Math.PI) / 180);
  const r2 = $derived(Math.max(0.08, Math.min(1, ratio)));
  function axisLine(az: number) {
    const a = (az * Math.PI) / 180;
    return { x: C + Math.sin(a) * R, y: C - Math.cos(a) * R };
  }
</script>

<div class="az">
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <svg
    width={S}
    height={S}
    role="slider"
    tabindex="0"
    aria-label="Azimuth of the major range"
    aria-valuemin="0"
    aria-valuemax="179"
    aria-valuenow={value}
    aria-valuetext="{value}° from north"
    onpointerdown={(e) => {
      dragging = true;
      (e.currentTarget as SVGElement).setPointerCapture(e.pointerId);
      fromEvent(e);
    }}
    onpointermove={(e) => dragging && fromEvent(e)}
    onpointerup={() => (dragging = false)}
    onkeydown={key}
  >
    <circle class="ring" cx={C} cy={C} r={R} />
    {#each [0, 45, 90, 135, 180, 225, 270, 315] as t (t)}
      {@const a = (t * Math.PI) / 180}
      <line class="tick" x1={C + Math.sin(a) * (R - (t % 90 ? 3 : 5))} y1={C - Math.cos(a) * (R - (t % 90 ? 3 : 5))} x2={C + Math.sin(a) * R} y2={C - Math.cos(a) * R} />
    {/each}
    <text class="n" x={C} y={6} text-anchor="middle" dy="0.35em">N</text>
    {#if iAzimuth !== null}
      {@const p = axisLine(iAzimuth)}
      <line class="gridax" x1={C} y1={C} x2={p.x} y2={p.y} /><text class="axl" x={p.x} y={p.y} dx="2" dy="-2">I</text>
    {/if}
    {#if jAzimuth !== null}
      {@const p = axisLine(jAzimuth)}
      <line class="gridax" x1={C} y1={C} x2={p.x} y2={p.y} /><text class="axl" x={p.x} y={p.y} dx="2" dy="-2">J</text>
    {/if}
    <g transform="translate({C},{C}) rotate({value})">
      <ellipse class="ell" rx={R * 0.78 * r2} ry={R * 0.78} />
      <line class="major" x1="0" y1={-R * 0.9} x2="0" y2={R * 0.9} />
    </g>
    <circle class="hub" cx={C} cy={C} r="2.5" />
    <circle class="knob" cx={C + Math.sin(rad) * R * 0.9} cy={C - Math.cos(rad) * R * 0.9} r="5" />
  </svg>
  <div class="side">
    <div class="top">
      <span class="name">Azimuth</span>
      {#if badge}<span class="badge">{badge}</span>{/if}
    </div>
    <NumberField label="Azimuth" hideLabel value={value} unit="°" min={0} max={180} width="70px" onchange={(v) => v != null && onchange(norm(v))} />
    <span class="hint">major direction, clockwise from north; the ellipse shows minor / major</span>
  </div>
</div>

<style>
  .az {
    display: flex;
    gap: 12px;
    align-items: center;
  }
  svg {
    flex: none;
    cursor: grab;
    touch-action: none;
    border-radius: 50%;
  }
  svg:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .ring {
    fill: var(--surface-2);
    stroke: var(--border-strong);
  }
  .tick {
    stroke: var(--axis);
  }
  .n,
  .axl {
    font-size: 9px;
    fill: var(--ink-2);
  }
  .gridax {
    stroke: var(--axis);
    stroke-width: 1;
  }
  .ell {
    fill: var(--accent-wash);
    stroke: var(--accent);
    stroke-width: 1.5;
  }
  .major {
    stroke: var(--accent);
    stroke-width: 2;
    stroke-linecap: round;
  }
  .hub {
    fill: var(--accent);
  }
  .knob {
    fill: var(--surface);
    stroke: var(--accent);
    stroke-width: 2;
  }
  .side {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .top {
    display: flex;
    gap: 6px;
    align-items: center;
  }
  .name {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .hint {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.35;
  }
  .badge {
    font-size: 10px;
    line-height: 14px;
    padding: 0 5px;
    border-radius: 7px;
    border: 1px solid var(--border-strong);
    color: var(--ink-2);
    text-transform: uppercase;
    letter-spacing: 0.03em;
  }
</style>
