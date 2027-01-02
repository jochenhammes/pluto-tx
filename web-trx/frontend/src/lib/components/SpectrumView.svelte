<!-- Spectrum and waterfall of one receiver with its markers. -->
<script lang="ts">
  import { onDestroy } from "svelte";
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t, lang } from "../i18n";
  import { ZOOM_STEPS } from "../state/receiver.svelte";
  import Waterfall from "../Waterfall.svelte";
  import BandPlanBar from "./BandPlanBar.svelte";
  import { signalCentre, snapWidthHz, type SpectrumRow } from "../snap";

  let { n }: { n: number } = $props();
  let rx = $derived(app.rx[n]);
  let display = $derived(prefs.display[n]);
  let height = $state(300);
  let waterfall = $state<Waterfall>();

  // what the last row covered, for the band plan bar
  let shownCenterHz = $state(0);
  let shownSpanHz = $state(0);
  // the server zooms where it can; otherwise the waterfall does it here
  let localZoom = $derived(rx.features.fft_zoom_max ? 1 : (ZOOM_STEPS[display.zoomIndex] ?? 1));

  $effect(() => {
    const id = n;
    app.spectrumSinks[id] = (row, center, span) => {
      if (center !== shownCenterHz) shownCenterHz = center;
      if (span !== shownSpanHz) shownSpanHz = span;
      waterfall?.enqueueRow(row, center, span);
    };
    return () => {
      app.spectrumSinks[id] = undefined;
    };
  });
  onDestroy(() => (app.spectrumSinks[n] = undefined));

  type Marker = { hz: number; color: string; label: string; widthHz?: number; edgeColor?: string };
  let markers = $derived.by(() => {
    const out: Marker[] = [];
    const tx = app.tx;
    const band = rx.features.rx_bands?.[rx.mode];
    if (rx.connected && band) {
      out.push({ hz: rx.freqHz + band[0], widthHz: band[1] - band[0], color: "rgba(140, 150, 170, 0.14)",
        edgeColor: "rgba(170, 180, 200, 0.7)", label: "" });
    }
    // FT8/JS8: the audio band above the dial that the decoder reads
    if (rx.mode === "ft8" || rx.mode === "js8") {
      out.push({ hz: rx.freqHz + 200, widthHz: 2800, color: "rgba(62, 166, 255, 0.18)", label: rx.mode.toUpperCase() });
    }
    // PSK31: the narrow signal at its tone above the dial, where the AFC has followed it
    if (rx.mode === "psk31") {
      const tone = rx.psk31Tone ?? Number(rx.params.psk31.tone_hz);
      out.push({ hz: rx.freqHz + tone, widthHz: 125, color: "rgba(62, 166, 255, 0.28)", label: "" });
    }
    // on the same frequency the two lines would print over each other: one line with both names
    const together = tx.connected && Math.abs(tx.freqHz - rx.freqHz) < 1;
    const color = tx.keyed ? "#ff5a50" : "#ffb01f";
    out.push({ hz: rx.freqHz, color: together && tx.keyed ? color : "#4fc3f7", label: together ? `RX ${n} · TX` : `RX ${n}` });
    if (tx.connected) {
      if (!together) out.push({ hz: tx.freqHz, color, label: "TX" });
      if (tx.mode === "psk31") {
        out.push({ hz: tx.freqHz + Number(tx.params.psk31.tone_hz), widthHz: 63, edgeColor: color,
          color: tx.keyed ? "rgba(255, 90, 80, 0.4)" : "rgba(255, 176, 31, 0.25)", label: "" });
      }
      const slot = tx.mode === "ft8" ? 50 : tx.mode === "js8" ? (app.modeOptions?.js8?.bandwidth_hz[tx.params.js8.submode] ?? 50) : 0;
      if (slot) {
        out.push({ hz: tx.freqHz + Number(tx.params[tx.mode].offset_hz), widthHz: slot, edgeColor: color,
          color: tx.keyed ? "rgba(255, 90, 80, 0.4)" : "rgba(255, 176, 31, 0.25)", label: "TX" });
      }
    }
    return out;
  });

  let tags = $derived.by(() => {
    const out = app.memories.map((m) => ({ hz: m.freq_hz, text: m.name, color: "#3ddc97" }));
    // FT8: what was heard in the last slots, at its audio frequency above the dial
    if (rx.mode === "ft8") {
      const recent = rx.ft8Slots.slice(-1);
      for (const slot of recent) {
        for (const d of slot.decodes) {
          out.push({ hz: rx.freqHz + d.freq_hz, text: d.text,
            color: app.station.call && d.text.split(" ")[0] === app.station.call ? "#ffb01f" : "#4fc3f7" });
        }
      }
    }
    return out;
  });

  // Dragging the spectrum or waterfall moves what is shown, not the receiver: it stays on its frequency, which
  // moves across the screen with everything else. The display moves at once; the server gets the latest centre
  // every VIEW_EVERY_MS and the final one on release.
  const VIEW_EVERY_MS = 80;
  let panFromHz = 0;
  let panToHz = 0;
  let panTimer: ReturnType<typeof setTimeout> | undefined;

  function panStart(centerHz: number): boolean {
    if (!rx.connected || rx.fixedTune || rx.deviceType === "x6200") return false; // x6200: audio, no RF spectrum
    panFromHz = centerHz;
    return true;
  }
  /** deltaHz: how far the centre should have moved since panStart(); returns how far it does. */
  function pan(deltaHz: number, done: boolean): number {
    // as far as the receiver can stay on its frequency (the server says how far once the view has moved)
    const reach = rx.viewReachHz || Infinity;
    panToHz = Math.round(Math.max(rx.freqHz - reach, Math.min(rx.freqHz + reach, panFromHz + deltaHz)));
    const id = n;
    const send = (): void => {
      clearTimeout(panTimer);
      panTimer = undefined;
      app.setViewCenter(id, panToHz);
    };
    rx.viewCenterHz = panToHz;
    if (done) send();
    else panTimer ??= setTimeout(send, VIEW_EVERY_MS);
    return panToHz - panFromHz;
  }
  $effect(() => waterfall?.settle(rx.viewCenterHz));

  function viewBack(): void {
    clearTimeout(panTimer);
    panTimer = undefined;
    app.setViewCenter(n, null);
  }

  function click(hz: number, tap?: { rows: SpectrumRow[]; radiusHz: number }): void {
    if (rx.fixedTune) return; // the mode tunes itself
    if (rx.mode === "ft8" || rx.mode === "js8") {
      // in the audio band above the dial a click places our signal, not the dial
      const audio = hz - rx.freqHz;
      if (audio >= 200 && audio <= 2900 && app.coupling.rx === n && !app.tx.armed) {
        app.tx.params[rx.mode].offset_hz = Math.round(audio / 10) * 10;
        app.sendTxMode();
        return;
      }
    }
    if (rx.mode === "psk31") {
      // as with FT8: a click in the audio band picks the signal, not the dial
      const [lo, hi] = app.modeOptions?.psk31?.tone_range_hz ?? [300, 2700];
      const audio = hz - rx.freqHz;
      if (audio >= lo && audio <= hi) {
        rx.params.psk31.tone_hz = Math.round(audio / 10) * 10;
        rx.psk31Tone = null;
        app.sendRxMode(n);
        if (app.coupling.rx === n && app.txControls && !app.tx.keyed) {
          app.tx.params.psk31.tone_hz = rx.params.psk31.tone_hz;
          if (app.tx.mode === "psk31") app.sendTxMode();
        }
        return;
      }
    }
    const width = tap ? snapWidthHz(rx.mode) : null;
    const signal = tap && width ? signalCentre(tap.rows, hz, tap.radiusHz, width) : null;
    app.tuneRx(n, Math.round((signal ?? hz) / 100) * 100);
  }
</script>

<div class="view">
  {#if rx.connected && shownSpanHz}
    <BandPlanBar loHz={shownCenterHz - shownSpanHz / localZoom / 2} hiHz={shownCenterHz + shownSpanHz / localZoom / 2} />
  {/if}
  <div class="fall" bind:clientHeight={height}>
  <Waterfall bind:this={waterfall} {height} floorDb={display.floorDb} ceilingDb={display.ceilingDb}
    zoom={localZoom}
    autoLevel={display.auto && !app.tx.keyed} {markers} {tags} decimal={$lang === "de" ? "," : "."}
    onClickFreq={click} onPanStart={panStart} onPan={pan}
    onAutoLevel={(floor, ceiling) => { display.floorDb = floor; display.ceilingDb = ceiling; }} />
  </div>
  {#if rx.connected && rx.viewCenterHz !== null}
    <button class="view-back" onclick={viewBack}>{$t("rx.view_back")}</button>
  {/if}
  {#if !rx.connected}
    <div class="empty">
      <span class="dim">{$t("rx.not_connected_hint")}</span>
      <div class="chips">
        {#if app.reconnectable()}<button class="primary" onclick={() => app.reconnect()}>{$t("rx.reconnect")}</button>{/if}
        <button onclick={() => { prefs.view = "devices"; prefs.panelOpen = true; }}>{$t("rx.choose_device")}</button>
      </div>
    </div>
  {/if}
  {#if rx.loading}<div class="paused" role="status">{$t("rx.loading_firmware")}</div>
  {:else if rx.paused}<div class="paused" role="status">{$t(rx.deviceType === "espdr" ? "rx.paused_esp32" : "rx.paused")}</div>{/if}
  {#if rx.error}<div class="rx-error error-text">{rx.error}</div>{/if}
</div>

<style>
  .fall {
    display: flex;
    flex-direction: column;
    flex: 1;
    min-height: 0;
  }
  .view {
    display: flex;
    flex-direction: column;
    position: relative;
    flex: 1;
    min-height: 0;
    overflow: hidden;
  }
  .view-back {
    position: absolute;
    right: 10px;
    bottom: 10px;
    background: rgb(20 25 34 / 0.9);
  }
  .paused {
    position: absolute;
    left: 50%;
    top: 40%;
    transform: translateX(-50%);
    padding: 6px 12px;
    border: 1px solid var(--amber);
    border-radius: 8px;
    background: rgb(0 0 0 / 0.75);
    color: var(--amber);
    white-space: nowrap;
  }
  .empty {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 12px;
    padding: 16px;
    text-align: center;
  }
  .rx-error {
    position: absolute;
    left: 10px;
    bottom: 10px;
    padding: 4px 10px;
    background: var(--bg-1);
    border: 1px solid var(--danger);
    border-radius: var(--radius);
  }
</style>
