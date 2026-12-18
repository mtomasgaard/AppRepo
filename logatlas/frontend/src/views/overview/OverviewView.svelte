<!--
  Overview: project chooser when nothing is open; otherwise what the project holds -
  headline numbers, wells, zones, curve coverage and load warnings.
-->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import type { WellInfo } from '$lib/api/types';
  import StatTile from '$lib/ui/StatTile.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import ProjectChooser from './ProjectChooser.svelte';
  import ZoneSummary from './ZoneSummary.svelte';
  import CoverageMatrix from './CoverageMatrix.svelte';

  let choosing = $state(false);
  const s = $derived(project.summary);
  // close the chooser once a (new) project has loaded
  $effect(() => {
    if (project.generation) choosing = false;
  });

  const stats = $derived.by(() => {
    if (!s) return null;
    const logged = s.wells.filter((w) => w.nSamples > 0);
    const metres = logged.reduce((acc, w) => acc + Math.max(0, (w.mdMax ?? 0) - (w.mdMin ?? 0)), 0);
    return {
      wells: s.wells.length,
      logged: logged.length,
      curves: s.curves.length,
      continuous: s.curves.filter((c) => c.kind === 'continuous').length,
      zones: s.zones.length,
      metres,
      samples: logged.reduce((acc, w) => acc + w.nSamples, 0),
    };
  });

  const wellColumns = [
    { key: 'name', label: 'Well' },
    // depths in whole metres in every row (a shallow top of 81.96 m among 3,000-m values, UX-34)
    { key: 'mdMin', label: 'MD top', unit: 'm', format: (v: unknown) => fmt.int(v as number) },
    { key: 'mdMax', label: 'MD base', unit: 'm', format: (v: unknown) => fmt.int(v as number) },
    { key: 'tvdssMin', label: 'TVDSS top', unit: 'm', format: (v: unknown) => fmt.int(v as number) },
    { key: 'tvdssMax', label: 'TVDSS base', unit: 'm', format: (v: unknown) => fmt.int(v as number) },
    { key: 'maxInclination', label: 'Max incl.', unit: '°', format: (v: unknown, r: WellRow) => (v == null && r.meta?.trajectory === 'vertical' ? '0 (assumed)' : fmt.fixed(v as number, 1)),
      title: 'Maximum inclination from vertical along the well path' },
    { key: 'nCurves', label: 'Curves' },
    { key: 'nSamples', label: 'Samples', format: (v: unknown) => fmt.int(v as number) },
    { key: 'zoneList', label: 'Zones penetrated', sortValue: (r: WellRow) => r.zones.length },
  ];
  type WellRow = WellInfo & { nCurves: number; zoneList: string };

  /**
   * Load warnings grouped by what they say: "NX7-1.las: depth unit F converted to metres" x 180
   * files is one line with a count, not 180 lines. A large field has hundreds of them.
   */
  const warningGroups = $derived.by(() => {
    const groups = new Map<string, string[]>();
    for (const w of s?.warnings ?? []) {
      const i = w.indexOf(': ');
      const subject = i > 0 && i <= 80 ? w.slice(0, i) : '';
      const text = subject ? w.slice(i + 2) : w;
      const g = groups.get(text);
      if (g) g.push(subject);
      else groups.set(text, [subject]);
    }
    return [...groups]
      .map(([text, subjects]) => ({ text, subjects }))
      .sort((x, y) => y.subjects.length - x.subjects.length);
  });
  const subjectList = (subjects: string[]) =>
    subjects.slice(0, 12).join(', ') + (subjects.length > 12 ? ` and ${fmt.int(subjects.length - 12)} more` : '');
  const wellRows = $derived<WellRow[]>(
    (s?.wells ?? []).map((w) => ({ ...w, nCurves: w.curves.length, zoneList: w.zones.join(', ') || '–' })),
  );
</script>

<div class="view-page">
  {#if !s || choosing}
    <ProjectChooser oncancel={s ? () => (choosing = false) : undefined} />
  {:else if stats}
    <header class="head">
      <div class="titles">
        <h1>{s.name}</h1>
        <p class="meta">
          {#if s.description}<span>{s.description}</span>{/if}
        </p>
        {#if s.attribution}<p class="meta small attr">{s.attribution}</p>{/if}
        <p class="meta small">
          {#if s.crs}<span>CRS {s.crs}</span><span class="sep">·</span>{/if}
          {#if s.path}<span class="mono path" title={s.path}>{s.path}</span>{/if}
        </p>
      </div>
      <Button icon="folder" onclick={() => (choosing = true)}>Switch project</Button>
    </header>

    <div class="tiles">
      <StatTile label="Wells" value={fmt.int(stats.wells)} detail={s.bounds ? `${fmt.int((s.bounds.xmax - s.bounds.xmin) / 1000)} × ${fmt.int((s.bounds.ymax - s.bounds.ymin) / 1000)} km area` : undefined} />
      <StatTile label="Wells with logs" value={fmt.int(stats.logged)} detail="{fmt.compact(stats.samples)} samples" />
      <StatTile label="Curves" value={fmt.int(stats.curves)} detail="{stats.continuous} continuous · {stats.curves - stats.continuous} discrete" />
      <StatTile label="Zones" value={fmt.int(stats.zones)} detail={s.focusZones.length ? `${s.focusZones.length} focus: ${s.focusZones.join(', ')}` : 'no focus interval set'} />
      <StatTile label="Logged interval" value={fmt.compact(stats.metres) + ' m'} detail="sum of MD ranges with logs" />
    </div>

    {#if s.warnings.length}
      <details class="warnings" aria-label="Load warnings" open={warningGroups.length <= 3} data-load-warnings>
        <summary class="w-head">
          <span class="w-ic"><Icon name="warning" size={15} /></span>
          <span class="w-title">{fmt.plural(s.warnings.length, 'load warning')}</span>
          <span class="w-sub">skipped or adjusted while opening</span>
        </summary>
        <ul>
          {#each warningGroups as g (g.text)}
            {#if g.subjects.length > 1}
              <li title={subjectList(g.subjects)}>{g.text} <span class="w-n">× {fmt.int(g.subjects.length)}</span></li>
            {:else}
              <li>{g.subjects[0] ? `${g.subjects[0]}: ` : ''}{g.text}</li>
            {/if}
          {/each}
        </ul>
      </details>
    {/if}

    <div class="view-grid">
      <div class="span-12">
        <Card title="Wells" subtitle="Click a row to highlight the well in every view">
          <DataTable
            rows={wellRows}
            columns={wellColumns}
            rowKey="name"
            maxHeight="360px"
            selectedKey={ui.highlightedWell}
            onrowclick={(r) => (ui.highlightedWell = ui.highlightedWell === r.name ? null : r.name)}
            exportName="wells"
            caption="Wells in the project"
          />
        </Card>
      </div>
      <div class="span-8">
        <CoverageMatrix wells={s.wells.filter((w) => w.curves.length > 0)} curves={s.curves.filter((c) => c.family !== 'geometry')} unlogged={s.wells.length - stats.logged} />
      </div>
      <div class="span-4">
        <ZoneSummary zones={s.zones} totalWells={stats.wells} focus={s.focusZones} />
      </div>
    </div>
  {/if}
</div>

<style>
  .head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
  }
  .titles {
    min-width: 0;
  }
  .meta {
    color: var(--ink-2);
    margin-top: 4px;
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    max-width: 900px;
  }
  .small {
    font-size: var(--fs-sm);
    margin-top: 2px;
  }
  .sep {
    color: var(--ink-3);
  }
  .path {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 560px;
  }
  .tiles {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 12px;
  }
  @container view (max-width: 1032px) {
    .tiles {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
  }
  .warnings {
    border: 1px solid var(--border);
    border-left: 3px solid var(--status-warning);
    border-radius: var(--radius-sm);
    background: var(--surface);
    padding: 10px 14px;
  }
  .w-head {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    cursor: pointer;
    list-style: none;
  }
  .w-head::-webkit-details-marker {
    display: none;
  }
  .w-head::after {
    content: 'Show';
    margin-left: auto;
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .warnings[open] .w-head::after {
    content: 'Hide';
  }
  .w-n {
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .w-ic {
    color: var(--status-warning);
    display: grid;
  }
  .w-title {
    font-weight: 600;
  }
  .w-sub {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  ul {
    margin: 6px 0 0;
    padding-left: 24px;
    color: var(--ink);
    font-size: var(--fs-sm);
    max-height: 180px;
    overflow: auto;
  }
  li + li {
    margin-top: 2px;
  }
</style>
