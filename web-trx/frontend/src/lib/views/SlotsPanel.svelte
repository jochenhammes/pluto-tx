<!-- Slot modes (FT8, JS8): slot clock, what was decoded, the QSO and transmit settings, the station map. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import ModeButtons from "./ModeButtons.svelte";
  import Ft8Map from "./Ft8Map.svelte";
  import Js8Panel from "../Js8Panel.svelte";
  import { callKey, distanceAndBearing, resolvePosition, stationLocator } from "../map/resolve";
  import { heardList, knownLocators, type Heard } from "../state/ft8";

  let rx = $derived(app.active);
  let tx = $derived(app.tx);
  let isTxRx = $derived(app.coupling.rx === rx.n);
  let options = $derived(app.modeOptions);
  let locked = $derived(!app.txControls || tx.armed || tx.keyed);
  const commit = () => tx.mode === rx.mode && app.sendTxMode();
  const rxCommit = () => app.sendRxMode(rx.n);

  let onlyCq = $state(false);
  let period = $derived(rx.mode === "ft8" ? 15 : (options?.js8?.period_s[rx.params.js8.submode === "all" ? "normal" : rx.params.js8.submode] ?? 15));
  let pos = $derived(((app.now % period) + period) % period);
  let even = $derived(Math.floor(app.now / period) % 2 === 0);

  let heard = $derived(heardList(rx.ft8Slots, app.station.call));
  let shown = $derived((onlyCq ? heard.filter((h) => h.cq || h.toMe) : heard).slice(0, 60));
  let known = $derived(knownLocators(rx.ft8Slots));
  let own = $derived.by(() => {
    const p = stationLocator(app.station.locator);
    return p ? { lat: p[0], lon: p[1] } : null;
  });

  function where(h: Heard): { text: string; title: string } {
    if (!h.call) return { text: "", title: "" };
    const p = resolvePosition({ id: h.key, label: h.call, call: h.call, locator: h.locator }, known);
    if (!p || !own) return { text: "", title: "" };
    const d = distanceAndBearing(own, p);
    const km = `${$fmt.num(d.km, 0)} km`;
    return p.source === "prefix" ? { text: `≈ ${p.iso ?? ""}`, title: `${km}, ${d.deg}°` } : { text: km, title: `${d.deg}°` };
  }

  // A click on a decode: its sender becomes the DX call, the reply goes into the other slot. The message kind
  // stays the operator's.
  function pick(h: Heard): void {
    if (!h.call) return;
    app.selectedStation = callKey(h.call);
    if (!isTxRx || tx.armed || !app.txControls) return;
    tx.params.ft8.dx_call = h.call;
    tx.params.ft8.slot = Math.floor(h.slot.slot_start / 15) % 2 === 0 ? "odd" : "even";
    commit();
  }

  let selectedInfo = $derived.by(() => {
    if (!app.selectedStation || !own) return "";
    const h = heard.find((x) => x.call && callKey(x.call) === app.selectedStation);
    if (!h) return "";
    const p = resolvePosition({ id: h.key, label: h.call, call: h.call, locator: h.locator }, known);
    if (!p) return h.call;
    const d = distanceAndBearing(own, p);
    return `${h.call} ${p.source === "prefix" ? "≈ " : ""}${$fmt.num(d.km, 0)} km, ${d.deg}°`;
  });

  function js8Pick(call: string): void {
    if (tx.armed) return;
    tx.params.js8.to = call;
    if (!["directed", "snr_query", "snr_reply", "ack"].includes(tx.params.js8.kind)) tx.params.js8.kind = "directed";
    commit();
  }
  function js8Text(text: string): void {
    if (tx.armed) return;
    tx.params.js8.kind = "free";
    tx.params.js8.text = text;
    commit();
  }
  let clockWarning = $derived(!app.clockSynced);
</script>

<div class="section">
  <div class="head">
    <h2>{rx.mode === "js8" ? "JS8" : rx.mode === "ft8" ? "FT8" : "FT8 / JS8"}</h2>
    <ModeButtons view="slots" />
  </div>

  {#if rx.mode === "ft8" || rx.mode === "js8"}
    <div class="clock">
      <span class="mono">{$fmt.utc(app.now)} UTC · {rx.mode === "ft8" ? (even ? $t("rx.slot_first") : $t("rx.slot_second")) : $t("rx.period", { seconds: period })}</span>
      <span class={clockWarning ? "warn-text" : "synced"}>{clockWarning ? $t("rx.clock_unsynced") : $t("rx.clock_synced")}</span>
    </div>
    <div class="bar"><span class:odd={!even} style="width: {(pos / period) * 100}%"></span></div>
  {:else}
    <span class="dim">{$t("rx.choose_slot_mode")}</span>
  {/if}

  {#if rx.mode === "ft8"}
    <div class="row">
      <label class="check"><input type="checkbox" bind:checked={onlyCq} /> {$t("rx.only_cq")}</label>
      <div class="field">
        <label for="dec">Decoder</label>
        <select id="dec" bind:value={rx.params.ft8.decoder} onchange={rxCommit}>
          <option value="auto">{$t("common.auto")}</option>
          {#each rx.features.ft8?.rx_backends ?? [] as d}<option value={d}>{d}</option>{/each}
        </select>
      </div>
    </div>
    <div class="decodes">
      {#each shown as h, i (h.key)}
        {@const w = where(h)}
        {#if i === 0 || shown[i - 1].slot.slot_start !== h.slot.slot_start}
          <div class="slot-head dim">{$fmt.utc(h.slot.slot_start)} UTC · dB · DT · Hz</div>
        {/if}
        <button class="decode" class:cq={h.cq} class:me={h.toMe} class:sel={!!h.call && callKey(h.call) === app.selectedStation}
          onclick={() => pick(h)}>
          <span class="dim">{h.decode.snr_db}</span><span class="dim">{$fmt.num(h.decode.dt_s, 1)}</span><span class="dim">{h.decode.freq_hz}</span>
          <span class="text">{h.decode.text}</span><span class="dim km" title={w.title}>{w.text}</span>
        </button>
      {:else}
        <span class="dim">{$t("rx.ft8_quiet")}</span>
      {/each}
    </div>
    {#if rx.ft8Status?.last_error}<span class="error-text">{rx.ft8Status.last_error}</span>{/if}
    <span class="dim small">{$t("rx.ft8_status", { decoder: rx.ft8Status?.decoder ?? "—", slots: rx.ft8Status?.slots_decoded ?? 0 })}</span>

    {#if isTxRx && options?.ft8}
      <div class="chips">
        {#each options.ft8.message_kinds as k}
          <button class="chip kind" class:on={tx.params.ft8.kind === k} disabled={locked}
            onclick={() => { tx.params.ft8.kind = k; commit(); }}>{$t(`tx.ft8_${k}`)}</button>
        {/each}
      </div>
      {#if tx.params.ft8.kind === "free"}
        <div class="field"><label for="free">{$t("tx.free_text")}</label>
          <input id="free" type="text" maxlength={options.ft8.free_text_max} bind:value={tx.params.ft8.free_text} disabled={locked} onchange={commit} /></div>
      {:else if tx.params.ft8.kind !== "cq"}
        <div class="row">
          <div class="field"><label for="dx">{$t("tx.dx_call")}</label>
            <input id="dx" type="text" bind:value={tx.params.ft8.dx_call} disabled={locked} onchange={commit} /></div>
          {#if tx.params.ft8.kind === "report" || tx.params.ft8.kind === "r_report"}
            <div class="field"><label for="rep">{$t("tx.report_db")}</label>
              <input id="rep" type="number" min={options.ft8.report_range_db[0]} max={options.ft8.report_range_db[1]} bind:value={tx.params.ft8.report_db} disabled={locked} onchange={commit} /></div>
          {/if}
        </div>
      {/if}
      <div class="row">
        <div class="field"><label for="off">Offset Hz</label>
          <input id="off" type="number" min={options.ft8.tone_range_hz[0]} max={options.ft8.tone_range_hz[1]} step="10" bind:value={tx.params.ft8.offset_hz} disabled={locked} onchange={commit} /></div>
        <div class="field"><label for="slot">Slot</label>
          <select id="slot" bind:value={tx.params.ft8.slot} disabled={locked} onchange={commit}>
            {#each options.ft8.slots as s}<option value={s}>{$t(`tx.slot_${s}`)}</option>{/each}
          </select></div>
        <div class="field"><label for="cnt">{$t("tx.count")}</label>
          <input id="cnt" type="number" min="1" max={options.ft8.max_repeats} bind:value={tx.params.ft8.repeat_count} disabled={locked} onchange={commit} /></div>
      </div>
      <label class="check"><input type="checkbox" bind:checked={tx.params.ft8.drift_comp} disabled={locked} onchange={commit} /> {$t("tx.drift")}</label>
    {/if}

    <div class="maphead">
      <h3>{$t("map.where")}{selectedInfo ? ` · ${selectedInfo}` : ""}</h3>
      <button class="small" class:on={app.bigMap} onclick={() => (app.bigMap = !app.bigMap)}>⤢ {$t("map.big")}</button>
    </div>
    {#if !app.bigMap}<div class="map"><Ft8Map /></div>{/if}
    {#if !own}<span class="warn-text">{$t("map.no_locator")}</span>{/if}
    <span class="dim small">{$t("map.legend")}</span>
  {:else if rx.mode === "js8" && options?.js8}
    <div class="row">
      <div class="field"><label for="rspeed">{$t("rx.speed")}</label>
        <select id="rspeed" bind:value={rx.params.js8.submode} onchange={rxCommit}>
          {#each options.js8.rx_submodes as s}<option value={s}>{$t(`tx.speed_${s}`)}</option>{/each}
        </select></div>
      <div class="field"><label for="jdec">Decoder</label>
        <select id="jdec" bind:value={rx.params.js8.decoder} onchange={rxCommit}>
          <option value="auto">{$t("common.auto")}</option>
          {#each rx.features.js8?.rx_backends ?? [] as d}<option value={d}>{d === "js8" ? "JS8Call" : d === "own" ? $t("rx.decoder_own") : d}</option>{/each}
        </select></div>
    </div>
    <span class="dim small">{$t("rx.js8_hint")}</span>

    {#if isTxRx}
      <div class="row">
        <div class="field"><label for="jk">{$t("tx.kind")}</label>
          <select id="jk" bind:value={tx.params.js8.kind} disabled={locked} onchange={commit}>
            {#each options.js8.message_kinds as k}<option value={k}>{$t(`tx.js8_${k}`)}</option>{/each}
          </select></div>
        {#if ["directed", "snr_query", "snr_reply", "ack"].includes(tx.params.js8.kind)}
          <div class="field"><label for="jto">{$t("tx.to")}</label>
            <input id="jto" type="text" bind:value={tx.params.js8.to} disabled={locked} onchange={commit} /></div>
        {/if}
        {#if tx.params.js8.kind === "snr_reply"}
          <div class="field"><label for="jsnr">{$t("tx.report_db")}</label>
            <input id="jsnr" type="number" min={options.js8.report_range_db[0]} max={options.js8.report_range_db[1]} bind:value={tx.params.js8.report_db} disabled={locked} onchange={commit} /></div>
        {/if}
      </div>
      {#if ["allcall", "directed", "free"].includes(tx.params.js8.kind)}
        <div class="field"><label for="jtext">{$t("tx.message")}</label>
          <input id="jtext" type="text" maxlength={options.js8.text_max} bind:value={tx.params.js8.text} disabled={locked} onchange={commit} /></div>
      {/if}
      <div class="row">
        <div class="field"><label for="jsp">{$t("rx.speed")}</label>
          <select id="jsp" bind:value={tx.params.js8.submode} disabled={locked} onchange={commit}>
            {#each options.js8.submodes as s}<option value={s}>{$t(`tx.speed_${s}`)}</option>{/each}
          </select></div>
        <div class="field"><label for="joff">Offset Hz</label>
          <input id="joff" type="number" min={options.js8.tone_range_hz[0]} max={options.js8.tone_range_hz[1] - (options.js8.bandwidth_hz[tx.params.js8.submode] ?? 50)} step="10" bind:value={tx.params.js8.offset_hz} disabled={locked} onchange={commit} /></div>
      </div>
      <label class="check"><input type="checkbox" bind:checked={tx.params.js8.drift_comp} disabled={locked} onchange={commit} /> {$t("tx.drift")}</label>
      {#if !rx.features.js8?.jsc && tx.params.js8.submode !== "normal" && ["allcall", "directed", "free"].includes(tx.params.js8.kind)}
        <span class="warn-text">{$t("tx.jsc_missing")}</span>
      {/if}
    {/if}
    <div class="decoded"><Js8Panel messages={rx.js8Messages} periods={rx.js8Periods} status={rx.js8Status} myCall={app.station.call}
      onPick={isTxRx && rx.features.js8?.tx ? js8Pick : null}
      auto={isTxRx && rx.features.js8?.tx ? tx.js8Auto : null} autoEvents={tx.js8AutoEvents} inbox={tx.js8Inbox}
      txReady={tx.connected && tx.mode === "js8" && app.txControls}
      onAuto={(action, params = {}) => app.client.request("js8_auto", { action, ...params })} onUseText={js8Text} /></div>
  {/if}
</div>

<style>
  .head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
  }
  .clock {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    font-size: 0.8rem;
  }
  .synced {
    color: var(--ok);
  }
  .bar {
    height: 5px;
    border-radius: 3px;
    background: var(--bg-3);
    overflow: hidden;
  }
  .bar span {
    display: block;
    height: 100%;
    background: var(--accent);
  }
  .bar span.odd {
    background: #9b7bff;
  }
  .decodes {
    display: flex;
    flex-direction: column;
    max-height: 260px;
    min-height: 60px;
    overflow: auto;
    font-family: var(--mono);
    font-size: 0.8rem;
  }
  .decode {
    flex: none;
    display: grid;
    grid-template-columns: 30px 32px 42px 1fr auto;
    gap: 8px;
    align-items: baseline;
    min-height: 26px;
    padding: 3px 8px;
    border: none;
    background: transparent;
    text-align: left;
    font-family: inherit;
    font-size: inherit;
  }
  .slot-head {
    flex: none;
    padding: 3px 8px 1px;
    font-size: 0.72rem;
    border-top: 1px solid var(--border);
  }
  .text {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .decode.cq {
    color: #bfe9ff;
  }
  .decode.me {
    background: var(--amber-dim);
    color: var(--amber-text);
  }
  .decode.sel {
    background: var(--accent-dim);
  }
  .kind.on {
    border-color: var(--amber);
    background: var(--amber-dim);
  }
  .maphead {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }
  .decoded {
    display: flex;
    flex-direction: column;
    height: 420px;
    flex: none;
  }
  .map {
    height: 300px;
    border-radius: var(--radius);
    overflow: hidden;
    border: 1px solid var(--border);
  }
  .small {
    font-size: 0.75rem;
  }
</style>
