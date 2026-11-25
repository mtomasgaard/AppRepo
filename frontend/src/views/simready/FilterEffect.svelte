<!--
  Data quality for the fit: how many samples the active filter removed, and a one-click comparison
  with / without an inclination limit, read from the backend's filterEffect output. Resistivity Sw in
  high-angle hole is unreliable and the height of a sample in a lateral is uncertain.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { SatFitResult, SwStats } from '$lib/api/types.saturation';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Card from '$lib/ui/Card.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import { sr } from './store.svelte';
  import type { SimQueries } from './queries.svelte';
  import { sdiff, su } from './units';

  let { q }: { q: SimQueries } = $props();
  const fit = $derived(q.fit.data);
  const counts = $derived(fit?.counts);
  const active = $derived(fit?.filterEffect ?? null);
  const hasGeomCut = $derived(filter.maxInclination != null || filter.maxTvdUncertainty != null);

  let trial = $state(60);
  let compare = $state(false);
  const cmp = createQuery<SatFitResult>(() =>
    compare && !hasGeomCut && sr.setup
      ? {
          method: 'sat_fit',
          params: {
            ...sr.fitSpec,
            filter: { ...filter.value, cutoffs: [...(filter.value.cutoffs ?? []), { curve: 'INCL', max: trial }] },
            contacts: sr.contacts,
            maxPoints: 1,
          },
        }
      : null,
  );
  const fe = $derived(active ?? (compare ? cmp.data?.filterEffect : null) ?? null);

  function cutText(c: { curve: string; min: number | null; max: number | null }) {
    const u = c.curve === 'INCL' ? '°' : ' m';
    if (c.min != null && c.max != null) return `${c.min} ≤ ${c.curve} ≤ ${c.max}${u}`;
    return c.max != null ? `${c.curve} ≤ ${c.max}${u}` : `${c.curve} ≥ ${c.min}${u}`;
  }
  function row(label: string, s: SwStats | null | undefined, note = '') {
    return { label, n: s?.n ?? null, rmse: s?.rmse ?? null, bias: s?.bias ?? null, hc: s?.hcpvRatio ?? null, note };
  }
  const rows = $derived(
    fe
      ? [
          row('Fit with the limit', fe.withCutoffs, 'its own calibrating samples'),
          row('Removed samples, scored against it', fe.removedSamples, 'how far high-angle data sit from the trend'),
          row('Fit over everything (no limit)', fe.withoutCutoffs, 'all calibrating samples'),
        ]
      : [],
  );
</script>

<Card title="Data quality" subtitle="Resistivity-derived Sw in high-angle hole is unreliable, and the height of a sample in a lateral is uncertain.">
  {#snippet actions()}
    {#if !hasGeomCut}
      <NumberField label="Inclination limit" hideLabel value={trial} unit="°" width="70px" min={5} max={90} onchange={(v) => v != null && (trial = v)} />
      <Button size="sm" variant={compare ? 'default' : 'primary'} onclick={() => (compare = !compare)}>
        {compare ? 'Hide comparison' : `Compare with / without INCL ≤ ${trial}°`}
      </Button>
      <Button size="sm" variant="ghost" onclick={() => (filter.maxInclination = trial)}>Apply the limit to the filter</Button>
    {:else}
      <Button size="sm" variant="ghost" onclick={() => { filter.maxInclination = null; filter.maxTvdUncertainty = null; }}>Remove the geometry limits</Button>
    {/if}
  {/snippet}
  {#if counts}
    <p class="line">
      The filter passes <b>{fmt.int(counts.samples)}</b> samples; <b>{fmt.int(counts.valid)}</b> have Sw, porosity{sr.needsPermeability ? ' and permeability' : ''};
      <b>{fmt.int(counts.used)}</b> calibrate the function ({fmt.int(counts.belowContact)} at or below the contact{counts.noRockType ? `, ${fmt.int(counts.noRockType)} without a rock type` : ''}).
      {#if active}
        Active geometry limit {active.cutoffs.map(cutText).join(', ')} removes <b>{fmt.int(active.nUsedWithout - active.nUsedWith)}</b> of {fmt.int(active.nUsedWithout)} calibrating samples.
      {:else if !compare}
        No inclination or position-uncertainty limit is active.
      {/if}
    </p>
  {/if}
  {#if compare && cmp.error}<ErrorNotice error={cmp.error} compact />{/if}
  {#if fe}
    {#if !active}
      <p class="line">With INCL ≤ {trial}°: <b>{fmt.int(fe.nUsedWithout - fe.nUsedWith)}</b> of {fmt.int(fe.nUsedWithout)} calibrating samples would be removed (comparison only; the filter is unchanged).</p>
    {/if}
    <table class:stale={cmp.loading}>
      <thead><tr><th></th><th class="n">n</th><th class="n">RMSE</th><th class="n">Bias</th><th class="n">HC ratio</th><th></th></tr></thead>
      <tbody>
        {#each rows as r (r.label)}
          <tr><td>{r.label}</td><td class="n">{fmt.int(r.n)}</td><td class="n">{su(r.rmse)}</td><td class="n">{sdiff(r.bias)}</td><td class="n">{r.hc != null ? r.hc.toFixed(3) : '–'}</td><td class="note">{r.note}</td></tr>
        {/each}
      </tbody>
    </table>
    {#if fe.groupsWithout.length}
      <p class="note">
        Parameters without the limit:
        {#each fe.groupsWithout as g, i (g.code + g.fluid)}{i ? ' · ' : ''}{g.label}: {g.params ? Object.entries(g.params).map(([k, v]) => `${k} ${Number(v.toPrecision(3))}`).join(', ') : 'no curve'}{/each}
      </p>
    {/if}
  {/if}
</Card>

<style>
  .line {
    margin: 0 0 6px;
    font-size: var(--fs-sm);
    line-height: 1.5;
  }
  table {
    border-collapse: collapse;
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
    margin-top: 4px;
  }
  table.stale {
    opacity: 0.55;
  }
  th {
    font-weight: 500;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    text-align: left;
    padding: 0 14px 3px 0;
    border-bottom: 1px solid var(--border);
  }
  td {
    padding: 4px 14px 4px 0;
    border-bottom: 1px solid var(--border);
  }
  .n {
    text-align: right;
  }
  .note {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  p.note {
    margin: 6px 0 0;
  }
</style>
