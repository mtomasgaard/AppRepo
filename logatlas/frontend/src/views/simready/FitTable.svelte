<!--
  Fit per rock type: parameters with units (editable: manual override with immediate feedback),
  n, RMSE in saturation units, the equation and the backend's equivalent spellings
  (x = a' Sw*^b', entry value, RMS-style simplified J, the Eclipse JFUNC constant).
-->
<script lang="ts">
  import { fmt } from '$lib/charts/fmt';
  import { categorical } from '$lib/charts/colors';
  import Button from '$lib/ui/Button.svelte';
  import Card from '$lib/ui/Card.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import { groupKey, sr } from './store.svelte';
  import type { SimQueries } from './queries.svelte';
  import { equation, pnum, sdiff, su } from './units';
  import type { SatFitGroup } from '$lib/api/types.saturation';

  let { q }: { q: SimQueries } = $props();
  const fitted = $derived(new Map((q.fit.data?.groups ?? []).map((g) => [groupKey(g), g])));
  const scored = $derived(q.qc?.groups ?? []);
  const info = $derived(sr.functionInfo);
  const jm = $derived(sr.setup?.constants.jMetric ?? 3.1415);
  const jfunc = $derived(sr.setup?.constants.jfuncMetric ?? 0.318316);
  const labels = $derived([...new Set(scored.map((g) => g.label))]);

  function edit(g: SatFitGroup) {
    const f = fitted.get(groupKey(g));
    const params = { ...(sr.overrides[groupKey(g)]?.params ?? f?.params ?? g.params ?? {}) };
    sr.overrides[groupKey(g)] = { params, origin: 'manual' };
  }
  function setParam(g: SatFitGroup, name: string, v: number | null) {
    const o = sr.overrides[groupKey(g)];
    if (!o || v == null) return;
    sr.overrides[groupKey(g)] = { params: { ...o.params, [name]: v }, origin: 'manual' };
  }
  function reset(g: SatFitGroup) {
    delete sr.overrides[groupKey(g)];
  }
  const LEG = { any: '', oil: 'oil leg', gas: 'gas leg' } as const;
</script>

<Card title="Fit per rock type" subtitle="Parameters as used; edit a row to override the fit (the plots and the score follow at once)" stale={q.qcQuery.loading}>
  <div class="scroll">
    <table>
      <thead>
        <tr>
          <th>Rock type</th>
          {#each info?.params ?? [] as p (p.name)}<th class="n">{p.label}{p.unit ? ` (${p.unit})` : ''}</th>{/each}
          <th class="n">n</th>
          <th class="n">RMSE</th>
          <th class="n">Bias</th>
          <th class="n">HC ratio</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        {#each scored as g (groupKey(g))}
          {@const o = sr.overrides[groupKey(g)]}
          {@const f = fitted.get(groupKey(g))}
          <tr class:edited={!!o}>
            <td class="rt">
              <i style:background={categorical(labels.indexOf(g.label))}></i>
              <span>{g.label}{#if g.fluid !== 'any'}<span class="leg"> {LEG[g.fluid]}</span>{/if}</span>
            </td>
            {#each info?.params ?? [] as p (p.name)}
              <td class="n">
                {#if o}
                  <NumberField label={p.label} hideLabel value={o.params[p.name]} width="86px" onchange={(v) => setParam(g, p.name, v)} />
                  {#if f?.params && f.params[p.name] !== o.params[p.name]}<div class="was">fit {pnum(f.params[p.name])}</div>{/if}
                {:else}
                  {g.params ? pnum(g.params[p.name]) : '–'}
                {/if}
              </td>
            {/each}
            <td class="n">{fmt.int(f?.n ?? g.n)}</td>
            <td class="n">{su(g.stats.rmse)}</td>
            <td class="n">{sdiff(g.stats.bias)}</td>
            <td class="n">{g.stats.hcpvRatio != null ? g.stats.hcpvRatio.toFixed(3) : '–'}</td>
            <td class="act">
              {#if o}
                <span class="tag">{o.origin === 'saved' ? 'saved' : 'manual'}</span>
                <Button size="sm" variant="ghost" onclick={() => reset(g)}>Use fit</Button>
              {:else if g.params}
                <Button size="sm" variant="ghost" onclick={() => edit(g)}>Edit</Button>
              {/if}
            </td>
          </tr>
          <tr class="sub">
            <td></td>
            <td colspan={(info?.params.length ?? 0) + 5}>
              {#if !g.ok && !o}
                <span class="msg">{g.message || 'No curve.'}{g.constant != null ? ` Sw = ${g.constant} is used.` : ''}</span>
              {:else}
                <code>{equation(sr.fn, o?.params ?? g.params, jm)}</code>
                {#if f && Object.keys(f.derived).length && !o}
                  <span class="alt">
                    {#if f.derived.aInverse != null}predictor = {pnum(f.derived.aInverse)} · Sw*^{pnum(f.derived.bInverse)}{/if}
                    {#if f.derived.entryPressure != null} · entry pressure {pnum(f.derived.entryPressure)} bar, λ = {pnum(f.derived.lambda)}{:else if f.derived.entry != null} · entry value {pnum(f.derived.entry)}{/if}
                    {#if f.derived.swirr != null} · Swirr = {pnum(f.derived.swirr)}{/if}
                  </span>
                {/if}
                {#if f?.simplifiedJ && 'kappa' in f.simplifiedJ && !o}
                  <span class="alt">
                    Simplified J (RMS style, h·√(k/φ) in m·√mD): Sw* = {pnum(f.simplifiedJ.a)} · (h√(k/φ))^{pnum(f.simplifiedJ.b)}, κ = {pnum(f.simplifiedJ.kappa)}
                  </span>
                {/if}
              {/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
  {#if sr.fn === 'leverett_j'}
    <p class="note">
      J is the true Leverett J with the exact metric constant: J = {pnum(jm)} · Pc[bar] · √(k[mD]/φ) / σcosθ[mN/m];
      {pnum(jm)} = 1 / {pnum(jfunc)}, the metric constant of Eclipse JFUNC, so exported J tables mean the same thing there.
      Sw* = (Sw − Swirr) / (1 − Swirr).
    </p>
  {/if}
</Card>

<style>
  .scroll {
    overflow-x: auto;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
  }
  th {
    text-align: left;
    font-weight: 500;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    padding: 0 8px 4px 0;
    border-bottom: 1px solid var(--border);
    white-space: nowrap;
  }
  th.n,
  td.n {
    text-align: right;
  }
  td {
    padding: 6px 8px 2px 0;
    vertical-align: middle;
  }
  tr.sub td {
    padding: 0 8px 8px 0;
    border-bottom: 1px solid var(--border);
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  tr.edited td {
    background: var(--accent-wash);
  }
  .rt {
    display: flex;
    align-items: center;
    gap: 8px;
    font-weight: 500;
    white-space: nowrap;
  }
  .rt i {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    flex: none;
  }
  .leg {
    color: var(--ink-2);
    font-weight: 400;
  }
  td :global(.nf) {
    display: inline-flex;
  }
  .was {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .act {
    white-space: nowrap;
    text-align: right;
  }
  .tag {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin-right: 4px;
  }
  code {
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    color: var(--ink);
    display: block;
  }
  .alt {
    display: block;
  }
  .msg {
    color: var(--ink);
  }
  .note {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin: var(--space-2) 0 0;
    line-height: 1.45;
  }
</style>
