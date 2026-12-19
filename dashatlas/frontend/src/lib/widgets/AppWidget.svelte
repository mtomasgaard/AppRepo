<!--
  A live LogAtlas / SimAtlas view inside a tile. The app's own single-file UI runs in a srcdoc
  iframe; a bootstrap gives it a `window.pywebview.api.call` that goes through this page's
  bridge to `embed_call`, which forwards to a private engine instance of that app in the
  DashAtlas process. No port, no server: the same envelopes the app gets on its own.
-->
<script lang="ts" module>
  import { call, callRaw } from '$lib/api/client';

  export const APP_VIEWS: Record<string, [string, string][]> = {
    simatlas: [['overview', 'Overview'], ['map', 'Map'], ['view3d', '3D'], ['series', 'Time series'], ['wells', 'Wells'], ['section', 'Section'], ['compare', 'Compare'], ['scenarios', 'Ensembles']],
    logatlas: [['overview', 'Overview'], ['map', 'Map'], ['logs', 'Log viewer'], ['statistics', 'Statistics'], ['spatial', 'Spatial analysis'], ['view3d', '3D view'], ['gridqc', 'Grid QC']],
  };

  const bundles = new Map<string, Promise<string>>();
  function bundle(app: string): Promise<string> {
    let p = bundles.get(app);
    if (!p) {
      p = call<{ html: string }>('embed_bundle', { app }).then((r) => r.html);
      p.catch(() => bundles.delete(app));
      bundles.set(app, p);
    }
    return p;
  }

  // one parent-side entry point for every embedded app
  (window as unknown as Record<string, unknown>).__dashatlasEmbed = (app: string, instance: string, method: string, params: string) =>
    callRaw('embed_call', { app, instance, method, params });

  function bootstrap(html: string, app: string, instance: string): string {
    const js = `<script>(function(){var P=window.parent;window.pywebview={api:{call:function(m,p){return P.__dashatlasEmbed(${JSON.stringify(app)},${JSON.stringify(instance)},m,p);}}};})();<\/script>`;
    const i = html.search(/<head[^>]*>/i);
    if (i < 0) return js + html;
    const end = html.indexOf('>', i) + 1;
    return html.slice(0, end) + js + html.slice(end);
  }
</script>

<script lang="ts">
  import { onDestroy } from 'svelte';
  import type { Widget } from '$lib/dash/model.svelte';
  import { app as appState } from '$lib/state/app.svelte';

  let { w }: { w: Widget } = $props();
  const spec = $derived(w.app ?? { id: 'simatlas' as const });
  const info = $derived(appState.info?.apps.find((a) => a.id === spec.id));
  const hook = $derived(spec.id === 'simatlas' ? '__simatlas' : '__logatlas');

  let frame = $state<HTMLIFrameElement>();
  let html = $state<string | null>(null);
  let error = $state<string | null>(null);
  let opened = '';

  $effect(() => {
    const id = spec.id;
    if (!info?.available) return;
    html = null;
    error = null;
    bundle(id).then(
      (h) => (html = bootstrap(h, id, w.id)),
      (e: Error) => (error = e.message),
    );
  });

  type Hook = { ready?: boolean; openSample?: (s: string) => unknown; setView?: (v: string) => unknown; setTheme?: (t: string) => unknown };
  function inner(): Hook | undefined {
    try {
      return (frame?.contentWindow as unknown as Record<string, Hook> | null)?.[hook];
    } catch {
      return undefined;
    }
  }
  async function whenReady(): Promise<Hook | undefined> {
    for (let i = 0; i < 300; i++) {
      const h = inner();
      if (h?.ready) return h;
      await new Promise((r) => setTimeout(r, 50));
    }
    return undefined;
  }

  // open the sample once, then keep view and theme in step
  async function sync() {
    const h = await whenReady();
    if (!h) return;
    const sample = spec.sample ?? (spec.path ? undefined : info?.samples[0]?.id);
    const key = `${spec.id}|${sample ?? ''}|${spec.path ?? ''}`;
    if (key !== opened && sample) {
      opened = key;
      await h.openSample?.(sample);
    }
    h.setTheme?.(appState.theme);
    if (spec.view) h.setView?.(spec.view);
  }
  $effect(() => {
    void spec.sample;
    void spec.view;
    void appState.theme;
    if (html && frame) void sync();
  });

  onDestroy(() => {
    void call('embed_close', { instance: w.id }).catch(() => {});
  });
</script>

<div class="aw" data-app={spec.id}>
  {#if !info}
    <div class="msg">Unknown app “{spec.id}”</div>
  {:else if !info.available}
    <div class="msg">{info.name} is not installed next to this host</div>
  {:else if error}
    <div class="msg">{error}</div>
  {:else if html}
    <iframe bind:this={frame} title="{info.name} view" srcdoc={html} onload={() => ((opened = ''), void sync())}></iframe>
  {:else}
    <div class="msg">Starting {info.name}</div>
  {/if}
</div>

<style>
  .aw {
    position: absolute;
    inset: 0;
    border-top: 1px solid var(--grid);
  }
  iframe {
    width: 100%;
    height: 100%;
    border: 0;
    display: block;
    background: var(--page);
  }
  .msg {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    font-size: var(--fs-sm);
    padding: 12px;
    text-align: center;
  }
</style>
