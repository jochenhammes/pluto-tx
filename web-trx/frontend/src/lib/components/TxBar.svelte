<!-- The transmit bar: state (always at the same place), PTT or message, power. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";
  import TxPower from "./TxPower.svelte";
  import TxMessage from "./TxMessage.svelte";
  import { touch } from "../media.svelte";

  let { compact = false }: { compact?: boolean } = $props();

  let tx = $derived(app.tx);
  let state = $derived(app.txState);
  let seconds = $derived(tx.keyed && tx.keyedAt ? Math.max(0, Math.floor(app.now - app.serverOffsetS - tx.keyedAt / 1000)) : 0);
  let clock = $derived(`${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`);
  let held = false;

  function down(e: PointerEvent): void {
    e.preventDefault();
    if (prefs.pttMode === "toggle") {
      if (tx.keyed || tx.requested) app.pttUp();
      else void app.pttDown();
      return;
    }
    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    held = true;
    void app.pttDown();
  }
  function up(): void {
    if (prefs.pttMode === "toggle" || !held) return;
    held = false;
    app.pttUp();
  }
  let pttLabel = $derived(
    tx.keyed ? $t(prefs.pttMode === "hold" ? "tx.on_air_release" : "tx.on_air_click", { time: clock })
    : tx.requested ? $t("tx.keying")
    : app.linkLost ? $t("tx.link_lost")
    : $t(prefs.pttMode !== "hold" ? "tx.ptt_toggle" : touch.matches ? "tx.ptt_hold_touch" : "tx.ptt_hold"));
</script>

<footer class="txbar" class:compact class:on={state === "on"}>
  <div class="state {state}" aria-live="polite">{$t(`tx.state_${state}`)}</div>

  <div class="main">
    {#if app.txOther}
      <div class="notice">
        <span>{$t("tx.other_browser")}</span>
        <button class="primary" onclick={() => app.takeTx()}>{$t("tx.take")}</button>
      </div>
    {:else if !tx.connected}
      <div class="notice">
        <span class="dim">{$t("tx.not_connected")}</span>
        {#if app.reconnectable()}<button class="primary" onclick={() => app.reconnect()}>{$t("rx.reconnect")}</button>{/if}
        <button onclick={() => { prefs.view = "devices"; prefs.panelOpen = true; }}>{$t("rx.choose_device")}</button>
      </div>
    {:else if tx.needsRearm}
      <button class="big rearm" onclick={() => app.rearm()}>{$t("tx.rearm")}</button>
    {:else if !tx.prepared && tx.prepare.switching}
      <div class="notice" role="status">
        <span>{$t(tx.prepare.switching === "tx" ? "tx.preparing" : "tx.returning")}</span>
      </div>
    {:else if !tx.prepared && tx.voice}
      <button class="big rearm" disabled={!app.txControls || app.linkLost} onclick={() => app.prepareTx(true)}>{$t("tx.prepare")}</button>
    {:else}
      <div class="keys">
        <div class="grow">
          {#if tx.voice}
            <button class="big ptt" class:keyed={tx.keyed} class:pending={tx.requested && !tx.keyed}
              disabled={!tx.keyed && !tx.requested && !app.canPtt}
              onpointerdown={down} onpointerup={up} onpointercancel={up} onlostpointercapture={up}
              oncontextmenu={(e) => e.preventDefault()}>{pttLabel}</button>
          {:else}
            <TxMessage />
          {/if}
        </div>
        {#if tx.needsPrepare}
          <button class="switch" disabled={!app.txControls || tx.busy || tx.requested || app.linkLost}
            onclick={() => app.prepareTx(!tx.prepare.prepared)}>
            {$t(tx.prepare.prepared ? "tx.back_to_rx" : "tx.prepare")}
          </button>
        {/if}
      </div>
    {/if}
    {#if tx.error}<div class="error-text">{tx.error}</div>{/if}
  </div>

  {#if !compact}
    <div class="side">
      {#if tx.voice}
        <select aria-label={$t("tx.ptt_mode")} bind:value={prefs.pttMode}>
          <option value="hold">{$t("tx.ptt_mode_hold")}</option>
          <option value="toggle">{$t("tx.ptt_mode_toggle")}</option>
        </select>
        <span class="dim small">
          {#if tx.features.tx_timeout_s}{$t("tx.time_limit", { seconds: tx.features.tx_timeout_s })}{/if}
          {#if tx.latencyMs !== null}<br />{$t("tx.keyed_after", { ms: tx.latencyMs })}{/if}
          {#if tx.handTuned}<br />{$t("view.power_on_radio")}{/if}
        </span>
      {:else}
        <span class="dim small">{modeName(tx.mode)} · {$fmt.mhz(tx.freqHz, 4)} MHz</span>
      {/if}
    </div>
    <TxPower />
  {/if}
</footer>

<style>
  .txbar {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 10px 14px;
    background: var(--bg-1);
    border-top: 1px solid var(--border);
    min-width: 0;
  }
  .txbar.on {
    background: #241314;
    border-top-color: var(--danger);
  }
  .state {
    flex: none;
    display: flex;
    align-items: center;
    justify-content: center;
    width: 132px;
    min-height: 46px;
    border-radius: 10px;
    border: 2px solid var(--border-light);
    color: var(--text-dim);
    font-weight: 800;
    letter-spacing: 0.08em;
  }
  .state.ready {
    border-color: var(--ok);
    color: var(--ok);
  }
  .state.armed {
    border-color: var(--amber);
    color: var(--amber);
    background: var(--amber-dim);
  }
  .state.on {
    border-color: var(--danger);
    background: var(--danger);
    color: #1a0605;
  }
  .compact .state {
    width: 92px;
    font-size: 0.8rem;
  }
  .main {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .keys {
    display: flex;
    align-items: stretch;
    gap: 8px;
    min-width: 0;
  }
  .grow {
    flex: 1;
    min-width: 0;
  }
  .switch {
    flex: none;
    max-width: 40%;
  }
  .big {
    width: 100%;
    min-height: 58px;
    border-radius: 12px;
    font-size: 1.1rem;
    font-weight: 700;
    border: 2px solid var(--amber);
    background: var(--amber-dim);
    color: var(--amber-text);
    user-select: none;
    -webkit-user-select: none;
    -webkit-touch-callout: none;
    touch-action: none;
  }
  .big:hover:not(:disabled) {
    background: #4a360f;
  }
  .ptt.keyed,
  .ptt.keyed:hover:not(:disabled) {
    background: var(--danger);
    border-color: var(--danger);
    color: #1a0605;
  }
  .ptt.pending {
    border-style: dashed;
  }
  .rearm {
    font-size: 0.95rem;
  }
  .notice {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    gap: 10px;
    min-height: 46px;
  }
  .side {
    flex: none;
    display: flex;
    flex-direction: column;
    gap: 4px;
    width: 150px;
  }
  .small {
    font-size: 0.75rem;
  }
  @media (max-width: 1100px) {
    .side {
      display: none;
    }
    .state {
      width: 100px;
    }
  }
</style>
