<!-- The six steps with a one-line state each. Grid steps say so when no grid is loaded. -->
<script lang="ts">
  import Icon from '$lib/ui/Icon.svelte';
  import { fmt } from '$lib/charts/fmt';
  import { project } from '$lib/state/project.svelte';
  import { chain } from '$lib/workflow/chain.svelte';
  import { sr, STEPS, type StepId } from './store.svelte';
  import type { SimQueries } from './queries.svelte';
  import { contactsText, gridSwState, inPlaceText, lastCheck, rockTypingText } from './summary.svelte';
  import { FUNCTION_SHORT, su } from './units';

  let { q }: { q: SimQueries } = $props();
  const grid = $derived(project.summary?.grid ?? null);

  const status = $derived.by<Record<StepId, { text: string; tone: 'ok' | 'todo' | 'warn' | 'off' }>>(() => {
    const swState = gridSwState(q);
    const assigned = Object.values(sr.roles).filter((v) => v != null && v !== '').length;
    const ip = inPlaceText(q);
    const chk = lastCheck.value;
    const modelSaved = !!q.model && sr.savedModelKey === JSON.stringify(q.model);
    const staleDerived = chain.byStage('derived').filter((n) => n.state !== 'current').map((n) => n.id);
    const volNode = chain.byStage('volumes')[0];
    return {
      // without a free-water level nothing downstream can be computed: not done (UX-25 / B-03)
      1: sr.fluid.fwl == null
        ? { text: 'needs an FWL', tone: 'todo' }
        : { text: contactsText() + (sr.contactsDirty ? ' · unsaved' : ''), tone: sr.contactsDirty ? 'warn' : 'ok' },
      2: sr.fluid.fwl == null
        ? { text: 'needs an FWL', tone: 'todo' }
        : q.qc
          ? { text: `${FUNCTION_SHORT[sr.fn]} ${rockTypingText()} · RMSE ${su(q.qc.overall.rmse)}`, tone: modelSaved ? 'ok' : 'warn' }
          : q.qcQuery.error
            ? { text: 'fit failed', tone: 'warn' }
            : { text: q.qcQuery.loading ? 'fitting…' : 'not fitted', tone: 'todo' },
      3: !grid
        ? { text: 'needs the grid', tone: 'off' }
        : swState === 'none'
          ? { text: 'not applied yet', tone: 'todo' }
          : { text: `${sr.applied?.name} · ${swState}`, tone: swState === 'outdated' ? 'warn' : 'ok' },
      4: !grid
        ? { text: 'needs the grid', tone: 'off' }
        : staleDerived.length
          ? { text: `${staleDerived.join(', ')} out of date`, tone: 'warn' }
          : { text: `${assigned} of 11 simulator roles assigned`, tone: assigned >= 3 ? 'ok' : 'todo' },
      5: !grid
        ? { text: 'needs the grid', tone: 'off' }
        : volNode && volNode.state !== 'current'
          ? { text: `stored volumes out of date`, tone: 'warn' }
          : ip
            ? { text: `${ip.label} ${ip.value}`, tone: 'ok' }
            : { text: 'needs a Sw property', tone: 'todo' },
      6: !grid
        ? { text: 'needs the grid', tone: 'off' }
        : chk
          ? {
              text: `${fmt.plural(chk.counts.fail, 'fail')} · ${fmt.plural(chk.counts.warn, 'warning')}`,
              tone: chk.status === 'fail' ? 'warn' : 'ok',
            }
          : { text: 'not run yet', tone: 'todo' },
    };
  });
</script>

<nav class="stepper" aria-label="Steps">
  <ol>
    {#each STEPS as s (s.id)}
      {@const st = status[s.id]}
      <li>
        <button class:active={sr.step === s.id} class:off={st.tone === 'off'} aria-current={sr.step === s.id ? 'step' : undefined} onclick={() => (sr.step = s.id)}>
          <span class="num" class:ok={st.tone === 'ok'} class:warn={st.tone === 'warn'}>
            {#if st.tone === 'ok'}<Icon name="check" size={12} stroke={2.4} />{:else}{s.id}{/if}
          </span>
          <span class="txt">
            <span class="lbl">{s.label}</span>
            <span class="st">{st.text}</span>
          </span>
        </button>
      </li>
    {/each}
  </ol>
</nav>

<style>
  .stepper {
    width: 218px;
    flex: none;
    border-right: 1px solid var(--border);
    background: var(--surface);
    overflow-y: auto;
    padding: var(--space-3) var(--space-2);
  }
  ol {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
    position: relative;
  }
  button {
    display: flex;
    gap: 10px;
    align-items: flex-start;
    width: 100%;
    text-align: left;
    border: 0;
    background: transparent;
    padding: 8px 8px;
    border-radius: var(--radius-sm);
    cursor: pointer;
    color: var(--ink);
    font: inherit;
  }
  button:hover {
    background: var(--surface-hover);
  }
  button.active {
    background: var(--surface-active);
  }
  button.off .lbl {
    color: var(--ink-2);
  }
  .num {
    flex: none;
    width: 20px;
    height: 20px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    font-size: var(--fs-xs);
    font-weight: 600;
    border: 1.5px solid var(--border-strong);
    color: var(--ink-2);
    margin-top: 1px;
  }
  .num.ok {
    border-color: var(--success-ink);
    color: var(--success-ink);
  }
  .num.warn {
    border-color: var(--status-warning);
    color: var(--ink);
  }
  .active .num {
    border-color: var(--accent);
    color: var(--accent);
  }
  .txt {
    display: flex;
    flex-direction: column;
    min-width: 0;
    gap: 1px;
  }
  .lbl {
    font-weight: 500;
    font-size: var(--fs-sm);
  }
  .st {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
</style>
