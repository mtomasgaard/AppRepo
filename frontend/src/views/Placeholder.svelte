<!-- Shared stand-in used by views that are not built yet. Delete once nothing imports it. -->
<script lang="ts">
  import Icon, { type IconName } from '$lib/ui/Icon.svelte';
  interface Props {
    title: string;
    description: string;
    icon: IconName;
  }
  let { title, description, icon }: Props = $props();
</script>

<div class="view-page">
  <div class="ph">
    <span class="ic"><Icon name={icon} size={28} stroke={1.3} /></span>
    <h1>{title}</h1>
    <p>{description}</p>
  </div>
</div>

<style>
  .ph {
    margin: 12vh auto 0;
    max-width: 460px;
    text-align: center;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    color: var(--ink-2);
  }
  .ic {
    color: var(--ink-3);
    margin-bottom: 4px;
  }
  h1 {
    color: var(--ink);
    font-size: var(--fs-lg);
  }
</style>
