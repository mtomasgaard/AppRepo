<!--
  The container every chart / table lives in.

  <Card title="Porosity by zone" subtitle="n = 18,240 samples · thickness-weighted" stale={q.stale}>
    {#snippet actions()}<Select ... />{/snippet}
    <PlotFigure plot={...} />
    {#snippet table()}<DataTable rows={...} columns={...} />{/snippet}
  </Card>

  - `table` snippet present -> a chart/table toggle appears in the header (the
    accessible twin of every chart; the data must be reachable as a table).
  - `stale` fades the body (previous render held while refetching).
  - `fill` makes the body grow to the card's height (card in a sized grid cell).
-->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import IconButton from './IconButton.svelte';

  interface Props {
    title?: string;
    subtitle?: string;
    actions?: Snippet;
    children?: Snippet;
    table?: Snippet;
    /** start in table mode */
    showTable?: boolean;
    stale?: boolean;
    fill?: boolean;
    /** no body padding (full-bleed charts / tables) */
    flush?: boolean;
    class?: string;
  }
  let {
    title,
    subtitle,
    actions,
    children,
    table,
    showTable = $bindable(false),
    stale = false,
    fill = false,
    flush = false,
    class: cls = '',
  }: Props = $props();
</script>

<section class="card {cls}" class:fill>
  {#if title || actions || table}
    <header>
      <div class="titles">
        {#if title}<h3>{title}</h3>{/if}
        {#if subtitle}<p class="sub">{subtitle}</p>{/if}
      </div>
      <div class="actions">
        {#if actions}{@render actions()}{/if}
        {#if table}
          <IconButton
            icon={showTable ? 'chart' : 'table'}
            label={showTable ? 'Show chart' : 'Show data as table'}
            pressed={showTable}
            onclick={() => (showTable = !showTable)}
          />
        {/if}
      </div>
    </header>
  {/if}
  <div class="body" class:flush class:stale aria-busy={stale}>
    {#if table && showTable}
      {@render table()}
    {:else if children}
      {@render children()}
    {/if}
  </div>
</section>

<style>
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .card.fill {
    height: 100%;
    min-height: 0;
  }
  header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 16px 0;
  }
  .titles {
    min-width: 0;
    padding-top: 3px;
  }
  h3 {
    font-size: var(--fs-md);
    font-weight: 600;
    line-height: 1.3;
  }
  .sub {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    margin-top: 2px;
  }
  .actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    justify-content: flex-end;
  }
  .body {
    padding: 12px 16px 16px;
    min-width: 0;
    position: relative;
    transition: opacity 0.2s;
  }
  .fill .body {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .body.flush {
    padding: 8px 0 0;
  }
  .body.stale {
    opacity: 0.55;
  }
</style>
