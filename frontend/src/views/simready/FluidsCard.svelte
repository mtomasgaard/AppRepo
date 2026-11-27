<!-- Fluid properties of the default system (regions inherit them unless they override). -->
<script lang="ts">
  import Card from '$lib/ui/Card.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import { sr } from './store.svelte';

  const G = 9.80665e-5; // bar/m per kg/m3
  const f = $derived(sr.fluid);
  const grad = (rho: number) => (rho * G).toFixed(4);
  const lab = $derived(sr.setup?.constants.labSystems ?? {});
</script>

<Card title="Fluids" subtitle="Reservoir conditions. Regions inherit these unless they override Bo / Rs." class="span-12">
  <div class="cols">
    <div class="col">
      <h4>Phases</h4>
      <Segmented label="Hydrocarbon above the FWL without a GOC" hideLabel={false} size="sm" bind:value={sr.fluid.hydrocarbon} options={[{ value: 'oil', label: 'Oil' }, { value: 'gas', label: 'Gas (gas-water)' }]} />
      <Segmented
        label="Sw in a gas cap"
        hideLabel={false}
        size="sm"
        bind:value={sr.gasCapSw}
        options={[{ value: 'gasWater', label: 'Gas-water buoyancy' }, { value: 'oilWater', label: 'Eclipse EQUIL convention' }]}
      />
      <p class="hint">
        {sr.gasCapSw === 'gasWater'
          ? 'Above the GOC, Pc grows with the water-gas density contrast and J uses the gas-water tension.'
          : 'The oil gradient and oil-water tension continue through the gas cap (how Eclipse / OPM EQUIL computes Sw; continuous at the GOC).'}
      </p>
    </div>
    <div class="col">
      <h4>Densities</h4>
      <div class="fields">
        <NumberField label="Water" bind:value={sr.fluid.rhoWater} unit="kg/m³" width="110px" />
        <NumberField label="Oil" bind:value={sr.fluid.rhoOil} unit="kg/m³" width="110px" />
        <NumberField label="Gas" bind:value={sr.fluid.rhoGas} unit="kg/m³" width="110px" />
      </div>
      <p class="hint">
        Gradients {grad(f.rhoWater)} / {grad(f.rhoOil)} / {grad(f.rhoGas)} bar/m. Buoyancy above the FWL:
        {grad(f.rhoWater - f.rhoOil)} bar/m (water-oil).
      </p>
    </div>
    <div class="col">
      <h4>Interfacial tension × cos θ</h4>
      <div class="fields">
        <NumberField label="Oil-water" bind:value={sr.fluid.sigmaCosOw} unit="mN/m" width="110px" />
        <NumberField label="Gas-water" bind:value={sr.fluid.sigmaCosGw} unit="mN/m" width="110px" />
      </div>
      <p class="hint">
        Scales Leverett J only (not a fitted Sw). Typical:
        {#each Object.entries(lab) as [k, v], i (k)}{i ? ', ' : ''}{k} {v.sigmaCos}{/each} mN/m.
      </p>
    </div>
    <div class="col">
      <h4>Volume factors</h4>
      <div class="fields">
        <NumberField label="Bo" bind:value={sr.fluid.bo} unit="rm³/Sm³" width="110px" />
        <NumberField label="Bg" bind:value={sr.fluid.bg} unit="rm³/Sm³" width="110px" />
        <NumberField label="Rs" bind:value={sr.fluid.rs} unit="Sm³/Sm³" width="110px" placeholder="none" />
        <NumberField label="Rv" bind:value={sr.fluid.rv} unit="Sm³/Sm³" width="110px" placeholder="none" />
      </div>
      <p class="hint">Rs adds associated gas (STOIIP × Rs), Rv condensate (free GIIP × Rv).</p>
    </div>
  </div>
</Card>

<style>
  .cols {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: var(--space-4);
  }
  @container view (max-width: 1072px) {
    .cols {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }
  .col {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-width: 0;
  }
  h4 {
    margin: 0;
    font-size: var(--fs-sm);
    font-weight: 600;
  }
  .fields {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
  .hint {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.45;
  }
</style>
