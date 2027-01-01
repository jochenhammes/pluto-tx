<!-- TX power with what the hardware reports, and further power stages (HackRF RF amp). -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import Slider from "./Slider.svelte";

  let power = $derived(app.tx.power);
  let disabled = $derived(!app.txControls);
</script>

{#if power}
  <div class="power">
    <Slider label={$t("tx.power", { stage: power.label })} value={power.value} min={power.min} max={power.ceiling} step={0.25}
      text={`${$fmt.num(power.value, 2)} ${power.unit}`} {disabled} onchange={(v) => app.setTxGain("power", v)} />
    <span class="readback mono dim">{$t("tx.limit", { value: $fmt.num(power.ceiling, 0), unit: power.unit })}</span>
    {#each power.secondary ?? [] as st (st.name)}
      {#if st.kind === "bool"}
        <label class="check amp" class:hot={!!st.value}>
          <input type="checkbox" checked={!!st.value} {disabled} onchange={(e) => app.setTxGain(`stage:${st.name}`, e.currentTarget.checked)} />
          {st.name === "AMP" ? $t("tx.rf_amp") : st.label}
          <span class="dim">— {$t("tx.stage_off_on_connect")}</span>
        </label>
      {/if}
    {/each}
  </div>
{/if}

<style>
  .power {
    display: flex;
    flex-direction: column;
    min-width: 200px;
  }
  .power :global(input[type="range"]) {
    accent-color: var(--amber);
    min-height: 24px;
  }
  .readback {
    font-size: 0.72rem;
  }
  .amp {
    min-height: 24px;
    font-size: 0.8rem;
  }
  .hot {
    color: var(--amber);
  }
</style>
