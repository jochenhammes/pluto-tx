<!-- iPhone (UX concept section 4): one column -- talking and listening, memories and recordings. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";
  import FreqDisplay from "./FreqDisplay.svelte";
  import Toolbar from "./Toolbar.svelte";
  import SpectrumView from "./SpectrumView.svelte";
  import RadioView from "./RadioView.svelte";
  import MemoryBar from "./MemoryBar.svelte";
  import TxBar from "./TxBar.svelte";
  import TxPower from "./TxPower.svelte";
  import Coupling from "./Coupling.svelte";
  import SidePanel from "../views/SidePanel.svelte";
  import ModeButtons from "../views/ModeButtons.svelte";
  import DvHint from "../views/DvHint.svelte";
  import Icon from "./Icon.svelte";

  type Tab = "talk" | "listen" | "memories" | "rec" | "more";
  let tab = $state<Tab>("talk");
  let sheet = $state(false);
  const tabs: [Tab, string][] = [["talk", "voice"], ["listen", "speaker"], ["memories", "log"], ["rec", "rec"], ["more", "settings"]];
  let rx = $derived(app.active);
  let linkClass = $derived(!app.wsConnected || app.linkLost ? "bad" : app.level === "full" ? "ok" : "warn");

  $effect(() => {
    app.visible = tab === "talk" || tab === "listen" ? [rx.n] : [];
  });
  let levelPct = $derived(rx.levelDb === null ? 0 : Math.max(0, Math.min(100, ((rx.levelDb + 120) / 120) * 100)));
</script>

<div class="phone">
  <header>
    <div class="freqs">
      <div class="rxline">
        <FreqDisplay value={rx.freqHz} onCommit={(hz) => app.tuneRx(rx.n, hz)} disabled={rx.fixedTune && rx.connected} />
        <span class="dim">{modeName(rx.mode)}</span>
      </div>
      <div class="txline">
        <span class="tx">TX</span> <span class="mono">{$fmt.mhz(app.tx.freqHz, 4)}</span>
        <span class="dim"><span class="dot {linkClass}"></span> {app.rttMs === null ? "—" : `${app.rttMs} ms`}
          {app.level === "full" ? "" : $t(`settings.level_${app.level}`)}</span>
      </div>
    </div>
    <button class="estop" disabled={!app.wsConnected} onclick={() => app.estop()}>{$t("tx.estop")}</button>
  </header>

  <div class="content">
    {#if tab === "talk" || tab === "listen"}
      {#if !rx.handTuned}
        <div class="level">
          <span class="meter"><span class:open={rx.squelchOpen} style="width: {levelPct}%"></span></span>
          <span class="mono dim">{rx.levelDb === null ? "—" : `${$fmt.num(rx.levelDb, 0)} dB`}</span>
        </div>
      {/if}
      {#if tab === "talk"}<DvHint />{/if}
      {#if tab === "listen"}<Toolbar n={rx.n} />{/if}
      <div class="fall" class:tall={tab === "listen" && !rx.handTuned}>
        {#if rx.handTuned}<RadioView n={rx.n} />{:else}<SpectrumView n={rx.n} />{/if}
      </div>
      <MemoryBar />
      {#if tab === "talk"}
        <div class="controls">
          <button class="chip" class:on={app.audioOn} onclick={() => app.toggleAudio()}>
            <Icon name={app.audioOn ? "speaker" : "muted"} size={16} /> {app.audioOn ? $t("rx.audio_on") : $t("rx.audio_start")}
          </button>
          <Coupling />
          <button class="chip" onclick={() => (sheet = true)}>{$t("view.options")}</button>
        </div>
        <ModeButtons view="voice" />
      {:else}
        <SidePanel view="voice" />
      {/if}
    {:else if tab === "memories"}
      <div class="memlist">
        {#each app.memories as m (m.id)}
          <button class:on={Math.abs(m.freq_hz - rx.freqHz) < 1 && m.mode === rx.mode} onclick={() => { app.applyMemory(m); tab = "talk"; }}>
            <b>{m.name}</b><span class="dim mono">{$fmt.mhz(m.freq_hz, 4)} {modeName(m.mode)}</span>
          </button>
        {:else}
          <span class="dim">{$t("rx.no_memories")}</span>
        {/each}
      </div>
      <MemoryBar />
    {:else if tab === "rec"}
      <SidePanel view="rec" />
    {:else}
      <SidePanel view="devices" />
      <SidePanel view="settings" />
    {/if}
  </div>

  {#if tab === "talk" || tab === "listen"}<TxBar compact />{/if}

  <nav>
    {#each tabs as [id, icon]}
      <button class:on={tab === id} onclick={() => (tab = id)}><Icon name={icon} size={22} /><span>{$t(`view.tab_${id}`)}</span></button>
    {/each}
  </nav>

  {#if sheet}
    <div class="sheet" role="dialog" aria-label={$t("view.options")}>
      <div class="sheet-head">
        <b>{$t("view.options")}</b>
        <button class="ghost" onclick={() => (sheet = false)} aria-label={$t("common.close")}><Icon name="close" /></button>
      </div>
      <div class="sheet-body">{#if app.tx.connected}<div class="power-row"><TxPower /></div>{/if}<SidePanel view={prefs.view === "text" || prefs.view === "slots" || prefs.view === "map" ? prefs.view : "voice"} />
      </div>
    </div>
  {/if}
</div>

<style>
  .content > :global(.hint) {
    margin: 0 10px;
  }
  .power-row {
    padding: 10px 16px 0;
  }
  .phone {
    display: flex;
    flex-direction: column;
    height: 100dvh;
    padding-top: env(safe-area-inset-top);
    padding-bottom: env(safe-area-inset-bottom);
    background: var(--bg-0);
  }
  header {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 6px 10px;
    background: var(--bg-1);
    border-bottom: 1px solid var(--border);
  }
  .freqs {
    flex: 1;
    min-width: 0;
  }
  .rxline {
    display: flex;
    align-items: baseline;
    gap: 8px;
  }
  .txline {
    display: flex;
    gap: 8px;
    font-size: 0.78rem;
  }
  .tx {
    color: var(--amber);
    font-weight: 700;
  }
  .dot {
    display: inline-block;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--text-dim);
  }
  .dot.ok {
    background: var(--ok);
  }
  .dot.warn {
    background: var(--amber);
  }
  .dot.bad {
    background: var(--danger);
  }
  .estop {
    min-height: 44px;
    border: 2px solid var(--danger);
    background: var(--danger-dim);
    font-weight: 750;
  }
  .content {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .level {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 10px 0;
  }
  .meter {
    flex: 1;
    height: 8px;
    background: var(--bg-3);
    border-radius: 4px;
    overflow: hidden;
  }
  .meter span {
    display: block;
    height: 100%;
    background: var(--text-dim);
  }
  .meter span.open {
    background: var(--ok);
  }
  .fall {
    display: flex;
    flex: 1 0 210px;
    min-height: 210px;
  }
  .fall.tall {
    flex: none;
    height: 320px;
  }
  .controls {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding: 0 10px;
  }
  .content > :global(.modes) {
    padding: 0 10px 10px;
  }
  .memlist {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 10px;
  }
  .memlist button {
    display: flex;
    justify-content: space-between;
    align-items: center;
    min-height: 52px;
  }
  nav {
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    background: var(--bg-1);
    border-top: 1px solid var(--border);
  }
  nav button {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    min-height: 52px;
    border: none;
    border-radius: 0;
    background: transparent;
    color: var(--text-dim);
    font-size: 0.68rem;
  }
  nav button.on {
    color: var(--accent);
  }
  .sheet {
    position: fixed;
    inset: 12% 0 0 0;
    z-index: 50;
    display: flex;
    flex-direction: column;
    background: var(--bg-1);
    border-top: 1px solid var(--accent);
    border-radius: 16px 16px 0 0;
    box-shadow: 0 -10px 30px rgb(0 0 0 / 0.6);
  }
  .sheet-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 8px 14px;
    border-bottom: 1px solid var(--border);
  }
  .sheet-body {
    overflow-y: auto;
    padding-bottom: env(safe-area-inset-bottom);
  }
</style>
