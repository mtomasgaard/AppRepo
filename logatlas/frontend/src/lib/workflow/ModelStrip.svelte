<!--
  The model summary strip, shared by the Modelling and Simulation model views (usable anywhere):
  the chain as small state chips (facies -> ... -> volumes), the headline numbers with the change
  since the previous run, the "Update downstream" switch and one-click update / rebuild, and a
  line saying what the last update re-ran and what it did not.

  Honesty rules: a number whose step is not current is shown faded with "out of date" (never as
  if current); a realisation-dependent number says how many realisations; engine notes are in the
  chip details verbatim.
-->
<script lang="ts">
  import { untrack } from 'svelte';
  import { fmt } from '$lib/charts/fmt';
  import type { PropertyHeadline, VolumesHeadline, WorkflowNode, WorkflowRead, WorkflowStage } from '$lib/api/types.workflow';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import { chain } from './chain.svelte';

  interface Props {
    /** grid zone the view works on: the porosity number is that zone's mean */
    zone?: string | null;
    /** open a step (default: chain.open, which switches to the view that owns it) */
    onopen?: (n: WorkflowNode) => void;
  }
  let { zone = null, onopen }: Props = $props();

  const STAGE_ORDER: WorkflowStage[] = ['facies', 'porosity', 'permeability', 'ntg', 'property', 'sw', 'derived', 'volumes'];
  const SHORT: Record<WorkflowStage, string> = {
    facies: 'Facies', porosity: 'Porosity', permeability: 'Perm', ntg: 'N/G', property: 'Property',
    sw: 'Sw', derived: 'Derived', volumes: 'Volumes',
  };
  type ChipState = 'current' | 'stale' | 'failed' | 'never' | 'running' | 'queued';
  const RANK: Record<ChipState, number> = { running: 6, failed: 5, queued: 4, stale: 3, never: 2, current: 1 };

  // ------------------------------------------------------------ keep the status fresh
  // on mount, and when the data filter (an input of the modelling steps) changes
  const filterKey = $derived(JSON.stringify(filter.value));
  $effect(() => {
    void filterKey;
    void project.generation;
    const t = setTimeout(() => untrack(() => void chain.refresh()), 350);
    return () => clearTimeout(t);
  });

  function nodeState(n: WorkflowNode): ChipState {
    if (chain.running === n.id) return 'running';
    if (chain.queue.includes(n.id)) return 'queued';
    return n.state;
  }

  const chips = $derived.by(() => {
    const out: { stage: WorkflowStage; nodes: WorkflowNode[]; state: ChipState }[] = [];
    for (const stage of STAGE_ORDER) {
      const nodes = chain.nodes.filter((n) => n.stage === stage);
      if (!nodes.length) continue;
      const state = nodes.map(nodeState).reduce((a, b) => (RANK[b] > RANK[a] ? b : a), 'current' as ChipState);
      out.push({ stage, nodes, state });
    }
    return out;
  });

  // ------------------------------------------------------------ what Sw / volumes read (UX-01)
  const ROLE: Record<WorkflowRead['role'], string> = { porosity: 'φ', permeability: 'k', rockType: 'rock type', ntg: 'N/G', sw: 'Sw' };
  function readText(r: WorkflowRead): string {
    const what = r.property ?? (r.constant != null ? String(r.constant) : '1');
    return `${ROLE[r.role]} ${what}${r.property && !r.producer ? ' (imported)' : ''}`;
  }
  /** reads of a step that are not the model's own property for that role */
  function offChain(nodes: WorkflowNode[]): WorkflowRead[] {
    return nodes.flatMap((n) => n.reads ?? []).filter((r) => r.alternative);
  }

  // ------------------------------------------------------------ headline numbers
  type Num = { key: string; label: string; value: string; was: string | null; change: string | null; up: boolean | null; node: WorkflowNode; note: string | null; first?: boolean };

  function rel(a: number | null | undefined, b: number | null | undefined): number | null {
    return a != null && b != null && Number.isFinite(a) && Number.isFinite(b) && Math.abs(b) > 0 ? a / b - 1 : null;
  }
  function pctText(r: number): string {
    return `${r > 0 ? '+' : r < 0 ? '−' : '±'}${Math.abs(r * 100).toFixed(Math.abs(r) < 0.1 ? 1 : 0)} %`;
  }
  function zoneMean(h: PropertyHeadline | null | undefined): number | null {
    if (!h || h.kind !== 'continuous') return null;
    const z = zone ? h.zones?.find((x) => x.zone === zone) : null;
    return z ? z.mean : (h.mean ?? null);
  }
  /** The previous value comparable with `now` (UX-07): the same zone's mean, or for the all-zone
   * mean a previous run over the same zones; null = nothing comparable (a first run). */
  function previousMean(h: PropertyHeadline | null | undefined, prev: PropertyHeadline | null | undefined): number | null {
    if (!h || !prev || prev.kind !== 'continuous') return null;
    if (zone && h.zones?.some((x) => x.zone === zone)) return prev.zones?.find((x) => x.zone === zone)?.mean ?? null;
    const zs = (x: PropertyHeadline) => (x.zones ?? []).map((z) => z.zone).sort().join('|');
    return zs(h) === zs(prev) ? (prev.mean ?? null) : null;
  }

  const VOL: { key: 'pv' | 'hcpv' | 'stoiip' | 'giipFree'; label: string; unit: string; factor: number }[] = [
    { key: 'pv', label: 'PV', unit: 'Mrm³', factor: 1e-6 },
    { key: 'hcpv', label: 'HCPV', unit: 'Mrm³', factor: 1e-6 },
    { key: 'stoiip', label: 'STOIIP', unit: 'MSm³', factor: 1e-6 },
    { key: 'giipFree', label: 'free GIIP', unit: 'GSm³', factor: 1e-9 },
  ];

  const numbers = $derived.by<Num[]>(() => {
    const out: Num[] = [];
    const poro = chain.byStage('porosity');
    const p = (zone ? poro.find((n) => n.intervals.includes(zone!)) : null) ?? poro[0];
    if (p) {
      const now = zoneMean(p.headline as PropertyHeadline);
      const was = previousMean(p.headline as PropertyHeadline, p.previous as PropertyHeadline);
      if (now != null) {
        const changed = was != null && Math.abs(now - was) > 5e-5;
        const first = was == null && !!p.previous;
        const zl = zone && (p.headline as PropertyHeadline)?.zones?.some((z) => z.zone === zone) ? ` ${zone}` : '';
        const real = (p.headline as PropertyHeadline)?.nSimulated;
        out.push({
          key: 'phi', label: `φ${zl}`, value: fmt.fixed(now, 3), was: changed ? fmt.fixed(was, 3) : null,
          change: changed ? `${now - was! > 0 ? '+' : '−'}${Math.abs(now - was!).toFixed(3)}` : null, up: changed ? now > was! : null,
          node: p, note: (real ? `cell-wise mean of ${real} realisations` : 'mean of the modelled cells') + (first ? ' · first run of this zone (no previous value to compare)' : ''),
          first,
        });
      }
    }
    const v = chain.byStage('volumes')[0];
    const h = v?.headline as VolumesHeadline | null;
    const prev = v?.previous as VolumesHeadline | null;
    if (v && h) {
      const gasOnly = (h.giipFree ?? 0) > 0 && (h.stoiip ?? 0) <= 0;
      for (const q of VOL) {
        if (q.key === 'giipFree' && !gasOnly) continue;
        if (q.key === 'stoiip' && gasOnly) continue;
        const st = h.realisations?.statistics[q.key];
        const now = st ? st.p50 : h[q.key];
        const was = prev ? (prev.realisations?.statistics[q.key]?.p50 ?? prev[q.key]) : null;
        const r = rel(now, was);
        const changed = r != null && Math.abs(r) > 5e-4;
        out.push({
          key: q.key, label: st ? `${q.label} P50` : q.label, value: `${fmt.num(now * q.factor)} ${q.unit}`,
          was: changed ? fmt.num(was! * q.factor) : null, change: changed ? pctText(r!) : null, up: changed ? r! > 0 : null, node: v,
          note: st ? `P10–P90 ${fmt.num(st.p10 * q.factor)}–${fmt.num(st.p90 * q.factor)} ${q.unit} over ${h.realisations!.n} realisations of ${h.realisations!.set}` : null,
        });
      }
    }
    return out;
  });

  // ------------------------------------------------------------ the last round, in words
  const roundText = $derived.by<{ text: string; tone: 'busy' | 'ok' | 'warn' } | null>(() => {
    const r = chain.round;
    if (!r) return null;
    const name = (id: string) => labelOf(chain.node(id)) ?? id;
    if (r.finishedAt === null) {
      const done = r.ran.length + r.skipped.length;
      return { text: `Updating after ${r.trigger}: step ${Math.min(done + 1, r.planned.length)} of ${r.planned.length}${chain.running ? ` · ${name(chain.running)}…` : ''}`, tone: 'busy' };
    }
    const ok = r.ran.filter((x) => x.ok);
    const failed = r.ran.filter((x) => !x.ok);
    const parts: string[] = [];
    if (ok.length) parts.push(`re-ran ${ok.map((x) => name(x.id)).join(', ')} in ${fmt.duration(r.finishedAt - r.startedAt)}`);
    if (failed.length) parts.push(`${failed.map((x) => `${name(x.id)} failed: ${x.error}`).join('; ')}`);
    if (r.skipped.length) parts.push(`not re-run: ${r.skipped.map((x) => `${name(x.id)} (${x.reason})`).join('; ')}`);
    const touched = new Set([...r.ran.map((x) => x.id), ...r.skipped.map((x) => x.id)]);
    const already = r.planned.filter((id) => !touched.has(id));
    if (already.length) parts.push(`up to date without a re-run (its inputs came back identical): ${already.map(name).join(', ')}`);
    const unaffected = chain.nodes.filter((n) => !r.planned.includes(n.id) && n.id !== r.origin).map((n) => labelOf(n));
    if (unaffected.length && ok.length) parts.push(`not affected: ${unaffected.join(', ')}`);
    if (r.error) parts.push(`the update stopped: ${r.error.message}`);
    return { text: `After ${r.trigger}: ${parts.join(' · ') || 'nothing to re-run'}`, tone: failed.length || r.error || r.skipped.length ? 'warn' : 'ok' };
  });
  let roundHidden = $state(false);
  let roundOpen = $state(false);
  $effect(() => {
    void chain.round?.startedAt;
    roundHidden = false;
  });
  /** the finished round no longer describes the model once a step it did not touch went out of date (UX-38) */
  const roundOutdated = $derived.by(() => {
    const r = chain.round;
    if (!r || r.finishedAt === null) return false;
    return chain.outOfDate.some((n) => !r.planned.includes(n.id));
  });
  const progress = $derived.by(() => {
    const r = chain.round;
    if (!r || r.finishedAt !== null) return null;
    const done = r.ran.length + r.skipped.length;
    return `step ${Math.min(done + 1, r.planned.length)} of ${r.planned.length}${chain.running ? ` · ${labelOf(chain.node(chain.running))}…` : ''}`;
  });

  function labelOf(n: WorkflowNode | null): string {
    if (!n) return '';
    return n.stage === 'volumes' ? 'volumes' : n.id;
  }

  const outOfDate = $derived(chain.outOfDate);
  const missing = $derived(chain.missing);

  // ------------------------------------------------------------ chip details popover
  let openChip = $state<WorkflowStage | null>(null);
  function stateWord(s: ChipState): string {
    return { current: 'current', stale: 'out of date', failed: 'failed', never: 'not run yet', running: 'updating…', queued: 'waiting to update' }[s];
  }
  function open(n: WorkflowNode) {
    openChip = null;
    (onopen ?? ((x: WorkflowNode) => chain.open(x)))(n);
  }
  function when(iso: string | null): string {
    if (!iso) return 'never';
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { hour: '2-digit', minute: '2-digit', day: 'numeric', month: 'short' });
  }
</script>

{#if project.has('workflow_status')}
  <section class="strip" aria-label="Model chain" data-model-strip>
    <div class="row">
      <span class="title">Model</span>
      {#if !chips.length}
        <span class="muted">No modelled properties yet: every run of facies, porosity, permeability, N/G, Sw and volumes is kept here as a step of the model, so it can be re-run after an upstream change.</span>
      {:else}
        <ol class="chips" aria-label="Steps of the model">
          {#each chips as c, i (c.stage)}
            <li
              class="chip-wrap"
              onmouseenter={() => (openChip = c.stage)}
              onmouseleave={() => (openChip = openChip === c.stage ? null : openChip)}
            >
              {#if i > 0}<span class="arrow" aria-hidden="true">›</span>{/if}
              <button
                class="chip {c.state}"
                onclick={() => open(c.nodes[0])}
                onfocus={() => (openChip = c.stage)}
                onblur={() => (openChip = null)}
                aria-describedby="chip-{c.stage}"
                data-chain-chip={c.stage}
                data-chain-state={c.state}
              >
                <span class="dot" aria-hidden="true"></span>
                {SHORT[c.stage]}{#if c.nodes.length > 1}<span class="count">×{c.nodes.length}</span>{/if}
                {#each offChain(c.nodes) as r (r.role)}
                  <span class="off" data-chain-offchain={r.role}>← {r.property ?? (r.constant ?? 1)}</span>
                {/each}
              </button>
              <div class="pop" id="chip-{c.stage}" role="tooltip" class:show={openChip === c.stage}>
                {#each c.nodes as n (n.id)}
                  {@const s = nodeState(n)}
                  <div class="pop-node">
                    <div class="pop-head">
                      <span class="dot {s}" aria-hidden="true"></span>
                      <strong>{n.stage === 'volumes' ? 'Volumes' : n.id}</strong>
                      <span class="muted">{n.stageLabel}{n.intervals.length ? ` · ${n.intervals.join(', ')}` : ''}{n.set ? ' · realisation set' : ''}</span>
                    </div>
                    <div class="pop-line">{stateWord(s)} · last run {when(n.updated)}{n.ms != null ? ` (${fmt.duration(n.ms)})` : ''}</div>
                    {#if n.reads?.length}
                      <div class="pop-reads" data-chain-reads={n.id}>reads {n.reads.map(readText).join(' · ')}</div>
                      {#each n.reads.filter((r) => r.alternative) as r (r.role)}
                        <div class="pop-reason warn">not the model's {ROLE[r.role]}: {r.alternative} (choose it in Simulation model)</div>
                      {/each}
                    {/if}
                    {#each n.reasons as r, j (j)}<div class="pop-reason">{r}</div>{/each}
                    {#each n.notes.slice(0, 3) as note, j (j)}<div class="pop-note">{note}</div>{/each}
                  </div>
                {/each}
                <div class="pop-foot">Click to open this step</div>
              </div>
            </li>
          {/each}
        </ol>

        {#if numbers.length}
          <div class="nums">
            {#each numbers as x (x.key)}
              {@const s = nodeState(x.node)}
              {@const stale = s !== 'current'}
              <button class="num" class:stale class:secondary={x.key === 'pv'} onclick={() => open(x.node)} title={[x.note, stale ? `${stateWord(s)}: ${x.node.reasons.join('; ')}` : null].filter(Boolean).join('\n')} data-chain-number={x.key}>
                <span class="nl">{x.label}</span>
                <span class="nv">{x.value}</span>
                {#if x.change}
                  <span class="delta" class:up={x.up} class:down={x.up === false}>
                    from {x.was} <b>{x.change}</b>
                  </span>
                {:else if x.first}
                  <span class="delta">first run</span>
                {/if}
                {#if stale}<span class="tag">{s === 'running' || s === 'queued' ? 'updating' : 'out of date'}</span>{/if}
              </button>
            {/each}
            {#if !chain.byStage('volumes').length}
              <span class="muted small">volumes: not set up (Simulation model › Volumes)</span>
            {/if}
          </div>
        {/if}

        <div class="ctl">
          <Toggle label="Update downstream" checked={chain.autoUpdate} onchange={(on) => chain.setAutoUpdate(on)} />
          {#if roundText && !roundHidden && !roundOutdated && roundText.tone !== 'busy'}
            <span class="report" onmouseenter={() => (roundOpen = true)} onmouseleave={() => (roundOpen = false)} role="presentation">
              <button class="report-btn {roundText.tone}" aria-label="Last update" aria-describedby="chain-round" onfocus={() => (roundOpen = true)} onblur={() => (roundOpen = false)} onclick={() => (roundOpen = !roundOpen)} data-chain-round-icon>
                <Icon name={roundText.tone === 'ok' ? 'check' : 'warning'} size={13} />
              </button>
              <span class="pop right" id="chain-round" role="tooltip" class:show={roundOpen} data-chain-round>
                {roundText.text}
                <span class="pop-foot"><button class="link" onclick={() => (roundHidden = true)}>Hide</button></span>
              </span>
            </span>
          {/if}
          {#if chain.status && !chain.status.gridLoaded}
            <span class="muted small">grid not loaded</span>
          {:else if missing.length && !chain.busy}
            <Button size="sm" variant="primary" icon="refresh" onclick={() => chain.rebuild()} title="{fmt.plural(missing.length, 'step')} of the saved model {missing.length === 1 ? 'is' : 'are'} not in the grid (computed properties are not kept when the project is closed). Rebuild regenerates them from their recipes with the same seeds." data-chain-rebuild>
              Rebuild model
            </Button>
          {:else if outOfDate.length && !chain.busy}
            <Button size="sm" variant={chain.autoUpdate ? 'default' : 'primary'} icon="refresh" onclick={() => chain.update({ trigger: 'update of the out-of-date steps' })} title={outOfDate.map((n) => `${labelOf(n)}: ${n.reasons[0] ?? n.state}`).join('\n')} data-chain-update>
              Update {fmt.plural(outOfDate.length, 'step')}
            </Button>
          {:else if chain.busy}
            <span class="busy" role="status" data-chain-progress><span class="spinner"></span>{progress ?? 'updating'}</span>
          {/if}
        </div>
      {/if}
    </div>
  </section>
{/if}

<style>
  .strip {
    border-bottom: 1px solid var(--border);
    background: var(--surface);
    font-size: var(--fs-sm);
    position: relative;
    z-index: 3;
  }
  .row {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px var(--space-3);
    padding: 5px var(--space-4);
    min-height: 38px;
  }
  .title {
    width: 44px;
    font-weight: 600;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }
  .muted {
    color: var(--ink-2);
  }
  .small {
    font-size: var(--fs-xs);
  }
  .chips {
    list-style: none;
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 2px;
    margin: 0;
    padding: 0;
  }
  .chip-wrap {
    position: relative;
    display: flex;
    align-items: center;
    gap: 2px;
  }
  .arrow {
    color: var(--ink-3);
    padding: 0 1px;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 24px;
    padding: 0 8px;
    border-radius: 12px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink);
    font: inherit;
    cursor: pointer;
    white-space: nowrap;
  }
  .chip:hover {
    background: var(--surface-hover);
  }
  .chip:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .chip.stale,
  .chip.failed {
    border-color: var(--border-strong);
  }
  .count {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    flex: none;
    background: var(--success-ink);
  }
  .stale .dot,
  .dot.stale {
    background: var(--status-warning);
  }
  .failed .dot,
  .dot.failed {
    background: var(--status-critical);
  }
  .never .dot,
  .dot.never,
  .queued .dot,
  .dot.queued {
    background: transparent;
    border: 1.5px solid var(--ink-3);
  }
  .queued .dot,
  .dot.queued {
    border-color: var(--accent);
  }
  .running .dot,
  .dot.running {
    background: transparent;
    border: 2px solid var(--grid);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
  }
  .dot.current {
    background: var(--success-ink);
  }
  .pop {
    display: none;
    position: absolute;
    top: calc(100% + 4px);
    left: 0;
    min-width: 280px;
    max-width: 420px;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    padding: 8px 10px;
    z-index: 20;
    font-size: var(--fs-xs);
    line-height: 1.45;
    white-space: normal;
  }
  .pop.show {
    display: block;
  }
  .pop-node + .pop-node {
    border-top: 1px solid var(--border);
    margin-top: 6px;
    padding-top: 6px;
  }
  .pop-head {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-sm);
  }
  .pop-line {
    color: var(--ink-2);
  }
  .pop-reason {
    color: var(--ink);
    padding-left: 10px;
    position: relative;
  }
  .pop-reason::before {
    content: '–';
    position: absolute;
    left: 0;
    color: var(--ink-3);
  }
  .pop-reads {
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .off {
    font-size: var(--fs-xs);
    color: var(--ink);
    border: 1px solid var(--status-warning);
    border-radius: 999px;
    padding: 0 5px;
    line-height: 15px;
  }
  .pop-note {
    color: var(--ink-2);
    font-style: italic;
  }
  .pop-foot {
    margin-top: 6px;
    color: var(--ink-3);
  }
  /* the headline numbers stay on the chips' row when there is room (one header row, UX-22) */
  .nums {
    order: 1;
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 2px var(--space-2);
  }
  .num {
    display: inline-flex;
    align-items: baseline;
    gap: 5px;
    border: 0;
    background: transparent;
    padding: 2px 6px;
    border-radius: var(--radius-sm);
    color: var(--ink);
    font: inherit;
    cursor: pointer;
    white-space: nowrap;
  }
  /* narrow windows: pore volume gives way to HCPV and the in-place volume */
  @container view (max-width: 1072px) {
    .num.secondary {
      display: none;
    }
  }
  .num:hover {
    background: var(--surface-hover);
  }
  .nl {
    color: var(--ink-2);
  }
  .nv {
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .num.stale .nv,
  .num.stale .delta {
    opacity: 0.45;
  }
  .delta {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .delta b {
    font-weight: 600;
    color: var(--ink);
  }
  .tag {
    font-size: var(--fs-xs);
    color: var(--ink);
    border: 1px solid var(--status-warning);
    border-radius: 999px;
    padding: 0 6px;
    line-height: 16px;
  }
  .ctl {
    order: 2;
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin-left: auto;
  }
  .busy {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    color: var(--ink-2);
  }
  .spinner {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    border: 2px solid var(--grid);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
    flex: none;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .report {
    position: relative;
    display: inline-flex;
  }
  .report-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 24px;
    height: 24px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    cursor: pointer;
    color: var(--success-ink);
  }
  .report-btn.warn {
    color: var(--status-warning);
  }
  .report-btn:hover {
    background: var(--surface-hover);
  }
  .report-btn:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .pop.right {
    left: auto;
    right: 0;
    color: var(--ink);
  }
  .pop .pop-foot {
    display: block;
  }
  .link {
    border: 0;
    background: none;
    padding: 0;
    color: var(--accent);
    font: inherit;
    cursor: pointer;
    text-decoration: underline;
  }
</style>
