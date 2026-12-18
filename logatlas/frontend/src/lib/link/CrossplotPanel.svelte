<!--
  Dock panel: two curves against each other (`kind="xy"`), or one curve against depth
  (`kind="depth"`, depth increasing downward) under the global filter. Lasso or box points to
  mark them in the view above; whatever is marked elsewhere keeps its colour while the rest
  recedes.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { CrossplotResult } from '$lib/api/types.stats';
  import { fmt } from '$lib/charts/fmt';
  import Crossplot from '$lib/plots/Crossplot.svelte';
  import { continuousCurves, discreteCurves, isLogCurve } from '$lib/plots/curves';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import { dock } from './dock.svelte';

  /** height available to the panel, px */
  let { height, kind = 'xy' }: { height: number; kind?: 'xy' | 'depth' } = $props();

  const depth = $derived(kind === 'depth');
  const curveOpts = $derived(continuousCurves().map((c) => c.name));
  const colorOpts = $derived([
    { value: 'none', label: 'One colour' },
    ...(project.summary?.zones.length ? [{ value: 'zone', label: 'By zone' }] : []),
    ...discreteCurves().map((c) => ({ value: c.name, label: `By ${c.name}` })),
  ]);
  const x = $derived(depth ? dock.depthCurve : dock.x);
  const y = $derived(depth ? dock.depthAxis : dock.y);
  const color = $derived(colorOpts.some((o) => o.value === dock.colorBy) ? dock.colorBy : 'none');

  const q = createQuery<CrossplotResult>(() =>
    x && y
      ? {
          method: 'crossplot',
          params: {
            x,
            y,
            ...(color !== 'none' ? { color } : {}),
            logX: depth ? dock.depthLog : dock.logX,
            logY: depth ? false : dock.logY,
            maxPoints: 6000,
            filter: filter.value,
          },
        }
      : null,
  );
  const d = $derived(q.data && q.data.x.curve === x && q.data.y.curve === y ? q.data : null);

  let panelW = $state(0);
  const narrow = $derived(panelW > 0 && panelW < 540);
  const selW = $derived(narrow ? '84px' : '104px');

  const HEAD = 34;
  const plotHeight = $derived(Math.max(120, height - HEAD - 20));
</script>

<section class="panel" style:height="{height}px" bind:clientWidth={panelW} aria-label={depth ? `${x} against depth` : `Crossplot of ${y} against ${x}`}>
  <header>
    {#if depth}
      <Select label="Curve" hideLabel bind:value={dock.depthCurve} options={curveOpts} onchange={(v) => (dock.depthLog = isLogCurve(v))} width={selW} />
      <span class="vs">against</span>
      <Segmented label="Depth axis" size="sm" bind:value={dock.depthAxis} options={[{ value: 'TVDSS', label: 'TVDSS' }, { value: 'MD', label: 'MD' }]} />
    {:else}
      <Select label="X" hideLabel bind:value={dock.x} options={curveOpts} onchange={(v) => (dock.logX = isLogCurve(v))} width={selW} />
      <span class="vs">×</span>
      <Select label="Y" hideLabel bind:value={dock.y} options={curveOpts} onchange={(v) => (dock.logY = isLogCurve(v))} width={selW} />
    {/if}
    <Select label="Colour" hideLabel bind:value={dock.colorBy} options={colorOpts} width={narrow ? '96px' : '110px'} />
    <Segmented label="Marking tool" size="sm" bind:value={dock.tool} options={[{ value: 'lasso', label: 'Lasso' }, { value: 'box', label: 'Box' }]} />
    {#if !narrow}<span class="n num" class:stale={q.stale}>{d ? `n = ${fmt.int(d.nTotal)}${d.decimated ? ` · ${fmt.compact(d.nShown)} shown` : ''}` : ''}</span>{/if}
  </header>
  <div class="body" class:stale={q.stale}>
    {#if q.error && !d}
      <ErrorNotice error={q.error} onretry={q.refetch} compact />
    {:else if d && d.nTotal === 0}
      <EmptyState compact title="No samples with both {x} and {depth ? 'a depth' : y}" icon="filter" />
    {:else if d}
      <Crossplot data={d} tool={dock.tool} height={plotHeight} reverseY={depth} compact />
    {/if}
    <LoadingVeil show={q.loading && !d} />
  </div>
</section>

<style>
  .panel {
    flex: 1 1 0;
    min-width: 0;
    display: flex;
    flex-direction: column;
    padding: 0 12px;
  }
  header {
    flex: none;
    height: 34px;
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }
  .vs {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .n {
    margin-left: auto;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .n.stale {
    opacity: 0.55;
  }
  .body {
    flex: 1;
    min-height: 0;
    position: relative;
    overflow: hidden;
    transition: opacity 0.2s;
  }
  .body.stale {
    opacity: 0.6;
  }
</style>
