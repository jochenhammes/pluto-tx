<!-- Devices of the receivers and the transmitter: choose, scan, connect, oscillator correction. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t } from "../i18n";
  import DeviceRow from "./DeviceRow.svelte";
</script>

<div class="section">
  <h2>{$t("view.devices")}</h2>
  {#if app.reconnectable()}<button class="primary" onclick={() => app.reconnect()}>{$t("rx.reconnect")}</button>{/if}
</div>
<div class="section">
  <h3>RX 1</h3>
  <DeviceRow direction="rx" n={1} />
</div>
<div class="section">
  <h3>{$t("tx.transmitter")}</h3>
  <DeviceRow direction="tx" n={1} />
</div>
<div class="section">
  <div class="head">
    <h3>RX 2</h3>
    {#if app.rx[2].exists}<button class="small" onclick={() => app.removeReceiver()}>{$t("rx.remove")}</button>{/if}
  </div>
  {#if app.rx[2].exists}
    <DeviceRow direction="rx" n={2} />
  {:else}
    <button disabled={!app.ready} onclick={() => { app.addReceiver(); prefs.activeRx = 2; }}>+ {$t("rx.add")}</button>
    <span class="dim small">{$t("rx.second_hint")}</span>
  {/if}
</div>

<style>
  .head {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .small {
    font-size: 0.75rem;
  }
</style>
