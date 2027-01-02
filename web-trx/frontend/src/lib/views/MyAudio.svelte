<!-- "Mein Audio": where the TX audio of this browser comes from and how the server processes it. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs, savePrefs } from "../state/prefs.svelte";
  import { t, fmt } from "../i18n";
  import Slider from "../components/Slider.svelte";

  let source = $derived(prefs.source);
  let settings = $derived(app.tx.settings);
  let processed = $derived(["fm", "ssb", "lsb"].includes(app.tx.mode));
  let mic = $derived(app.mic);
  let locked = $derived(app.tx.keyed || app.tx.requested);

  function changed(): void {
    savePrefs();
    mic.changed();
  }
  const set = (name: string, value: number | boolean) => app.setTxGain(name, value);
  let pct = $derived(Math.max(0, Math.min(100, ((mic.levelDb + 60) / 60) * 100)));
</script>

<div class="section">
  <h3>{$t("audio.mine")}</h3>
  <div class="row">
    <div class="chips">
      <button class="chip" class:on={source.kind === "device"} disabled={locked}
        onclick={() => { source.kind = "device"; changed(); }}>{$t("audio.input")}</button>
      <button class="chip" class:on={source.kind === "file"} disabled={locked}
        onclick={() => { source.kind = "file"; changed(); }}>{$t("audio.file")}</button>
    </div>
  </div>
  {#if source.kind === "device"}
    <div class="field">
      <label for="src">{$t("audio.source")}</label>
      <select id="src" value={source.deviceId} disabled={locked}
        onchange={(e) => { source.deviceId = e.currentTarget.value; changed(); }}>
        <option value="">{$t("audio.default_input")}</option>
        {#each mic.devices.filter((d) => d.deviceId && d.deviceId !== "default") as d (d.deviceId)}
          <option value={d.deviceId}>{d.label}</option>
        {/each}
      </select>
    </div>
    <label class="check">
      <input type="checkbox" checked={mic.processing} disabled={locked}
        onchange={(e) => { source.processingById = { ...source.processingById, [source.deviceId]: e.currentTarget.checked }; changed(); }} />
      {$t("audio.processing")}
    </label>
    <div class="row">
      <button class="small" class:on={mic.monitoring} disabled={locked} onclick={() => mic.toggleMonitor()}>{$t("audio.show_level")}</button>
      <button class="small" onclick={() => mic.grant()}>{$t("audio.list_inputs")}</button>
    </div>
  {:else}
    <input type="file" accept="audio/*" disabled={locked} aria-label={$t("audio.file")}
      onchange={(e) => { const f = e.currentTarget.files?.[0]; if (f) void mic.chooseFile(f); }} />
    {#if mic.fileName}<span class="dim mono">{mic.fileName} · {$fmt.num(mic.fileDurationS, 1)} s</span>{/if}
    {#if mic.fileError}<span class="error-text">{mic.fileError}</span>{/if}
    <label class="check"><input type="checkbox" checked={source.loop} disabled={locked}
      onchange={(e) => { source.loop = e.currentTarget.checked; changed(); }} /> {$t("audio.loop")}</label>
  {/if}
  <div class="meter" class:hot={mic.levelDb > -3} title={$t("audio.peak")}><span style="width: {pct}%"></span></div>
  <span class="dim mono stats">{mic.levelDb > -90 ? `${$fmt.num(mic.levelDb, 1)} dBFS` : "—"}</span>
  {#if mic.error && mic.error !== "no_file"}<span class="error-text">{mic.error}</span>{/if}
  <Slider label={$t("audio.gain")} value={source.gainDb} min={-30} max={20} text={`${source.gainDb > 0 ? "+" : ""}${source.gainDb} dB`}
    oninput={(v) => { source.gainDb = v; changed(); }} />

  {#if settings && processed}
    <Slider label={$t("audio.nf_gain")} value={settings.nf_gain} min={0} max={3} step={0.05}
      text={`${Math.round(settings.nf_gain * 100)} %`} disabled={!app.txControls} onchange={(v) => set("nf_gain", v)} />
    <label class="check"><input type="checkbox" checked={settings.gate_enabled} disabled={!app.txControls}
      onchange={(e) => set("gate_enabled", e.currentTarget.checked)} /> {$t("audio.gate")}</label>
    {#if settings.gate_enabled}
      <Slider label={$t("audio.gate_threshold")} value={settings.gate_threshold_db} min={-80} max={-20}
        text={`${settings.gate_threshold_db} dB`} disabled={!app.txControls} onchange={(v) => set("gate_threshold_db", v)} />
    {/if}
    <label class="check"><input type="checkbox" checked={settings.compressor_enabled} disabled={!app.txControls}
      onchange={(e) => set("compressor_enabled", e.currentTarget.checked)} /> {$t("audio.compressor")}
      {#if app.tx.compressorGrDb !== null && app.tx.keyed}<span class="dim">{$t("audio.reduction", { db: Math.abs(app.tx.compressorGrDb) })}</span>{/if}</label>
    {#if settings.compressor_enabled}
      <Slider label={$t("audio.threshold")} value={settings.compressor_threshold_db} min={-40} max={0}
        text={`${settings.compressor_threshold_db} dB`} disabled={!app.txControls} onchange={(v) => set("compressor_threshold_db", v)} />
      <Slider label={$t("audio.ratio")} value={settings.compressor_ratio} min={1} max={10}
        text={`${settings.compressor_ratio}:1`} disabled={!app.txControls} onchange={(v) => set("compressor_ratio", v)} />
    {/if}
    <label class="check"><input type="checkbox" checked={settings.limiter_enabled} disabled={!app.txControls}
      onchange={(e) => set("limiter_enabled", e.currentTarget.checked)} /> {$t("audio.limiter")}</label>
    {#if app.tx.mode === "fm" && !app.tx.handTuned}
      <Slider label={$t("audio.subtone_level")} value={settings.subtone_level_pct} min={5} max={25}
        text={`${settings.subtone_level_pct} %`} disabled={!app.txControls} onchange={(v) => set("subtone_level_pct", v)} />
    {/if}
  {/if}
  {#if app.tx.audioStats}
    {@const s = app.tx.audioStats}
    <span class="dim stats">{$t(s.final ? "audio.last_over" : "audio.current_over", {
      audio: s.audio_s, wall: s.wall_s, gap: s.max_gap_ms, underruns: s.underruns, dropped: s.dropped_ms })}</span>
  {/if}
</div>

<style>
  .meter {
    height: 8px;
    background: var(--bg-3);
    border-radius: 4px;
    overflow: hidden;
  }
  .meter span {
    display: block;
    height: 100%;
    background: var(--ok);
  }
  .meter.hot span {
    background: var(--danger);
  }
  .stats {
    font-size: 0.74rem;
  }
</style>
