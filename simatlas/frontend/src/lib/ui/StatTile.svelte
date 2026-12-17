<!--
  A headline number.  <StatTile label="Wells with logs" value={fmt.compact(n)} detail="of 24 wells" />
  `value` is pre-formatted text (use fmt.compact / fmt.metres). Proportional figures, not tabular.
-->
<script lang="ts">
  interface Props {
    label: string;
    value: string;
    detail?: string;
  }
  let { label, value, detail }: Props = $props();
</script>

<div class="tile">
  <div class="label">{label}</div>
  <div class="value">{value}</div>
  {#if detail}<div class="detail">{detail}</div>{/if}
</div>

<style>
  .tile {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 12px 16px 14px;
    min-width: 0;
  }
  .label {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .value {
    font-size: var(--fs-hero);
    font-weight: 600;
    letter-spacing: -0.01em;
    line-height: 1.2;
    margin-top: 4px;
  }
  .detail {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    margin-top: 2px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
</style>
