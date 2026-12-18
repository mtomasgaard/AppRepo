<!--
  The chain 1 Facies -> 2 Porosity -> 3 Permeability -> 4 N/G. Each row says what the step
  stands for now: the property it wrote / points at, and whether that covers the current zone.
-->
<script lang="ts">
  import type { ModelingDescription } from '$lib/api/types.modeling';
  import Icon from '$lib/ui/Icon.svelte';
  import { chain } from '$lib/workflow/chain.svelte';
  import { stepOutput } from './job';
  import { modeling, STEPS, type StepId } from './store.svelte';

  interface Props {
    desc: ModelingDescription | undefined;
  }
  let { desc }: Props = $props();

  function status(id: StepId): { text: string; done: boolean; warn?: boolean; title?: string } {
    const s = modeling.steps[id];
    const out = stepOutput(id, desc);
    if (s.source === 'existing') return out ? { text: `uses ${out}`, done: true } : { text: 'no property chosen', done: false, warn: true };
    if (!out) {
      // a stored step whose property is not in the grid (a reopened project)
      const stored = chain.node(s.outName.trim());
      if (stored && stored.missing.length)
        return { text: `${stored.id} · not in the grid, rebuild`, done: false, warn: true, title: stored.reasons.join('\n') };
      if (id === 'ntg' && s.ntgRoute === 'facies') return { text: 'from facies, not written yet', done: false };
      return { text: `${s.curve ?? 'no curve'} · not run yet`, done: false };
    }
    const entry = modeling.properties?.properties.find((p) => p.name === out);
    const zones = entry?.intervals.map((i) => i.interval) ?? [];
    const zone = modeling.zone ?? null;
    // the model chain knows whether the stored result still matches its inputs
    const node = chain.producing(out);
    const chainState =
      chain.running === node?.id ? 'updating…' : node && node.state !== 'current' ? (node.state === 'failed' ? 'update failed' : 'out of date') : null;
    if (chainState) return { text: `${out} · ${chainState}`, done: false, warn: true, title: node?.reasons.join('\n') };
    if (entry?.derivedFrom) return { text: `${out} · whole grid`, done: true };
    if (zone && zones.length && !zones.includes(zone)) return { text: `${out} · not in ${zone} yet`, done: false, warn: true };
    return { text: `${out}${zones.length ? ' · ' + zones.join(', ') : ''}`, done: true };
  }
</script>

<ol class="stepper" aria-label="Modelling chain">
  {#each STEPS as st (st.id)}
    {@const s = status(st.id)}
    <li>
      <button
        type="button"
        class:active={modeling.step === st.id}
        aria-current={modeling.step === st.id ? 'step' : undefined}
        onclick={() => (modeling.step = st.id)}
        data-modeling-step={st.id}
      >
        <span class="n" class:done={s.done}>
          {#if s.done}<Icon name="check" size={12} />{:else}{st.n}{/if}
        </span>
        <span class="txt">
          <span class="label">{st.label}</span>
          <span class="status" class:warn={s.warn} title={s.title}>{s.text}</span>
        </span>
      </button>
    </li>
  {/each}
</ol>

<style>
  .stepper {
    list-style: none;
    margin: 0;
    padding: 8px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    border-bottom: 1px solid var(--border);
    position: relative;
  }
  button {
    width: 100%;
    display: flex;
    gap: 10px;
    align-items: center;
    text-align: left;
    border: 0;
    background: transparent;
    color: var(--ink);
    padding: 5px 8px;
    border-radius: var(--radius-sm);
    cursor: pointer;
    font: inherit;
  }
  button:hover {
    background: var(--surface-hover);
  }
  button.active {
    background: var(--accent-wash);
  }
  button:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .n {
    width: 22px;
    height: 22px;
    flex: none;
    border-radius: 50%;
    border: 1px solid var(--border-strong);
    background: var(--surface);
    display: grid;
    place-items: center;
    font-size: var(--fs-xs);
    font-weight: 600;
    color: var(--ink-2);
  }
  .active .n {
    border-color: var(--accent);
    color: var(--accent-ink);
  }
  .n.done {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--on-fill);
  }
  .txt {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .label {
    font-weight: 600;
  }
  .status {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .status.warn {
    color: var(--ink);
  }
  .status.warn::before {
    content: '';
    display: inline-block;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--status-warning);
    margin-right: 5px;
    vertical-align: 1px;
  }
</style>
