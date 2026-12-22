<!-- Colour bar for grid views: gradient (click: colour maps), range with lock, title. -->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { gradientCss, COLORMAPS } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Icon from '$lib/ui/Icon.svelte';

  let {
    title,
    note = '',
    stale = false,
    integer = false,
    cmap,
    dom,
    unit = '',
    place = 'bottom-left',
  }: { place?: 'bottom-left' | 'top-right'; title: string; note?: string; stale?: boolean; integer?: boolean; cmap: string; dom: [number, number]; unit?: string } = $props();
  let open = $state(false);
</script>

<svelte:window onkeydowncapture={(e) => open && e.key === 'Escape' && (e.preventDefault(), (open = false))} />
<svelte:document onpointerdown={(e) => open && !(e.target as HTMLElement).closest('.cbar') && (open = false)} />

<div class="cbar" class:tr={place === 'top-right'}>
  <div class="cbtitle">
    <span>{title}</span>
    {#if note}<span class="agg">{note}</span>{/if}
    {#if stale}<span class="dot" title="updating"></span>{/if}
  </div>
  {#if !integer}
    <button class="grad" title="Colour map" aria-label="Colour map" aria-expanded={open} onclick={() => (open = !open)}><span style:background={gradientCss(cmap)}></span></button>
    <div class="cblab">
      <span>{fmt.num(dom[0])}</span>
      <button class="lock" class:on={!!app.lockedRange} title={app.lockedRange ? 'Range locked (click to release)' : 'Lock this range'}
        onclick={() => (app.lockedRange = app.lockedRange ? null : [dom[0], dom[1]])}>
        <Icon name={app.lockedRange ? 'lock' : 'unlock'} size={12} />
      </button>
      <span>{fmt.num(dom[1])} {unit}</span>
    </div>
  {:else}
    <div class="cblab"><span>regions coloured by value</span></div>
  {/if}
  {#if open}
    <div class="pop">
      {#each COLORMAPS as m (m)}
        <button class:on={m === cmap} onclick={() => ((app.colormap = m), (open = false))}>
          <span class="sw" style:background={gradientCss(m, 8)}></span>{m}
        </button>
      {/each}
      <button onclick={() => ((app.colormap = null), (open = false))}>default</button>
    </div>
  {/if}
</div>

<style>
  .cbar {
    position: absolute;
    left: 12px;
    bottom: 12px;
    width: 230px;
    padding: 7px 9px;
    background: color-mix(in srgb, var(--surface) 88%, transparent);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    font-size: 11px;
    z-index: 5;
  }
  .cbar.tr { left: auto; bottom: auto; right: 20px; top: 58px; }
  .cbar.tr .pop { bottom: auto; top: 54px; left: auto; right: 0; }
  .cbtitle { display: flex; gap: 6px; align-items: center; margin-bottom: 4px; font-weight: 600; }
  .agg { font-weight: 400; color: var(--ink-2); }
  .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--accent); }
  .grad { display: block; width: 100%; height: 24px; margin: -5px 0; border: 0; padding: 7px 0; background: none; cursor: pointer; }
  .grad span { display: block; height: 10px; border-radius: 3px; }
  .grad:focus-visible { outline: none; box-shadow: none; }
  .grad:focus-visible span { box-shadow: var(--focus-ring); }
  .lock:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: 3px; }
  .cblab { display: flex; justify-content: space-between; align-items: center; color: var(--ink-2); margin-top: 3px; font-variant-numeric: tabular-nums; }
  .lock { border: 0; background: transparent; color: var(--ink-2); cursor: pointer; width: 24px; height: 24px; margin: -4px 0; padding: 0; display: grid; place-items: center; }
  .lock:hover { color: var(--ink); }
  .lock.on { color: var(--accent-ink); }
  .pop {
    position: absolute;
    bottom: 64px;
    left: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
    width: 170px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    box-shadow: var(--shadow-pop);
    padding: 8px;
    z-index: 20;
    font-size: 12px;
  }
  .pop button {
    display: flex;
    align-items: center;
    gap: 8px;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    padding: 3px 4px;
    border-radius: 4px;
    cursor: pointer;
    text-align: left;
  }
  .pop button:hover, .pop button.on { background: var(--surface-hover); }
  .sw { width: 60px; height: 8px; border-radius: 2px; }
</style>
