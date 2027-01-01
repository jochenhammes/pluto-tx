<!-- The channel carries another digital voice mode than the one selected: say so and offer to switch. Never switches
     by itself. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t } from "../i18n";
  import { DV_DETECT_MODES, modeName } from "../labels";

  let rx = $derived(app.active);
  let found = $derived(
    rx.dvDetected && rx.dvDetected !== rx.mode && DV_DETECT_MODES.includes(rx.mode) && rx.modes.includes(rx.dvDetected)
      ? rx.dvDetected
      : null,
  );
</script>

{#if found}
  <div class="hint" role="status">
    <span>{$t("rx.dv_detected", { mode: modeName(found) })}</span>
    <button onclick={() => app.setMode(rx.n, found)}>{$t("rx.dv_switch")}</button>
  </div>
{/if}

<style>
  .hint {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    border: 1px solid var(--accent);
    border-radius: var(--radius);
    padding: 6px 10px;
  }
  button {
    min-height: 36px;
  }
</style>
