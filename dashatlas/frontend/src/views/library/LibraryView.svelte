<!--
  The plot library: every plot type rendered on the sample data, grouped. A card adds the plot
  to the current dashboard page (bound like the sample, ready to re-bind).
-->
<script lang="ts">
  import { byGroup } from '$lib/plots/registry';
  import PlotView from '$lib/plots/PlotView.svelte';
  import Glyph from '$lib/plots/Glyph.svelte';
  import { data } from '$lib/data/store.svelte';
  import { app } from '$lib/state/app.svelte';
  import { dash } from '$lib/dash/model.svelte';
  import type { PlotDef } from '$lib/plots/types';

  let q = $state('');
  const groups = $derived(
    byGroup()
      .map(([g, name, list]) => [g, name, list.filter((p) => !q || `${p.name} ${p.blurb}`.toLowerCase().includes(q.toLowerCase()))] as const)
      .filter(([, , l]) => l.length),
  );
  const count = $derived(byGroup().reduce((n, [, , l]) => n + l.length, 0));

  // render cards only once they scroll into view
  let seen = $state<Record<string, boolean>>({});
  function lazy(node: HTMLElement, id: string) {
    const io = new IntersectionObserver((es) => {
      if (es.some((e) => e.isIntersecting)) {
        seen[id] = true;
        io.disconnect();
      }
    }, { rootMargin: '200px' });
    io.observe(node);
    return { destroy: () => io.disconnect() };
  }

  function add(p: PlotDef) {
    dash.addPlot(p.id);
    app.view = 'dashboard';
  }
</script>

<div class="lib">
  <header>
    <h1>Plot library <span>{count} plot types</span></h1>
    <input type="search" placeholder="Find a plot" bind:value={q} aria-label="Find a plot" />
  </header>
  <div class="scroll">
    {#each groups as [g, name, list] (g)}
      <section>
        <h2>{name}</h2>
        <div class="grid">
          {#each list as p (p.id)}
            <article class="card" use:lazy={p.id} data-lib={p.id}>
              <div class="head">
                <Glyph name={p.glyph} />
                <div class="t"><b>{p.name}</b><small>{p.blurb}</small></div>
                <button class="add" onclick={() => add(p)} title="Add to dashboard" aria-label="Add {p.name} to the dashboard">+</button>
              </div>
              <div class="plot">
                {#if seen[p.id] && data.metas.length}
                  <PlotView def={p} dataset={p.sample.dataset} bind={p.sample.bind} opts={p.sample.opts} dataset2={p.sample.dataset2} bind2={p.sample.bind2} />
                {/if}
              </div>
            </article>
          {/each}
        </div>
      </section>
    {/each}
  </div>
</div>

<style>
  .lib { display: flex; flex-direction: column; height: 100%; }
  header { display: flex; align-items: center; gap: 16px; padding: 10px 16px; border-bottom: 1px solid var(--border); background: var(--surface); }
  h1 { font-size: var(--fs-md); margin: 0; font-weight: 600; flex: 1; }
  h1 span { color: var(--ink-2); font-weight: 400; margin-left: 8px; font-size: var(--fs-sm); }
  input { height: var(--control-h); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface); color: var(--ink); padding: 0 10px; width: 240px; }
  .scroll { overflow: auto; flex: 1; padding: 8px 16px 24px; }
  h2 { font-size: var(--fs-sm); color: var(--ink-2); font-weight: 600; margin: 18px 0 8px; text-transform: uppercase; letter-spacing: 0.04em; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 12px; }
  .card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); display: flex; flex-direction: column; height: 300px; }
  .head { display: flex; align-items: center; gap: 10px; padding: 8px 10px 4px; color: var(--ink-2); }
  .t { flex: 1; display: flex; flex-direction: column; min-width: 0; }
  .t b { color: var(--ink); font-size: var(--fs-sm); font-weight: 600; }
  .t small { font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .add { width: 26px; height: 26px; border-radius: 6px; border: 1px solid var(--border-strong); background: var(--surface); color: var(--ink-2); cursor: pointer; font-size: 16px; line-height: 1; }
  .add:hover { color: var(--accent-ink); border-color: var(--accent); }
  .plot { flex: 1; min-height: 0; position: relative; }
</style>
