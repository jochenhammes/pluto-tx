<!-- Voice: mode buttons, the settings of the chosen mode, what it decodes, own audio and speakers. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs, savePrefs } from "../state/prefs.svelte";
  import { t, fmt } from "../i18n";
  import ModeButtons from "./ModeButtons.svelte";
  import MyAudio from "./MyAudio.svelte";
  import Speakers from "./Speakers.svelte";
  import DmrInfo from "./DmrInfo.svelte";
  import DvInfo from "./DvInfo.svelte";
  import DvHint from "./DvHint.svelte";

  let rx = $derived(app.active);
  let tx = $derived(app.tx);
  let isTxRx = $derived(app.coupling.rx === rx.n);
  let options = $derived(app.modeOptions);
  let locked = $derived(!app.txControls || tx.keyed);
  const commit = () => tx.mode === rx.mode && app.sendTxMode();
  const rxCommit = () => app.sendRxMode(rx.n);

  // CTCSS and DCS are two kinds of the same sub-audible signal: choosing one switches the other off
  let dcsCode = $derived(String(tx.params.fm.dcs ?? "").slice(0, 3));
  let dcsInverted = $derived(String(tx.params.fm.dcs ?? "").endsWith("I"));
  function ctcss(): void {
    if (tx.params.fm.ctcss_hz !== null) tx.params.fm.dcs = null;
    commit();
  }
  function dcs(code: string, inverted: boolean): void {
    tx.params.fm.dcs = code ? code + (inverted ? "I" : "N") : null;
    if (code) tx.params.fm.ctcss_hz = null;
    commit();
  }
</script>

<div class="section">
  <h2>{$t("view.voice")} · RX {rx.n}</h2>
  <ModeButtons view="voice" />
  <DvHint />
  {#if rx.mode === "wfm" && isTxRx}<span class="dim">{$t("tx.rx_only_mode")}</span>{/if}

  {#if rx.mode === "fm"}
    {#if isTxRx && tx.handTuned}
      <span class="dim">{$t("view.radio_tx_settings")}</span>
    {:else if isTxRx}
      <div class="row">
        <div class="field">
          <label for="dev">{$t("tx.deviation")}</label>
          <select id="dev" bind:value={tx.params.fm.deviation_hz} disabled={locked} onchange={commit}>
            {#each options?.fm.deviation_choices_hz ?? [] as d}<option value={d}>±{$fmt.num(d / 1000, 1)} kHz</option>{/each}
          </select>
        </div>
        <div class="field">
          <label for="ctcss">CTCSS</label>
          <select id="ctcss" bind:value={tx.params.fm.ctcss_hz} disabled={locked} onchange={ctcss}>
            <option value={null}>{$t("common.off")}</option>
            {#each options?.fm.ctcss_tones_hz ?? [] as tone}<option value={tone}>{$fmt.num(tone, 1)} Hz</option>{/each}
          </select>
        </div>
        <div class="field">
          <label for="dcs">DCS</label>
          <select id="dcs" value={dcsCode} disabled={locked} onchange={(e) => dcs(e.currentTarget.value, dcsInverted)}>
            <option value="">{$t("common.off")}</option>
            {#each options?.fm.dcs_codes ?? [] as code}<option value={code}>{code}</option>{/each}
          </select>
        </div>
      </div>
      {#if dcsCode}
        <label class="check"><input type="checkbox" checked={dcsInverted} disabled={locked}
          onchange={(e) => dcs(dcsCode, e.currentTarget.checked)} /> {$t("tx.dcs_inverted")}</label>
      {/if}
      <label class="check"><input type="checkbox" bind:checked={tx.params.fm.preemphasis} disabled={locked} onchange={commit} />
        {$t("tx.preemphasis")}</label>
    {/if}
    {#if !rx.handTuned}
      <label class="check"><input type="checkbox" bind:checked={rx.params.fm.deemphasis} disabled={!rx.connected} onchange={rxCommit} />
        {$t("rx.deemphasis")}</label>
    {/if}
  {:else if rx.mode === "m17"}
    {#if isTxRx}
      <div class="row">
        <div class="field"><label for="src17">{$t("tx.source_call")}</label>
          <input id="src17" type="text" bind:value={tx.params.m17.src_callsign} disabled={locked} onchange={commit} /></div>
        <div class="field"><label for="dst17">{$t("tx.destination")}</label>
          <input id="dst17" type="text" bind:value={tx.params.m17.dst_callsign} disabled={locked} onchange={commit} /></div>
      </div>
    {/if}
    {#if rx.m17}
      <div class="caller mono">{rx.m17.src} <span class="dim">→</span> {rx.m17.dst}</div>
      <span class="dim">{$t("rx.last_heard", { time: rx.m17.time })}</span>
    {:else}
      <span class="dim">{$t("rx.m17_quiet")}</span>
    {/if}
  {:else if rx.mode === "dmr"}
    {#if isTxRx}
      <div class="row">
        <div class="field"><label for="dmrid">{$t("tx.dmr_id")}</label>
          <input id="dmrid" type="number" min="1" max="16777215" value={prefs.dmr.src_id || ""} disabled={locked}
            onchange={(e) => { prefs.dmr.src_id = Number(e.currentTarget.value) || 0; savePrefs(); commit(); }} /></div>
        <div class="field"><label for="dmrcc">Color Code</label>
          <input id="dmrcc" type="number" min="0" max="15" bind:value={prefs.dmr.color_code} disabled={locked} onchange={commit} /></div>
      </div>
      <div class="row">
        <div class="field"><label for="dmrdst">{prefs.dmr.private ? $t("tx.dmr_id_other") : $t("tx.talkgroup")}</label>
          <input id="dmrdst" type="number" min="1" max="16777215" bind:value={prefs.dmr.dst_id} disabled={locked} onchange={commit} /></div>
        <label class="check"><input type="checkbox" bind:checked={prefs.dmr.private} disabled={locked} onchange={commit} /> {$t("tx.dmr_private")}</label>
      </div>
      <div class="field"><label for="alias">Talker Alias</label>
        <input id="alias" type="text" maxlength="27" placeholder={app.station.call} bind:value={prefs.dmr.alias} disabled={locked} onchange={commit} /></div>
      {#if !prefs.dmr.src_id}<span class="warn-text">{$t("tx.dmr_id_needed")}</span>{/if}
    {/if}
    <DmrInfo />
  {:else if rx.mode === "dstar"}
    {#if isTxRx}
      <div class="row">
        <div class="field"><label for="dsur">{$t("tx.destination")}</label>
          <input id="dsur" type="text" maxlength="8" autocapitalize="characters" bind:value={tx.params.dstar.ur} disabled={locked} onchange={commit} /></div>
        <div class="field"><label for="dssuf">{$t("tx.dstar_suffix")}</label>
          <input id="dssuf" type="text" maxlength="4" autocapitalize="characters" bind:value={tx.params.dstar.suffix} disabled={locked} onchange={commit} /></div>
      </div>
      <div class="row">
        <div class="field"><label for="dsr1">RPT1</label>
          <input id="dsr1" type="text" maxlength="8" placeholder="DIRECT" autocapitalize="characters" bind:value={tx.params.dstar.rpt1} disabled={locked} onchange={commit} /></div>
        <div class="field"><label for="dsr2">RPT2</label>
          <input id="dsr2" type="text" maxlength="8" placeholder="DIRECT" autocapitalize="characters" bind:value={tx.params.dstar.rpt2} disabled={locked} onchange={commit} /></div>
      </div>
      <div class="field"><label for="dstext">{$t("tx.dstar_text")}</label>
        <input id="dstext" type="text" maxlength="20" bind:value={tx.params.dstar.text} disabled={locked} onchange={commit} /></div>
      {#if !app.station.call}<span class="warn-text">{$t("tx.dv_call_needed")}</span>{/if}
    {/if}
    <DvInfo />
  {:else if rx.mode === "c4fm"}
    {#if isTxRx}
      <div class="row">
        <div class="field"><label for="ysfdst">{$t("tx.destination")}</label>
          <input id="ysfdst" type="text" maxlength="10" autocapitalize="characters" bind:value={tx.params.c4fm.destination} disabled={locked} onchange={commit} /></div>
        <div class="field"><label for="ysfdg">DG-ID</label>
          <input id="ysfdg" type="number" min="0" max="99" bind:value={tx.params.c4fm.dgid} disabled={locked} onchange={commit} /></div>
      </div>
      <div class="row">
        <div class="field"><label for="ysfdl">Downlink</label>
          <input id="ysfdl" type="text" maxlength="10" autocapitalize="characters" bind:value={tx.params.c4fm.downlink} disabled={locked} onchange={commit} /></div>
        <div class="field"><label for="ysful">Uplink</label>
          <input id="ysful" type="text" maxlength="10" autocapitalize="characters" bind:value={tx.params.c4fm.uplink} disabled={locked} onchange={commit} /></div>
      </div>
      <label class="check"><input type="checkbox" bind:checked={tx.params.c4fm.narrow} disabled={locked} onchange={commit} /> {$t("tx.c4fm_narrow")}</label>
      {#if !app.station.call}<span class="warn-text">{$t("tx.dv_call_needed")}</span>{/if}
    {/if}
    <DvInfo />
  {:else if rx.mode === "rade"}
    {#if isTxRx}
      <label class="check"><input type="checkbox" bind:checked={tx.params.rade.eoo} disabled={locked} onchange={commit} /> {$t("tx.rade_eoo")}</label>
    {/if}
    <span class="dim">
      {#if rx.rade}{rx.rade.synced ? $t("rx.synced", { snr: $fmt.num(rx.rade.snr_db, 0), offset: $fmt.num(rx.rade.freq_offset_hz, 0) }) : $t("rx.not_synced")}
      {:else}{$t("rx.not_synced")}{/if}
    </span>
  {:else if rx.mode === "wfm"}
    <label class="check"><input type="checkbox" bind:checked={rx.params.wfm.stereo} disabled={!rx.connected} onchange={rxCommit} /> Stereo</label>
    <div class="field">
      <label for="deemph">De-Emphasis</label>
      <select id="deemph" bind:value={rx.params.wfm.deemphasis_us} disabled={!rx.connected} onchange={rxCommit}>
        {#each options?.wfm?.deemphasis_choices_us ?? [50, 75, 0] as us}
          <option value={us}>{us === 0 ? $t("common.off") : `${us} µs`}</option>
        {/each}
      </select>
    </div>
    <span class="dim">
      {rx.wfm === null ? "—" : rx.wfm.pilot ? (rx.params.wfm.stereo ? $t("rx.stereo_pilot", { khz: $fmt.num(rx.wfm.pilotKhz, 1) }) : $t("rx.pilot_mono")) : $t("rx.mono")}
    </span>
  {/if}
</div>
<MyAudio />
<Speakers />

<style>
  .caller {
    font-size: 1.15rem;
  }
</style>
