<!--
  Reference lines and bands as rows: axis, value, label. A value is a number, a date
  (2030-01-01), a statistic (mean, median, p10, p50, p90, min, max) or a band "0.1 to 0.3".
  Writes the same `refs` list the agent's operations use; a colour set there is kept.
-->
<script lang="ts">
  import Button from '$lib/ui/Button.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';

  type V = number | string;
  interface R { x?: V | V[]; y?: V | V[]; label?: string; color?: string }
  let { value, onchange }: { value: unknown; onchange: (refs: R[] | undefined) => void } = $props();

  const STATS = ['mean', 'avg', 'average', 'median', 'p10', 'p50', 'p90', 'min', 'max'];
  const list = $derived.by((): R[] => {
    let v = value;
    if (typeof v === 'string') {
      try {
        v = JSON.parse(v);
      } catch {
        v = null;
      }
    }
    return (Array.isArray(v) ? v : v ? [v] : []).filter((r) => r && typeof r === 'object');
  });
  /** a row being added has no value yet, so it is not in the document */
  let adding = $state(false);
  let bad = $state<number | null>(null);

  const axis = (r: R): 'x' | 'y' => ('x' in r ? 'x' : 'y');
  const text = (r: R) => {
    const v = r[axis(r)];
    return Array.isArray(v) ? v.join(' to ') : String(v ?? '');
  };
  function one(s: string): V | null {
    const t = s.trim();
    if (!t) return null;
    if (STATS.includes(t.toLowerCase())) return t.toLowerCase();
    if (/^\d{4}-\d{2}-\d{2}/.test(t) && Number.isFinite(Date.parse(t.slice(0, 10)))) return t.slice(0, 10);
    const n = Number(t.replace(',', '.'));
    return Number.isFinite(n) ? n : null;
  }
  function parse(s: string): V | V[] | null {
    const parts = s.split(/\s+to\s+|\s*(?:–|\.\.)\s*/i);
    if (parts.length === 1) return one(s);
    const vs = parts.map(one);
    return parts.length === 2 && vs.every((v) => v !== null) ? (vs as V[]) : null;
  }
  function write(next: R[]) {
    bad = null;
    onchange(next.length ? next : undefined);
  }
  function setValue(i: number, s: string, ax: 'x' | 'y' = list[i] ? axis(list[i]) : 'y') {
    const v = parse(s);
    if (v === null) {
      bad = i;
      return;
    }
    const { x: _x, y: _y, ...rest } = list[i] ?? {};
    const r: R = { [ax]: v, ...rest };
    adding = false;
    write(i < list.length ? list.map((o, k) => (k === i ? r : o)) : [...list, r]);
  }
  function setAxis(i: number, ax: 'x' | 'y') {
    const r = list[i];
    const { x: _x, y: _y, ...rest } = r;
    write(list.map((o, k) => (k === i ? { [ax]: r[axis(r)], ...rest } : o)));
  }
  function setLabel(i: number, s: string) {
    const { label: _l, ...rest } = list[i];
    write(list.map((o, k) => (k === i ? (s.trim() ? { ...rest, label: s.trim().slice(0, 60) } : rest) : o)));
  }
  let newAxis = $state<'x' | 'y'>('y');
  function focus(n: HTMLInputElement) {
    n.focus();
  }
</script>

<div class="refs" role="group" aria-label="Reference lines">
  <span class="h">Reference lines</span>
  {#each list as r, i (i)}
    <div class="row">
      <select aria-label="Axis of line {i + 1}" value={axis(r)} onchange={(e) => setAxis(i, e.currentTarget.value as 'x' | 'y')}><option value="y">Y</option><option value="x">X</option></select>
      <input type="text" class:bad={bad === i} aria-label="Value of line {i + 1}" aria-invalid={bad === i} value={text(r)} onchange={(e) => setValue(i, e.currentTarget.value)} />
      <input type="text" aria-label="Label of line {i + 1}" placeholder="Label" value={r.label ?? ''} onchange={(e) => setLabel(i, e.currentTarget.value)} />
      <IconButton icon="x" size="sm" label="Remove line {i + 1}" onclick={() => write(list.filter((_, k) => k !== i))} />
    </div>
  {/each}
  {#if adding}
    <div class="row">
      <select aria-label="Axis of the new line" bind:value={newAxis}><option value="y">Y</option><option value="x">X</option></select>
      <input type="text" class:bad={bad === list.length} use:focus aria-label="Value of the new line" aria-invalid={bad === list.length} placeholder="0.15, mean" onchange={(e) => setValue(list.length, e.currentTarget.value, newAxis)} data-ref-new />
      <span></span>
      <IconButton icon="x" size="sm" label="Cancel" onclick={() => ((adding = false), (bad = null))} />
    </div>
  {:else if list.length < 12}
    <Button size="sm" icon="plus" onclick={() => (adding = true)} data-ref-add>Add line</Button>
  {/if}
  {#if bad !== null}<p>Use a number, a date (2030-01-01), mean, median, p10, p90, min, max, or a range such as 0.1 to 0.3.</p>{/if}
</div>

<style>
  .refs { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
  .h { font-size: var(--fs-sm); color: var(--ink-2); }
  .row { display: grid; grid-template-columns: 48px 1fr 1fr 24px; gap: 4px; width: 100%; align-items: center; }
  select { width: 100%; min-width: 0; }
  input { width: 100%; min-width: 0; box-sizing: border-box; height: 28px; border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface); color: var(--ink); padding: 0 8px; font: inherit; font-size: var(--fs-sm); }
  input.bad { border-color: var(--status-critical); }
  p { margin: 0; font-size: var(--fs-xs); color: var(--ink-2); line-height: 1.45; }
</style>
