<!-- The chips above the waterfall: audio, mode, squelch and gain on the left, display settings on the right. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";
  import { SQUELCH_OFF, ZOOM_STEPS } from "../state/receiver.svelte";
  import Popover from "./Popover.svelte";
  import Slider from "./Slider.svelte";
  import Icon from "./Icon.svelte";

  let { n }: { n: number } = $props();
  let rx = $derived(app.rx[n]);
  let display = $derived(prefs.display[n]);
  let gain = $derived(rx.features.rx_gain?.[rx.deviceType] ?? null);
  let zoomSteps = $derived(ZOOM_STEPS.filter((z) => z <= (rx.features.fft_zoom_max ?? 8)));
  let zoom = $derived(ZOOM_STEPS[display.zoomIndex] ?? 1);
  let fftSize = $derived(Number(rx.gains.fft_size ?? 2048));
  let fftAvg = $derived(Number(rx.gains.fft_avg ?? 1));
  let sampleRates = $derived(rx.features.rx_sample_rates?.[rx.deviceType] ?? []);
  let band = $derived(rx.features.rx_bands?.[rx.mode]);
  let bandText = $derived(band ? ` · ${$fmt.num((band[1] - band[0]) / 1000, 1)} kHz` : "");

  // before the server knows them: the device's defaults
  const stageValue = (name: string, fallback: number | boolean) => rx.gains[`stage:${name}`] ?? fallback;
  let gainMode = $derived(String(rx.gains.gain_mode ?? gain?.default_gain_mode ?? ""));
</script>

<div class="toolbar">
  <button class="chip audio" class:on={app.audioOn} onclick={() => app.toggleAudio()}>
    <Icon name={app.audioOn ? "speaker" : "muted"} size={16} />
    {app.audioOn ? $t("rx.audio_on") : $t("rx.audio_start")}
  </button>
  <span class="chip-text"><span class="dot"></span>{modeName(rx.mode)}{bandText}</span>

  {#if !rx.fixedTune}
    <Popover title={$t("rx.squelch")} on={rx.squelchDb > SQUELCH_OFF}>
      {#snippet label()}{$t("rx.squelch")} {rx.squelchDb <= SQUELCH_OFF ? $t("common.off") : `${$fmt.num(rx.squelchDb, 0)} dB`}{/snippet}
      <Slider label={$t("rx.squelch")} value={rx.squelchDb} min={SQUELCH_OFF} max={0}
        text={rx.squelchDb <= SQUELCH_OFF ? $t("common.off") : `${rx.squelchDb} dB`}
        disabled={!rx.connected} onchange={(v) => app.setRxGain(n, "squelch_db", v)}
        oninput={(v) => (rx.gains.squelch_db = v)} />
      <div class="level-line">
        <span class="dim">{$t("rx.level")}</span>
        <span class="meter"><span class="fill" class:open={rx.squelchOpen}
          style="width: {rx.levelDb === null ? 0 : Math.max(0, Math.min(100, ((rx.levelDb + 120) / 120) * 100))}%"></span>
          {#if rx.squelchDb > SQUELCH_OFF}<span class="mark" style="left: {((rx.squelchDb + 120) / 120) * 100}%"></span>{/if}</span>
        <span class="mono">{rx.levelDb === null ? "—" : `${$fmt.num(rx.levelDb, 0)} dB`}</span>
      </div>
      {#if rx.handTuned}<span class="dim">{$t("view.radio_squelch_hint")}</span>{/if}
    </Popover>
  {/if}

  {#if gain && rx.connected && !rx.handTuned}
    <Popover title={$t("rx.gain")}>
      {#snippet label()}{$t("rx.gain")}{gain!.agc_modes.length ? `: ${$t(`rx.agc_${gainMode}`)}` : ""}{/snippet}
      {#if gain.agc_modes.length}
        <div class="field">
          <label for="agc{n}">{$t("rx.agc")}</label>
          <select id="agc{n}" value={gainMode} onchange={(e) => app.setRxGain(n, "gain_mode", e.currentTarget.value)}>
            {#each gain.agc_modes as m}<option value={m}>{$t(`rx.agc_${m}`)}</option>{/each}
          </select>
        </div>
      {/if}
      {#each gain.stages as st (st.name)}
        {#if st.kind === "bool"}
          <label class="check">
            <input type="checkbox" checked={!!stageValue(st.name, st.default)}
              onchange={(e) => app.setRxGain(n, `stage:${st.name}`, e.currentTarget.checked)} />
            {st.label}
          </label>
        {:else}
          {@const agc = st.controls_agc && gain.agc_modes.length > 0 && gainMode !== "manual"}
          {@const value = Number(stageValue(st.name, st.default))}
          <Slider label={st.label} {value} min={st.min} max={st.max} step={st.step || 0.5} disabled={agc}
            text={agc ? $t("rx.agc_controls") : `${$fmt.num(value, 1)} ${st.unit}`}
            onchange={(v) => app.setRxGain(n, `stage:${st.name}`, v)} />
        {/if}
      {/each}
    </Popover>
  {/if}

  <div class="spacer"></div>

  {#if sampleRates.length}
    <Popover title={$t("rx.bandwidth")} align="right">
      {#snippet label()}{rx.rateLocked ?? rx.gains.sample_rate ? `${$fmt.num(Number(rx.rateLocked ?? rx.gains.sample_rate) / 1e6, 3)} MS/s` : $t("rx.bandwidth")}{/snippet}
      <div class="field">
        <label for="rate{n}">{$t("rx.bandwidth")}</label>
        <select id="rate{n}" value={rx.rateLocked ?? rx.gains.sample_rate ?? ""} disabled={!rx.connected || rx.rateLocked !== null}
          onchange={(e) => e.currentTarget.value && app.setRxGain(n, "sample_rate", Number(e.currentTarget.value))}>
          <option value="">{$t("rx.default_rate")}</option>
          {#each sampleRates as r}<option value={r}>{$fmt.num(r / 1e6, 3)} MS/s</option>{/each}
        </select>
        {#if rx.rateLocked !== null}<span class="dim">{$t("rx.rate_locked")}</span>{/if}
      </div>
    </Popover>
  {/if}
  {#if !rx.handTuned}
    <Popover title={$t("rx.zoom")} align="right">
      {#snippet label()}{$t("rx.zoom")} ×{zoom}{/snippet}
      <Slider label={$t("rx.zoom")} value={display.zoomIndex} min={0} max={zoomSteps.length - 1} text={`×${zoom}`}
        oninput={(v) => (display.zoomIndex = v)} onchange={(v) => app.setZoom(n, v)} />
    </Popover>
    {#if rx.features.fft_sizes}
      <Popover title={$t("rx.fft")} align="right">
        {#snippet label()}FFT {fftSize}{/snippet}
        <div class="chips">
          {#each rx.features.fft_sizes ?? [] as s}
            <button class="chip" class:on={s === fftSize} onclick={() => app.setRxGain(n, "fft_size", s)}>{s}</button>
          {/each}
        </div>
      </Popover>
    {/if}
    {#if rx.features.fft_avg_max}
      <Popover title={$t("rx.averaging")} align="right">
        {#snippet label()}{$t("rx.averaging")} {fftAvg === 1 ? $t("common.off") : fftAvg}{/snippet}
        <Slider label={$t("rx.averaging")} value={fftAvg} min={1} max={rx.features.fft_avg_max ?? 1}
          text={fftAvg === 1 ? $t("common.off") : String(fftAvg)}
          oninput={(v) => (rx.gains.fft_avg = v)} onchange={(v) => app.setRxGain(n, "fft_avg", v)} />
      </Popover>
    {/if}
    <Popover title={$t("rx.level_range")} align="right">
      {#snippet label()}{display.auto ? $t("rx.level_auto") : $t("rx.level_manual")}{/snippet}
      <label class="check"><input type="checkbox" bind:checked={display.auto} /> {$t("rx.level_auto")}</label>
      <Slider label={$t("rx.floor")} value={display.floorDb} min={-140} max={0} text={`${display.floorDb} dB`}
        oninput={(v) => { display.auto = false; display.floorDb = v; }} />
      <Slider label={$t("rx.ceiling")} value={display.ceilingDb} min={-100} max={40} text={`${display.ceilingDb} dB`}
        oninput={(v) => { display.auto = false; display.ceilingDb = v; }} />
    </Popover>
  {/if}
</div>

<style>
  .toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    padding: 6px 10px;
    border-bottom: 1px solid var(--border);
    font-size: 0.82rem;
  }
  .toolbar :global(button.chip) {
    font-size: 0.8rem;
  }
  .audio {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .audio:not(.on) {
    border-color: var(--amber);
    color: var(--amber-text);
  }
  .chip-text {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 0 6px;
    white-space: nowrap;
  }
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--accent);
  }
  .spacer {
    flex: 1;
  }
  .level-line .meter {
    position: relative;
  }
  .mark {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 2px;
    background: var(--amber);
  }
  .level-line {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .meter {
    flex: 1;
    height: 6px;
    background: var(--bg-3);
    border-radius: 3px;
    overflow: hidden;
  }
  .fill {
    display: block;
    height: 100%;
    background: var(--text-dim);
  }
  .fill.open {
    background: var(--ok);
  }
</style>
