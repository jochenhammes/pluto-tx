<!-- Text modes: what was received, and the settings of the transmission (the message is typed in the TX bar). -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";
  import ModeButtons from "./ModeButtons.svelte";
  import ReceivedText from "./ReceivedText.svelte";
  import JttyPanel from "../JttyPanel.svelte";
  import AprsMessages from "../AprsMessages.svelte";
  import MeshcoreMessages from "../MeshcoreMessages.svelte";

  let rx = $derived(app.active);
  let tx = $derived(app.tx);
  let isTxRx = $derived(app.coupling.rx === rx.n);
  let options = $derived(app.modeOptions);
  let locked = $derived(!app.txControls || tx.keyed);
  const commit = () => tx.mode === rx.mode && app.sendTxMode();
  const rxCommit = () => app.sendRxMode(rx.n);
  // RTTY: the same mark, shift, baud and polarity for both directions
  function rtty(): void {
    rxCommit();
    if (isTxRx) {
      const { mark_hz, shift_hz, baud, reverse } = rx.params.rtty;
      Object.assign(tx.params.rtty, { mark_hz, shift_hz, baud, reverse });
      commit();
    }
  }
  // PSK31: one audio tone for both directions
  function psk31(): void {
    rxCommit();
    if (isTxRx) {
      tx.params.psk31.tone_hz = rx.params.psk31.tone_hz;
      commit();
    }
  }
  function tuneBoth(hz: number): void {
    app.tuneRx(rx.n, hz);
    if (isTxRx && !app.coupling.coupled) app.tuneTx(hz);
  }
  let presets = $derived(app.rx[1].features.meshcore?.presets ?? []);
  let duty = $derived(tx.meshcoreSendInfo);
</script>

<div class="section">
  <h2>{$t("view.text")} · RX {rx.n}</h2>
  <ModeButtons view="text" />
  {#if isTxRx && tx.modes.includes("digitext")}
    <div class="row">
      <button class="chip" class:on={tx.mode === "digitext"} aria-pressed={tx.mode === "digitext"} disabled={locked}
        onclick={() => app.toggleTxOnly("digitext")}>{modeName("digitext")}</button>
      <span class="dim small">{$t("tx.tx_only")}</span>
    </div>
    {#if tx.mode === "digitext" && options?.digitext}
      <div class="row">
        <div class="field"><label for="dlay">{$t("tx.layout")}</label>
          <select id="dlay" bind:value={tx.params.digitext.layout} disabled={locked} onchange={() => app.sendTxMode()}>
            <option value="horizontal">{$t("tx.horizontal")}</option>
            <option value="vertical">{$t("tx.vertical")}</option>
          </select></div>
        <div class="field"><label for="dzoom">{$t("tx.font_size")}</label>
          <input id="dzoom" type="number" min={options.digitext.zoom_range[0]} max={options.digitext.zoom_range[1]}
            bind:value={tx.params.digitext.zoom} disabled={locked} onchange={() => app.sendTxMode()} /></div>
        <div class="field"><label for="dmin">{$t("tx.carrier_distance")}</label>
          <input id="dmin" type="number" step="100" min={options.digitext.min_freq_hz_range[0]} max={options.digitext.min_freq_hz_range[1]}
            bind:value={tx.params.digitext.min_freq_hz} disabled={locked} onchange={() => app.sendTxMode()} /></div>
      </div>
      <span class="dim small">{$t("tx.digitext_hint")}</span>
    {/if}
  {/if}

  {#if rx.mode === "rtty" && options?.rtty}
    <div class="row">
      <div class="field"><label for="mark">Mark Hz</label>
        <input id="mark" type="number" min={options.rtty.mark_hz_range[0]} max={options.rtty.mark_hz_range[1]} step="5"
          bind:value={rx.params.rtty.mark_hz} onchange={rtty} /></div>
      <div class="field"><label for="shift">Shift</label>
        <select id="shift" bind:value={rx.params.rtty.shift_hz} onchange={rtty}>
          {#each options.rtty.shift_hz_choices as v}<option value={v}>{v} Hz</option>{/each}
        </select></div>
      <div class="field"><label for="baud">Baud</label>
        <select id="baud" bind:value={rx.params.rtty.baud} onchange={rtty}>
          {#each options.rtty.baud_choices as v}<option value={v}>{v}</option>{/each}
        </select></div>
    </div>
    <label class="check"><input type="checkbox" bind:checked={rx.params.rtty.reverse} onchange={rtty} /> Reverse</label>
    <ReceivedText text={rx.rttyText} onClear={() => rx.clearRtty()} />
    <span class="dim small">{$t("rx.rtty_hint")}</span>
  {:else if rx.mode === "psk31" && options?.psk31}
    <div class="row">
      <div class="field"><label for="psktone">{$t("rx.tone")}</label>
        <input id="psktone" type="number" min={options.psk31.tone_range_hz[0]} max={options.psk31.tone_range_hz[1]} step="10"
          bind:value={rx.params.psk31.tone_hz} onchange={psk31} /></div>
      {#if rx.psk31Tone !== null}<span class="dim small">{$t("rx.afc_at", { hz: rx.psk31Tone })}</span>{/if}
    </div>
    <ReceivedText text={rx.psk31Text} onClear={() => rx.clearPsk31()} />
    <span class="dim small">{$t("rx.psk31_hint")}</span>
  {:else if rx.mode === "pocsag"}
    <div class="list">
      {#each [...rx.pocsag].reverse() as c, i (i)}
        <div class="entry">
          <span class="dim mono">{c.time}</span> <b>RIC {c.ric}</b>/{c.func} <span class="dim">{c.baud} Bd</span> {c.text}
        </div>
      {:else}
        <span class="dim">{$t("rx.pocsag_quiet")}</span>
      {/each}
    </div>
  {:else if rx.mode === "jtty" && options?.jtty}
    <div class="row">
      <div class="field"><label for="jdial">{$t("rx.dial")}</label>
        <select id="jdial" value="" onchange={(e) => { if (e.currentTarget.value) tuneBoth(Number(e.currentTarget.value)); e.currentTarget.value = ""; }}>
          <option value="">{$t("rx.choose")}</option>
          {#each options.jtty.dial_freqs_hz as hz}<option value={hz}>{$fmt.mhz(hz, 3)} MHz</option>{/each}
        </select></div>
      <div class="field"><label for="jfreq">{$t("rx.audio_hz")}</label>
        <input id="jfreq" type="number" min={options.jtty.tone_range_hz[0]} max={options.jtty.tone_range_hz[1]} step="10"
          bind:value={rx.params.jtty.freq_hz} onchange={rxCommit} /></div>
      <div class="field"><label for="jtol">± Hz</label>
        <input id="jtol" type="number" min={options.jtty.tolerance_range_hz[0]} max={options.jtty.tolerance_range_hz[1]} step="10"
          bind:value={rx.params.jtty.tolerance_hz} onchange={rxCommit} /></div>
    </div>
    {#if isTxRx}
      <div class="row">
        <div class="field"><label for="jtone">{$t("tx.tone_hz")}</label>
          <input id="jtone" type="number" min={options.jtty.tone_range_hz[0]} max={options.jtty.tone_range_hz[1]} step="10"
            bind:value={tx.params.jtty.tone_hz} disabled={locked} onchange={commit} /></div>
        <label class="check"><input type="checkbox" bind:checked={tx.params.jtty.drift_comp} disabled={locked} onchange={commit} /> {$t("tx.drift")}</label>
      </div>
    {/if}
    <div class="decoded"><JttyPanel messages={rx.jtty} connected={rx.connected} droppedS={rx.jttyDroppedS} error={rx.jttyError}
      onClear={() => app.client.request("jtty_clear", { rx: rx.n })} /></div>
  {:else if rx.mode === "aprs"}
    {#if isTxRx}
      <div class="row">
        <div class="field"><label for="akind">{$t("tx.kind")}</label>
          <select id="akind" bind:value={tx.params.aprs.kind} disabled={locked} onchange={commit}>
            <option value="beacon">{$t("tx.aprs_beacon")}</option>
            <option value="message">{$t("tx.aprs_message")}</option>
          </select></div>
        <div class="field"><label for="apath">{$t("tx.path")}</label>
          <select id="apath" bind:value={tx.params.aprs.path} disabled={locked} onchange={commit}>
            <option value="WIDE1-1,WIDE2-1">WIDE1-1,WIDE2-1</option>
            <option value="WIDE2-1">WIDE2-1</option>
            <option value="none">{$t("common.none")}</option>
          </select></div>
        {#if tx.params.aprs.kind === "beacon"}
          <div class="field"><label for="asym">{$t("tx.symbol")}</label>
            <input id="asym" type="text" maxlength="2" bind:value={tx.params.aprs.symbol} disabled={locked} onchange={commit} /></div>
        {/if}
      </div>
      <button class="small" disabled={locked} title={$t("tx.aprs_freq_hint")} onclick={() => tuneBoth(144_800_000)}>{$fmt.mhz(144_800_000, 3)} MHz</button>
      <span class="dim small">
        {app.station.call || $t("tx.no_call")}
        {#if tx.params.aprs.kind === "beacon"} · {$t("tx.aprs_position", { locator: app.station.locator || "—" })}{/if}
        · {$t("tx.aprs_share")}
      </span>
    {/if}
    <div class="decoded"><AprsMessages messages={rx.aprsMessages} myCall={app.station.call} notice={tx.aprsNotice} autoAck={tx.aprsAutoAck}
      canAutoAck={!!app.station.call && app.txControls && rx.n === 1} onAutoAck={(enabled) => app.client.request("aprs_auto_ack", { enabled })} /></div>
    <span class="dim small">{$t("rx.packets", { count: rx.aprsFrames })}</span>
  {:else if rx.mode === "meshcore"}
    <div class="row">
      <div class="field"><label for="mpre">Preset</label>
        <select id="mpre" bind:value={rx.params.meshcore.preset} onchange={() => { tx.params.meshcore.preset = rx.params.meshcore.preset; rxCommit(); if (isTxRx) commit(); }}>
          {#each presets as p, i}<option value={i}>{p.name}</option>{/each}
        </select></div>
      {#if isTxRx}
        <div class="field"><label for="mkind">{$t("tx.kind")}</label>
          <select id="mkind" bind:value={tx.params.meshcore.kind} disabled={locked} onchange={commit}>
            <option value="advert">Advert</option>
            <option value="group">{$t("tx.mc_group")}</option>
            <option value="direct">{$t("tx.mc_direct")}</option>
          </select></div>
        <div class="field"><label for="mroute">{$t("tx.route")}</label>
          <select id="mroute" bind:value={tx.params.meshcore.route} disabled={locked} onchange={commit} title={$t("tx.route_hint")}>
            <option value="direct">Direct</option>
            <option value="flood">Flood</option>
          </select></div>
      {/if}
    </div>
    {#if isTxRx}
      <div class="row">
        <div class="field"><label for="mname">{$t("tx.name")}</label>
          <input id="mname" type="text" maxlength="32" placeholder={app.station.call} bind:value={tx.params.meshcore.name} disabled={locked} onchange={commit} /></div>
        {#if tx.params.meshcore.kind === "advert"}
          <div class="field"><label for="mrole">{$t("tx.role")}</label>
            <select id="mrole" bind:value={tx.params.meshcore.role} disabled={locked} onchange={commit}>
              <option value={1}>Chat</option><option value={2}>Repeater</option><option value={3}>Room Server</option><option value={4}>Sensor</option>
            </select></div>
          <label class="check"><input type="checkbox" bind:checked={tx.params.meshcore.with_position} disabled={locked} onchange={commit} /> {$t("tx.with_position")}</label>
        {:else if tx.params.meshcore.kind === "group"}
          <div class="field"><label for="mch">{$t("tx.channel")}</label>
            <select id="mch" bind:value={tx.params.meshcore.channel} disabled={locked} onchange={commit}>
              <option value="Public">Public</option>
              {#each rx.meshcoreChannels as c (c.name)}<option value={c.name}>{c.name}</option>{/each}
            </select></div>
        {:else}
          <div class="field"><label for="mnode">{$t("tx.heard_node")}</label>
            <select id="mnode" value="" disabled={locked} onchange={(e) => { tx.params.meshcore.recipient = e.currentTarget.value; commit(); }}>
              <option value="">{$t("rx.choose")}</option>
              {#each rx.meshcore as node (node.label)}<option value={node.icao}>{node.callsign || node.icao?.slice(0, 12)}</option>{/each}
            </select></div>
        {/if}
      </div>
      {#if tx.params.meshcore.kind === "direct"}
        <div class="field"><label for="mrec">{$t("tx.public_key")}</label>
          <input id="mrec" type="text" maxlength="64" bind:value={tx.params.meshcore.recipient} disabled={locked} onchange={commit} /></div>
      {/if}
      <span class="dim small">{$t("tx.mc_rules")}
        {#if duty}<br />{$t("tx.mc_sent", { airtime: $fmt.num(duty.airtime_s, 2), used: Math.round(duty.duty_used_s), budget: Math.round(duty.duty_budget_s) })}{/if}
      </span>
    {/if}
    <span class="dim small">{$t("rx.mc_status", { packets: rx.meshcoreStatus?.frames ?? 0, hidden: rx.meshcoreStatus?.hidden ?? 0 })}</span>
    <div class="decoded"><MeshcoreMessages messages={rx.meshcoreMessages} channels={rx.meshcoreChannels} decryptDm={rx.meshcoreDecryptDm}
      showUnverified={rx.meshcoreShowUnverified} publicKey={rx.meshcorePublicKey}
      onSaveChannel={(name, secret) => app.client.request("meshcore_channel_set", { rx: rx.n, name, secret })}
      onDeleteChannel={(name) => app.client.request("meshcore_channel_delete", { rx: rx.n, name })}
      onOptions={(o) => app.client.request("meshcore_options", { rx: rx.n, ...o })} /></div>
  {/if}
</div>

<style>
  .small {
    font-size: 0.76rem;
  }
  .list {
    max-height: 50vh;
    overflow: auto;
    font-size: 0.85rem;
  }
  .decoded {
    display: flex;
    flex-direction: column;
    height: 320px;
    flex: none;
  }
  .entry {
    padding: 3px 0;
    border-bottom: 1px solid var(--border);
  }
</style>
