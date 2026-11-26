<!--
  Dock panel "Log" (UX-12): the focus well's tracks next to the map / 3D view, drawn with the log
  viewer's own drawing (views/logs/draw.ts): zone track, the automatic tracks that fit, the
  marking as bands with flags, manual exclusions hatched, samples outside the filter veiled.
  The focus well is the highlighted one (a click on a well in the map or 3D changes it), else the
  first well with logs. MD axis over the zones in the filter (the whole well without zones).
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { WellLogs } from '$lib/api/types';
  import type { FilterIntervals } from '$lib/api/types.quality';
  import { setupCanvas } from '$lib/charts/canvas';
  import { chartTheme, curveColor, zoneColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { maskByRuns } from '$lib/link/runs';
  import { filter } from '$lib/state/filter.svelte';
  import { marking } from '$lib/state/marking.svelte';
  import { project } from '$lib/state/project.svelte';
  import { quality } from '$lib/state/quality.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Select from '$lib/ui/Select.svelte';
  import { DepthMap } from '$views/logs/axis';
  import { drawSingle, yOf, type ExclusionMark, type PlacedTrack } from '$views/logs/draw';
  import { filterIsActive, mdPassMask } from '$views/logs/quality';
  import { logs } from '$views/logs/store.svelte';
  import { autoLayout } from '$views/logs/tracks';

  let { height }: { height: number } = $props();

  const logged = $derived(filter.activeWells.filter((w) => (project.well(w)?.nSamples ?? 0) > 0));
  let picked = $state<string | null>(null);
  /** the focus well: highlighted on the map / in 3D, else the one picked here, else the first */
  const well = $derived.by(() => {
    const h = ui.highlightedWell;
    if (h && (project.well(h)?.nSamples ?? 0) > 0) return h;
    if (picked && logged.includes(picked)) return picked;
    return logged[0] ?? null;
  });
  const info = $derived(well ? project.well(well) : undefined);
  const tracks = $derived(autoLayout((info?.curves ?? []).map((c) => project.curve(c)).filter((c) => !!c && c.family !== 'geometry') as NonNullable<ReturnType<typeof project.curve>>[]));

  const q = createQuery<WellLogs>(() =>
    well ? { method: 'well_logs', params: { well, curves: tracks.flatMap((t) => t.curves.map((c) => c.curve)), maxSamples: 3000 } } : null,
  );
  const d = $derived(q.data && q.data.well === well ? q.data : null);
  const fi = createQuery<FilterIntervals>(() =>
    well && filterIsActive() ? { method: 'filter_intervals', params: { filter: filter.value, wells: [well] } } : null,
  );

  // ---- layout: depth column, zone track, as many tracks as fit (at least 70 px each)
  let w = $state(0);
  const HEAD = 34;
  const TH = 22; // track-name row
  const bodyH = $derived(Math.max(60, height - HEAD - TH - 6));
  const DEPTH = 66;
  const ZONE = 34;
  const placed = $derived.by<PlacedTrack[]>(() => {
    const avail = Math.max(0, w - DEPTH - ZONE);
    const n = Math.max(1, Math.min(tracks.length, Math.floor(avail / 70)));
    const shown = tracks.slice(0, n);
    const sum = shown.reduce((a, t) => a + t.weight, 0) || 1;
    let x = DEPTH + ZONE;
    return shown.map((t) => {
      const tw = Math.floor((avail * t.weight) / sum);
      const p = { track: t, x, w: tw };
      x += tw;
      return p;
    });
  });
  const hidden = $derived(tracks.length - placed.length);

  /** MD window: the zones in the filter in this well (the whole logged well without them) */
  const span = $derived.by<[number, number] | null>(() => {
    if (!d || !d.md.length) return null;
    const zs = d.zoneIntervals.filter((iv) => filter.activeZones.includes(iv.zone));
    if (zs.length) {
      const a = Math.min(...zs.map((z) => z.topMd));
      const b = Math.max(...zs.map((z) => z.baseMd));
      const pad = Math.max(2, (b - a) * 0.04);
      return [a - pad, b + pad];
    }
    return [d.md[0], d.md[d.md.length - 1]];
  });

  const pass = $derived(d && fi.data ? (() => {
    const fw = fi.data.wells.find((x) => x.name === well);
    return fw ? mdPassMask(d.md, fw.pass) : null;
  })() : null);
  const marked = $derived(marking.active && d && well ? maskByRuns(d.md, marking.runsOf(well)) : null);
  const markInfo = $derived(well && marking.active ? marking.well(well) : undefined);

  let canvas = $state<HTMLCanvasElement>();
  $effect(() => {
    const t = chartTheme();
    if (!canvas || !d || !span || !w) return;
    const scale = { top: span[0], base: span[1], height: bodyH };
    const y = yOf(scale);
    const exclusions: ExclusionMark[] = quality.exclusions
      .filter((ex) => ex.well === well)
      .map((ex) => ({
        spans: [[y(ex.mdMin), y(ex.mdMax)]],
        trackIds: ex.curves.length ? new Set(placed.filter((p) => p.track.curves.some((c) => ex.curves.includes(c.curve))).map((p) => p.track.id)) : null,
        label: ex.reason || 'Excluded',
        hover: false,
      }));
    const zc = new Map(project.summary!.zones.map((z) => [z.name, zoneColor(z.name)]));
    const width = placed.length ? placed[placed.length - 1].x + placed[placed.length - 1].w : DEPTH + ZONE;
    const ctx = setupCanvas(canvas, width, bodyH);
    drawSingle({
      ctx, width, height: bodyH, theme: t,
      depthX: 0, depthW: DEPTH, zoneX: DEPTH, zoneW: ZONE,
      tracks: placed, scale, axis: 'md',
      data: { md: d.md, tvdss: d.tvdss, zone: d.zone, curves: d.curves },
      intervals: d.zoneIntervals, tops: d.tops, showPicks: false,
      zoneColor: (n) => zc.get(n) ?? t.other,
      curveInfo: (n) => project.curve(n),
      pass, cutoffs: [], cursor: null, hoverZone: null,
      exclusions, selection: null, marked,
      map: DepthMap.identity(), rowKeep: null,
    });
  });

  function openInLogViewer() {
    if (!well) return;
    logs.well = well;
    ui.view = 'logs';
  }
</script>

<section class="panel" style:height="{height}px" bind:clientWidth={w} aria-label="Logs of {well ?? 'no well'}" data-log-panel={well}>
  <header>
    <Select label="Well" hideLabel value={well ?? ''} options={logged} width="140px"
      onchange={(v) => { picked = v; ui.highlightedWell = v; }} />
    {#if markInfo?.nMarked}<span class="mk num" title="marked samples of this well">{fmt.int(markInfo.nMarked)} marked</span>{/if}
    <span class="n num">{d ? `n = ${fmt.int(d.nTotal)}` : ''}{hidden > 0 ? ` · +${hidden} tracks` : ''}</span>
    <IconButton icon="logs" size="sm" label="Open in the Log viewer" onclick={openInLogViewer} />
  </header>
  {#if !well}
    <EmptyState compact title="No well with logs in the filter" icon="filter" />
  {:else}
    <div class="heads" style:height="{TH}px">
      <span class="h" style:left="0" style:width="{DEPTH}px">MD · TVDSS</span>
      <span class="h" style:left="{DEPTH}px" style:width="{ZONE}px">Zone</span>
      {#each placed as p (p.track.id)}
        <span class="h" style:left="{p.x}px" style:width="{p.w}px" title={p.track.curves.map((c) => c.curve).join(', ')}>
          {#each p.track.curves.slice(0, 2) as c (c.curve)}<i style:background={p.track.kind === 'discrete' ? 'var(--ink-3)' : curveColor(c.curve)}></i>{c.curve} {/each}
        </span>
      {/each}
    </div>
    <div class="body" style:height="{bodyH}px">
      <canvas bind:this={canvas}></canvas>
      <LoadingVeil show={q.loading && !d} />
    </div>
  {/if}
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
  .n {
    margin-left: auto;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    white-space: nowrap;
  }
  .mk {
    font-size: var(--fs-xs);
    padding: 0 6px;
    border-radius: 999px;
    background: var(--mark-wash);
    white-space: nowrap;
  }
  .heads {
    position: relative;
    flex: none;
    border-bottom: 1px solid var(--border);
  }
  .h {
    position: absolute;
    top: 0;
    bottom: 0;
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 0 4px;
    overflow: hidden;
    white-space: nowrap;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .h i {
    display: inline-block;
    width: 10px;
    height: 2px;
    flex: none;
  }
  .body {
    position: relative;
    flex: none;
    overflow: hidden;
  }
</style>
