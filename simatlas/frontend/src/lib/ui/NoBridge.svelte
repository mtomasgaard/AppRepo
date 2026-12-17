<script lang="ts"></script>

<!-- Shown when the page is opened without the Python engine (e.g. index.html in a browser). -->
<div class="nob">
  <div class="card">
    <h1>SimAtlas runs as a desktop app</h1>
    <p>This page is the SimAtlas user interface; it needs the SimAtlas engine on your machine. No network port is used.</p>
    <pre><code>python -m simatlas --sample synthetic
python -m simatlas path/to/field.simatlas</code></pre>
    <p>Install: <code>pip install -e "simatlas[desktop,eclipse]"</code></p>
  </div>
</div>

<style>
  .nob { height: 100%; display: grid; place-items: center; background: var(--page); color: var(--ink); }
  .card { max-width: 560px; padding: 28px 32px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); }
  h1 { font-size: 18px; margin: 0 0 8px; }
  p { color: var(--ink-2); font-size: 13px; }
  pre { background: var(--surface-2); padding: 10px 12px; border-radius: var(--radius-sm); font-size: 12px; }
</style>
