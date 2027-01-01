<!-- Map modes: the modes and their counters; the table and map fill the middle. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import ModeButtons from "./ModeButtons.svelte";

  let rx = $derived(app.active);
  const sum = (key: "packets" | "crc_failures") => rx.adslStatus?.channels.reduce((total, c) => total + c[key], 0) ?? 0;
</script>

<div class="section">
  <h2>{$t("view.map")} · RX {rx.n}</h2>
  <ModeButtons view="map" />
  {#if rx.mode === "adsl"}
    <span class="mono">868,2 + 868,4 MHz</span>
    <span class="dim">{$t("map.adsl_status", { packets: sum("packets"), errors: sum("crc_failures") })}</span>
  {:else if rx.mode === "adsb"}
    <span class="mono">1090 MHz</span>
    <span class="dim">{$t("map.adsb_status", { messages: rx.adsbStatus?.messages ?? 0, corrected: rx.adsbStatus?.corrected ?? 0, errors: rx.adsbStatus?.crc_failures ?? 0 })}</span>
  {:else if rx.mode === "aprs"}
    <span class="mono">{$fmt.mhz(rx.freqHz, 3)} MHz</span>
    <span class="dim">{$t("rx.packets", { count: rx.aprsFrames })}</span>
  {:else if rx.mode === "meshcore"}
    <span class="mono">{$fmt.mhz(rx.freqHz, 3)} MHz</span>
    <span class="dim">{$t("rx.mc_status", { packets: rx.meshcoreStatus?.frames ?? 0, hidden: rx.meshcoreStatus?.hidden ?? 0 })}</span>
  {:else}
    <span class="dim">{$t("map.choose")}</span>
  {/if}
</div>
