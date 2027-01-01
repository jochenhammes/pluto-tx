<!-- The modes of a view. A mode the receiver's device can't receive is left out; one only the transmitter lacks
     still listens. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t } from "../i18n";
  import { modeName, VIEW_MODES } from "../labels";

  let { view }: { view: string } = $props();
  let rx = $derived(app.active);
  let modes = $derived(VIEW_MODES[view].filter((m) => rx.modes.includes(m)));
</script>

<div class="modes" role="group" aria-label={$t("rx.mode")}>
  {#each modes as mode (mode)}
    <button class:on={rx.mode === mode} aria-pressed={rx.mode === mode} disabled={!app.ready}
      onclick={() => app.setMode(prefs.activeRx, mode)}>{modeName(mode)}</button>
  {/each}
</div>

<style>
  .modes {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  button {
    min-width: 54px;
    min-height: 36px;
  }
</style>
