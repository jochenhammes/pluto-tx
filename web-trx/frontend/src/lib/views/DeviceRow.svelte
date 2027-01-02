<!-- One device: type, connection, connect/disconnect, ppm, direct sampling. -->
<script lang="ts">
  import { app, type Direction } from "../state/app.svelte";
  import { t } from "../i18n";

  let { direction, n }: { direction: Direction; n: number } = $props();

  let isTx = $derived(direction === "tx");
  let side = $derived(isTx ? app.tx : app.rx[n]);
  let saved = $derived(app.lastDevice(isTx ? "tx" : n === 1 ? "rx1" : "rx2"));
  let type = $state("");
  let connection = $state("");

  $effect(() => {
    // the connected device, else what this browser used last, else the server's
    if (side.connected) {
      type = side.deviceType;
      connection = side.connection ?? "";
    } else if (saved) {
      type = saved.type;
      connection = saved.connection;
    } else {
      type = side.deviceType || side.deviceTypes[0]?.[0] || "";
    }
  });

  let locked = $derived(isTx ? !app.txControls || app.tx.busy : !app.ready);
  let rx = $derived(app.rx[n]);
  // a radio tuned by hand has no oscillator to correct
  let caps = $derived(isTx ? side.features.tx_device_caps : side.features.rx_device_caps);
  let handTuned = $derived(caps?.[type]?.frequency_range_hz === null);
  let directSampling = $derived(!isTx && (rx.features.rx_direct_sampling ?? []).includes(rx.deviceType));
</script>

<div class="row">
  <div class="field">
    <label for="type-{direction}-{n}">{$t("rx.device")}</label>
    <select id="type-{direction}-{n}" bind:value={type} disabled={side.connected || locked}>
      {#each side.deviceTypes as [v, l]}<option value={v}>{v === "aioc" ? $t("view.device_aioc") : l}</option>{/each}
    </select>
  </div>
</div>
<div class="row">
  <div class="field">
    <label for="conn-{direction}-{n}">{$t("rx.connection")}</label>
    <input id="conn-{direction}-{n}" type="text" list="scan-{direction}-{n}" bind:value={connection}
      placeholder={$t("common.auto")} disabled={side.connected || locked} />
    <datalist id="scan-{direction}-{n}">
      {#each side.scanned as [v, l]}<option value={v}>{l}</option>{/each}
    </datalist>
  </div>
  <button disabled={side.connected || locked} onclick={() => app.scan(direction, n, type)}>{$t("common.scan")}</button>
</div>
{#if side.scanned.length && !side.connected}
  <div class="chips">
    {#each side.scanned as [v, l] (v)}<button class="chip small" class:on={connection === v} onclick={() => (connection = v)}>{l}</button>{/each}
  </div>
{/if}
<div class="row">
  {#if side.connected}
    <button disabled={locked} onclick={() => app.disconnect(direction, n)}>{$t("common.disconnect")}</button>
  {:else}
    <button class="primary" disabled={locked || !type} onclick={() => app.connectDevice(direction, n, type, connection.trim())}>{$t("common.connect")}</button>
  {/if}
  {#if !handTuned}
    <div class="field">
      <label for="ppm-{direction}-{n}" title={$t("rx.ppm_hint")}>{$t("rx.ppm")}</label>
      <input id="ppm-{direction}-{n}" type="number" step="0.1" value={side.ppm} disabled={isTx ? locked || app.tx.keyed : !app.ready}
        onchange={(e) => isTx ? app.setTxGain("freq_correction_ppm", Number(e.currentTarget.value)) : app.setRxGain(n, "freq_correction_ppm", Number(e.currentTarget.value))} />
    </div>
  {/if}
  {#if directSampling}
    <div class="field">
      <label for="ds-{n}" title={$t("rx.direct_hint")}>Direct Sampling</label>
      <select id="ds-{n}" value={String(rx.gains.direct_sampling ?? "off")} disabled={!rx.connected}
        onchange={(e) => app.setRxGain(n, "direct_sampling", e.currentTarget.value)}>
        <option value="off">{$t("common.off")}</option>
        <option value="i">I</option>
        <option value="q">Q</option>
      </select>
    </div>
  {/if}
</div>
{#if isTx && app.tx.connected && app.rx[1].connected && app.tx.deviceType === "pluto" && app.rx[1].deviceType === "pluto"}
  <span class="dim small">{$t("rx.rate_locked")}</span>
{/if}

<style>
  .small {
    font-size: 0.75rem;
  }
</style>
