<!-- Header of the cockpit: RX and TX frequency and their coupling, devices, station, link, E-STOP. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";
  import FreqDisplay from "./FreqDisplay.svelte";
  import Coupling from "./Coupling.svelte";
  import TuneButtons from "./TuneButtons.svelte";
  import { touch } from "../media.svelte";

  let rx = $derived(app.active);
  let txLocked = $derived(!app.txControls || app.tx.keyed || (app.tx.mode === "meshcore" && app.tx.connected));

  const deviceName = (types: [string, string][], type: string) => (types.find(([v]) => v === type)?.[1] ?? type).split(" (")[0];

  // One chip per device with what it does.
  let devices = $derived.by(() => {
    const out: { name: string; roles: string[] }[] = [];
    const add = (name: string, role: string) => {
      const d = out.find((x) => x.name === name);
      if (d) d.roles.push(role);
      else out.push({ name, roles: [role] });
    };
    if (app.rx[1].connected) add(deviceName(app.rx[1].deviceTypes, app.rx[1].deviceType), "RX 1");
    if (app.tx.connected) add(deviceName(app.tx.deviceTypes, app.tx.deviceType), "TX");
    if (app.rx[2].exists && app.rx[2].connected) add(deviceName(app.rx[2].deviceTypes, app.rx[2].deviceType), "RX 2");
    return out;
  });
  let linkClass = $derived(!app.wsConnected || app.linkLost ? "bad" : app.level === "full" ? "ok" : "warn");
</script>

<header class="topbar">
  <h1>pluto-tx</h1>

  <div class="freq-block">
    <div class="freq-label rx-label">RX {rx.n} <span class="dim">{modeName(rx.mode)}{rx.handTuned ? ` · ${$t("view.on_radio")}` : ""}</span></div>
    <FreqDisplay value={rx.freqHz} onCommit={(hz) => app.tuneRx(rx.n, hz)} disabled={rx.fixedTune && rx.connected}
      hint={rx.fixedTune && rx.connected ? $t("rx.fixed_tune") : ""} />
  </div>
  {#if touch.matches && !rx.handTuned}<div class="tune-slot"><TuneButtons n={rx.n} /></div>{/if}

  <Coupling />

  <div class="freq-block">
    <div class="freq-label tx-label">TX <span class="dim">{modeName(app.tx.mode)}{app.tx.handTuned ? ` · ${$t("view.on_radio")}` : ""}</span></div>
    <FreqDisplay value={app.tx.freqHz} onCommit={(hz) => app.tuneTx(hz)} disabled={txLocked} />
  </div>

  <div class="spacer"></div>

  <div class="right">
    {#each devices as d (d.name)}
      <button class="chip device" onclick={() => (prefs.view = "devices")}>
        <span class="dot ok"></span>{d.name} <span class="dim">· {d.roles.join(" + ")}</span>
      </button>
    {:else}
      <button class="chip device" onclick={() => (prefs.view = "devices")}><span class="dot"></span>{$t("rx.no_device")}</button>
    {/each}
    <button class="ghost link" title={app.wsConnected ? $t("app.connected", { backend: app.backend }) : $t("app.disconnected")} onclick={() => (prefs.view = "settings")}>
      <span class="dot {linkClass}"></span>
      <span class="mono">{!app.wsConnected ? $t("app.disconnected") : app.rttMs !== null ? `${app.rttMs} ms` : "—"}</span>
      {#if app.level !== "full"}<span class="dim">{$t(`settings.level_${app.level}`)}</span>{/if}
    </button>
    <button class="ghost station mono" title={$t("settings.station")} onclick={() => (prefs.view = "settings")}>
      {app.station.call || "—"} · {app.station.locator || "—"}
    </button>
  </div>

  <button class="estop" onclick={() => app.estop()} disabled={!app.wsConnected}>
    {$t("tx.estop")} <span class="key">Esc</span>
  </button>
</header>

<style>
  .topbar {
    display: flex;
    align-items: center;
    gap: 22px;
    padding: 8px 14px;
    background: var(--bg-1);
    border-bottom: 1px solid var(--border);
    min-width: 0;
  }
  h1 {
    font-size: 1.15rem;
    white-space: nowrap;
  }
  .tune-slot {
    margin-left: -4px; /* belongs to the RX frequency, not to the coupling */
  }
  .freq-label {
    font-size: 0.72rem;
    font-weight: 700;
  }
  .rx-label {
    color: var(--accent);
  }
  .tx-label {
    color: var(--amber);
  }
  .spacer {
    flex: 1;
  }
  .right {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    align-items: center;
    gap: 8px;
    min-width: 0;
    overflow: hidden;
    max-height: 76px;
  }
  .device {
    display: flex;
    align-items: center;
    gap: 7px;
    font-size: 0.82rem;
  }
  .link {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 0.8rem;
  }
  .station {
    font-size: 0.82rem;
    white-space: nowrap;
  }
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--text-dim);
    flex: none;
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
    flex: none;
    min-height: 40px;
    padding: 6px 18px;
    font-weight: 750;
    letter-spacing: 0.03em;
    border: 2px solid var(--danger);
    background: var(--danger-dim);
    color: #ffd9d6;
  }
  .key {
    font-weight: 500;
    font-size: 0.75rem;
    opacity: 0.8;
    margin-left: 4px;
  }
  @media (pointer: coarse) {
    .key {
      display: none;
    }
  }
  @media (max-width: 1200px) {
    .topbar {
      gap: 12px;
    }
    h1,
    .station {
      display: none;
    }
  }
</style>
