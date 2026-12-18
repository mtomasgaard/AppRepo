<!--
  "Modelling parameters" strip: the variogram result in the words a modeller types into the
  property-modelling job, with a copy button and a CSV export of experimental + model values.
-->
<script lang="ts">
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import type { VariogramModelSpec, VariogramResult } from '$lib/api/types.spatial';
  import { project } from '$lib/state/project.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Button from '$lib/ui/Button.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import { sv } from './state.svelte';
  import { sig } from './numfmt';
  import { axisName, gammaAt, modelCurve } from './model';

  interface Props {
    curve: string;
    zone: string | null;
  }
  let { curve, zone }: Props = $props();

  const vm = $derived(sv.vertical.effective(sv.vResult));
  const hm = $derived(sv.horizontal.effective(sv.hResult));
  const an = $derived(sv.anisotropy);
  const ell = $derived(an?.ellipse ?? null);

  function nuggetPct(m: VariogramModelSpec | null) {
    return m && m.sill > 0 ? m.nugget / m.sill : null;
  }
  const weakH = $derived(!!sv.hResult && (sv.hResult.nWells < 10 || (sv.hResult.fitQuality?.r2 ?? 0) < 0.5));

  interface Part {
    label: string;
    value: string;
    note?: string;
  }
  const parts = $derived.by<Part[]>(() => {
    const out: Part[] = [];
    // "no sill": the experimental variogram is still rising at the last lag - the range is a lower bound
    const noSillV = sv.vResult?.sillReached === false ? ', no sill' : '';
    const noSillH = sv.hResult?.sillReached === false ? ', no sill' : '';
    out.push({ label: 'Vertical range', value: vm ? fmt.unit(vm.range, 'm') : '–', note: vm ? `${vm.type}${sv.vertical.manual ? ', manual' : ''}${noSillV}` : 'no model' });
    const hDir = sv.hResult?.azimuth == null ? 'omni' : `az ${sv.hResult.azimuth}°`;
    out.push({
      label: 'Horizontal range',
      value: hm ? fmt.unit(Math.round(hm.range), 'm') : '–',
      note: hm ? `${hDir}, ${hm.type}${sv.horizontal.manual ? ', manual' : ''}${weakH ? ', weak' : ''}${noSillH}` : 'no model',
    });
    out.push({
      label: 'Nugget',
      value: vm ? fmt.pct(nuggetPct(vm)) : '–',
      note: hm ? `of sill · ${fmt.pct(nuggetPct(hm))} horizontal` : 'of sill (vertical)',
    });
    if (ell) {
      out.push({
        label: 'Anisotropy',
        value: `${fmt.fixed(ell.ratio, 2)}`,
        note: `major ${fmt.deg(ell.majorAzimuth)} (${axisName(ell.majorAzimuth)})${an?.reliable ? '' : ', unreliable'}`,
      });
    }
    return out;
  });

  const text = $derived.by(() => {
    const z = zone ?? 'all zones';
    const lines = [`${curve} · ${z}${sv.transform !== 'none' ? ` · ${sv.transform === 'nscore' ? 'normal score' : 'log10'}` : ''}${sv.standardize ? ' · standardised' : ''}`];
    if (vm) lines.push(`Vertical: ${vm.type}, range ${fmt.num(vm.range)} m, nugget ${sig(vm.nugget)}, sill ${sig(vm.sill)} (nugget ${fmt.pct(nuggetPct(vm))} of sill)`);
    if (hm)
      lines.push(
        `Horizontal (${sv.hResult?.azimuth == null ? 'omnidirectional' : `azimuth ${sv.hResult.azimuth}°`}): ${hm.type}, range ${fmt.num(Math.round(hm.range))} m, nugget ${sig(hm.nugget)}, sill ${sig(hm.sill)}`,
      );
    if (ell)
      lines.push(
        `Anisotropy: major azimuth ${fmt.deg(ell.majorAzimuth)}, major ${fmt.int(ell.majorRange)} m, minor ${fmt.int(ell.minorRange)} m, ratio ${fmt.fixed(ell.ratio, 2)}${an?.reliable ? '' : ' (not reliable)'}`,
      );
    return lines.join('\n');
  });

  let copied = $state(false);
  async function copy() {
    let ok = false;
    try {
      await navigator.clipboard.writeText(text);
      ok = true;
    } catch {
      // file:// webviews may not expose the async clipboard: fall back to a hidden textarea
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      ok = document.execCommand('copy');
      ta.remove();
    }
    copied = ok;
    setTimeout(() => (copied = false), 1600);
  }

  let msg = $state<string | null>(null);
  let err = $state<ApiCallError | null>(null);
  function rowsFor(dir: string, res: VariogramResult | null, m: VariogramModelSpec | null) {
    if (!res) return [];
    const out: (string | number | null)[][] = [];
    res.lags.h.forEach((h, i) => {
      out.push([dir, 'experimental', res.edges[i], res.edges[i + 1], h, res.lags.gamma[i], res.lags.nPairs[i], m && h != null ? gammaAt(m, h) : null]);
    });
    if (m) for (const [h, g] of modelCurve(m, res.edges[res.edges.length - 1], 50)) out.push([dir, `model ${m.type} n=${m.nugget} s=${m.sill} a=${m.range}`, null, null, h, g, null, g]);
    return out;
  }
  async function exportCsv() {
    msg = null;
    err = null;
    try {
      const r = await call<{ path: string | null }>('export_csv', {
        defaultName: `variograms-${curve}-${zone ?? 'all'}.csv`,
        columns: ['direction', 'series', 'lag_from_m', 'lag_to_m', 'h_m', 'gamma', 'n_pairs', 'gamma_model'],
        rows: [...rowsFor('vertical', sv.vResult, vm), ...rowsFor('horizontal', sv.hResult, hm)],
      });
      msg = r?.path ? `Saved ${r.path}` : 'Export cancelled';
    } catch (e) {
      err = toApiError(e);
    }
  }
</script>

<section class="strip" aria-label="Modelling parameters">
  <div class="head">
    <h3>Modelling parameters</h3>
    <span class="ctx">{curve} · {zone ?? 'all zones'}{sv.standardize ? ' · standardised' : ''}{sv.transform !== 'none' ? ` · ${sv.transform === 'nscore' ? 'normal score' : 'log10'}` : ''}</span>
  </div>
  <div class="parts">
    {#each parts as p (p.label)}
      <div class="part">
        <span class="lbl">{p.label}</span>
        <span class="val">{p.value}</span>
        {#if p.note}<span class="note">{p.note}</span>{/if}
      </div>
    {/each}
  </div>
  <div class="acts">
    {#if msg}<span class="msg">{msg}</span>{/if}
    <Button size="sm" icon={copied ? 'check' : 'file'} onclick={copy} disabled={!vm && !hm}>{copied ? 'Copied' : 'Copy'}</Button>
    {#if project.has('export_csv')}
      <Button size="sm" icon="download" onclick={exportCsv} disabled={!sv.vResult && !sv.hResult}>CSV</Button>
    {/if}
  </div>
  {#if err}<ErrorNotice error={err} compact />{/if}
</section>

<style>
  .strip {
    display: grid;
    grid-template-columns: auto 1fr auto;
    align-items: center;
    gap: 8px 24px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 3px solid var(--accent);
    border-radius: var(--radius);
    padding: 10px 16px;
  }
  .head {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  h3 {
    font-size: var(--fs-md);
    font-weight: 600;
    white-space: nowrap;
  }
  .ctx {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .parts {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 28px;
    min-width: 0;
  }
  .part {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .lbl {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .val {
    font-size: var(--fs-lg);
    font-weight: 600;
    line-height: 1.25;
  }
  .note {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .acts {
    display: flex;
    gap: 6px;
    align-items: center;
    justify-self: end;
  }
  .msg {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    max-width: 220px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  @container view (max-width: 1032px) {
    .strip {
      grid-template-columns: 1fr auto;
    }
    .parts {
      grid-column: 1 / -1;
      grid-row: 2;
    }
  }
</style>
