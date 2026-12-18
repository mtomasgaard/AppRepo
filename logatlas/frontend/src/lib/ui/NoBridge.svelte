<!-- Shown when index.html is opened without the Python engine (e.g. in a plain browser). -->
<script lang="ts">
  import Icon from './Icon.svelte';
</script>

<div class="nb">
  <div class="panel">
    <div class="head">
      <span class="ic"><Icon name="info" size={20} /></span>
      <h1>LogAtlas runs as a desktop app</h1>
    </div>
    <p>
      This page is the LogAtlas user interface. It needs the LogAtlas engine, which runs your
      analysis in Python on this computer, and the two talk directly inside the app window -
      so opening the file in a web browser shows only this message.
    </p>
    <h2>Start LogAtlas</h2>
    <pre><code>python -m logatlas</code></pre>
    <p class="muted">Open a sample or your own project folder straight away:</p>
    <pre><code>python -m logatlas --sample volve
python -m logatlas /path/to/project-folder</code></pre>
    <p class="muted small">
      First time? Install the desktop extra: <code>pip install "logatlas[desktop]"</code>.
      LogAtlas works fully offline and opens no network port.
    </p>
  </div>
</div>

<style>
  .nb {
    height: 100%;
    overflow: auto;
    display: grid;
    place-items: center;
    padding: 32px 16px;
    background: var(--page);
  }
  .panel {
    max-width: 560px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 28px 32px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .head {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .ic {
    color: var(--accent);
  }
  h1 {
    font-size: var(--fs-xl);
  }
  h2 {
    font-size: var(--fs-md);
    margin-top: 8px;
  }
  p {
    color: var(--ink);
    line-height: 1.55;
  }
  .muted {
    color: var(--ink-2);
  }
  .small {
    font-size: var(--fs-sm);
  }
  pre {
    margin: 0;
    padding: 10px 12px;
    background: var(--surface-2);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
    overflow-x: auto;
  }
  code {
    font-family: var(--font-mono);
    font-size: 0.95em;
  }
</style>
