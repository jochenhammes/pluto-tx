<!-- The station list and map of ADS-L, ADS-B, APRS or MeshCore in the middle of the cockpit. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import { locatorCenter } from "../geo";
  import TrafficPanel from "../TrafficPanel.svelte";
  import { ADSB_VIEW, ADSL_VIEW, APRS_VIEW, MESHCORE_VIEW } from "../trafficViews";

  let { n }: { n: number } = $props();
  let rx = $derived(app.rx[n]);
  let station = $derived(locatorCenter(app.station.locator));
  let view = $derived(rx.mode === "adsl" ? ADSL_VIEW : rx.mode === "adsb" ? ADSB_VIEW : rx.mode === "aprs" ? APRS_VIEW : MESHCORE_VIEW);
  let aircraft = $derived(rx.mode === "adsl" ? rx.adsl : rx.mode === "adsb" ? rx.adsb : rx.mode === "aprs" ? rx.aprs : rx.meshcore);
  // frequency and counters of the mode: also visible with the side panel closed
  const sum = (key: "packets" | "crc_failures") => rx.adslStatus?.channels.reduce((total, c) => total + c[key], 0) ?? 0;
  let counters = $derived.by(() => {
    if (rx.mode === "adsl") return `868,2 + 868,4 MHz · ${$t("map.adsl_status", { packets: sum("packets"), errors: sum("crc_failures") })}`;
    if (rx.mode === "adsb") {
      const s = rx.adsbStatus;
      return `1090 MHz · ${$t("map.adsb_status", { messages: s?.messages ?? 0, corrected: s?.corrected ?? 0, errors: s?.crc_failures ?? 0 })}`;
    }
    const detail = rx.mode === "aprs" ? $t("rx.packets", { count: rx.aprsFrames })
      : $t("rx.mc_status", { packets: rx.meshcoreStatus?.frames ?? 0, hidden: rx.meshcoreStatus?.hidden ?? 0 });
    return `${$fmt.mhz(rx.freqHz, 3)} MHz · ${detail}`;
  });
  const clearRequest: Record<string, string> = { adsl: "adsl_clear", adsb: "adsb_clear", aprs: "aprs_clear", meshcore: "meshcore_clear" };
</script>

<div class="traffic">
  <TrafficPanel {view} {aircraft} headline={`RX ${n} · ${counters}`} {station} connected={rx.connected}
    tileSetting={app.rx[1].features.map_tile_url ?? ""} onClear={() => app.client.request(clearRequest[rx.mode], { rx: n })} />
</div>

<style>
  .traffic {
    display: flex;
    flex-direction: column;
    flex: 1;
    min-height: 0;
    overflow: hidden;
    padding: 8px;
  }
  .traffic > :global(*) {
    flex: 1;
    min-height: 0;
  }
</style>
