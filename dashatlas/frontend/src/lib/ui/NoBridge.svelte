<script lang="ts">
  // Shown when no engine answers on the bridge.
</script>

<div class="nb">
  <div class="card">
    <h1>DashAtlas runs inside a host</h1>
    <p>This page is the DashAtlas user interface. It needs an engine: the Python package, or the C# module inside a Windows host. No network port is used.</p>
    <pre><code>python -m dashatlas</code></pre>
    <p>Install: <code>pip install -e "dashatlas[desktop]"</code></p>
  </div>
</div>

<style>
  .nb { height: 100%; display: grid; place-items: center; background: var(--page); color: var(--ink); }
  .card { max-width: 520px; padding: 24px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); }
  h1 { font-size: var(--fs-lg); margin: 0 0 8px; }
  p { color: var(--ink-2); }
  pre { background: var(--surface-2); padding: 8px 12px; border-radius: var(--radius-sm); }
</style>
