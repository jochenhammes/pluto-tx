<!-- The receivers: which one is shown, its level, and which one the transmitter belongs to. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";

  let receivers = $derived([app.rx[1], app.rx[2]].filter((r) => r.exists));
  const pct = (db: number | null) => (db === null ? 0 : Math.max(0, Math.min(100, ((db + 120) / 120) * 100)));

  function status(n: number): string {
    const r = app.rx[n];
    if (!r.connected) return $t("rx.not_connected");
    if (app.tx.keyed && app.coupling.rx === n) return $t("tx.transmitting");
    if (r.fixedTune) return $t("rx.data_only");
    const level = r.levelDb === null ? "" : ` · ${$fmt.num(r.levelDb, 0)} dB`;
    return (r.squelchOpen ? $t("rx.signal") : $t("rx.squelch_closed")) + level;
  }
</script>

<div class="tabs" role="tablist">
  {#each receivers as r (r.n)}
    <div class="tab" class:active={prefs.activeRx === r.n} role="tab" tabindex="0" aria-selected={prefs.activeRx === r.n}
      onclick={() => (prefs.activeRx = r.n)} onkeydown={(e) => e.key === "Enter" && (prefs.activeRx = r.n)}>
      <div class="line">
        <b>RX {r.n}</b>
        <span class="mono">{$fmt.mhz(r.freqHz, 3)} {modeName(r.mode)}</span>
        {#if app.coupling.rx === r.n}<span class="tx-badge">TX</span>{/if}
      </div>
      <div class="line">
        <span class="meter"><span class="fill" class:open={r.squelchOpen} style="width: {pct(r.levelDb)}%"></span></span>
        <span class="dim status">{status(r.n)}</span>
      </div>
    </div>
  {/each}
  {#if !app.rx[2].exists}
    <button class="ghost add" disabled={!app.ready} onclick={() => app.addReceiver()}>+ {$t("rx.add")}</button>
  {/if}
  <div class="spacer"></div>
  {#if app.rx[2].exists}
    {#if app.coupling.rx !== prefs.activeRx}
      <button class="small" disabled={!app.txControls || app.tx.busy} onclick={() => app.txHere(prefs.activeRx)}>{$t("tx.tx_here")}</button>
    {/if}
    <div class="seg">
      <button class:on={!prefs.stacked} onclick={() => (prefs.stacked = false)}>{$t("rx.tabs")}</button>
      <button class:on={prefs.stacked} onclick={() => (prefs.stacked = true)}>{$t("rx.stacked")}</button>
    </div>
  {/if}
</div>

<style>
  .tabs {
    display: flex;
    align-items: stretch;
    gap: 0;
    border-bottom: 1px solid var(--border);
    background: var(--bg-1);
    min-height: 52px;
    overflow-x: auto;
  }
  .tab {
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 3px;
    padding: 5px 14px;
    border-right: 1px solid var(--border);
    border-bottom: 2px solid transparent;
    cursor: pointer;
    white-space: nowrap;
  }
  .tab.active {
    border-bottom-color: var(--accent);
    background: var(--bg-0);
  }
  b {
    color: var(--accent);
  }
  .line {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 0.85rem;
  }
  .status {
    font-size: 0.72rem;
  }
  .tx-badge {
    color: var(--amber);
    border: 1px solid var(--amber);
    border-radius: 5px;
    padding: 0 4px;
    font-size: 0.68rem;
    font-weight: 700;
  }
  .meter {
    width: 70px;
    height: 5px;
    border-radius: 3px;
    background: var(--bg-3);
    overflow: hidden;
  }
  .fill {
    display: block;
    height: 100%;
    background: var(--text-dim);
    transition: width 0.15s;
  }
  .fill.open {
    background: var(--ok);
  }
  .add {
    align-self: center;
  }
  .spacer {
    flex: 1;
  }
  .tabs > :global(button.small) {
    align-self: center;
    margin-right: 8px;
  }
  .seg {
    align-self: center;
    display: flex;
    margin-right: 10px;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 2px;
    gap: 2px;
  }
  .seg button {
    border-color: transparent;
    background: transparent;
    font-size: 0.8rem;
    min-height: 28px;
  }
  .seg button.on {
    background: var(--bg-3);
  }
</style>
