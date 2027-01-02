<!-- "TX folgt RX 1 / Ablage": how the transmitter's frequency follows a receiver (UX concept section 8). -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt, lang } from "../i18n";
  import { parseFrequency } from "../format";
  import { defaultRepeaterOffsetHz } from "../bandplan";
  import Popover from "./Popover.svelte";

  let rx = $derived(app.rx[app.coupling.rx] ?? app.rx[1]);
  let offsetMhz = $derived(app.coupling.offset_hz / 1e6);
  // the server does not follow into receive-only frequencies (session.py NO_COUPLING_RX_MODES)
  let paused = $derived(["adsb", "adsl", "wfm", "meshcore"].includes(rx.mode) && app.tx.mode !== "meshcore");
  // a radio's noted frequency and an SDR's tuning are different things: the server does not couple them
  let mixed = $derived(rx.connected && app.tx.connected && rx.handTuned !== app.tx.handTuned);
  let summary = $derived(!app.coupling.coupled ? $t("tx.free")
    : mixed ? $t("view.radio_coupling_short")
    : paused ? $t("tx.coupling_paused")
    : Math.abs(app.coupling.offset_hz) < 1 ? $t("tx.simplex")
    : $t("tx.offset_short", { offset: signed(offsetMhz) }));

  function signed(mhz: number): string {
    const text = $fmt.num(Math.abs(mhz), Number.isInteger(Math.round(mhz * 1e4) / 10) ? 1 : 4);
    return `${mhz < 0 ? "−" : "+"}${text}`;
  }

  /** The usual repeater offset of this part of the band (IARU region 1 / DL), if it has one. */
  let suggestion = $derived(defaultRepeaterOffsetHz(rx.freqHz) || null);

  function setOffset(text: string): void {
    const t2 = text.trim().replace("−", "-");
    const sign = t2.startsWith("-") ? -1 : 1;
    const body = t2.replace(/^[+-]/, "");
    const hz = /^0*([.,]0*)?$/.test(body) ? 0 : parseFrequency(body.includes(",") || body.includes(".") ? body : `${body},0`);
    if (hz !== null) app.couple({ offset_hz: sign * hz, coupled: true });
  }

  // "Listen on the input": the receiver goes to the transmit frequency while the button is held. The coupling is
  // suspended meanwhile, or the transmitter would move with it.
  let listening = $state<{ freq: number; offset: number } | null>(null);
  function listenDown(): void {
    if (listening || !app.coupling.coupled || Math.abs(app.coupling.offset_hz) < 1 || app.tx.busy) return;
    listening = { freq: rx.freqHz, offset: app.coupling.offset_hz };
    app.couple({ coupled: false });
    app.tuneRx(rx.n, listening.freq + listening.offset);
  }
  function listenUp(): void {
    if (!listening) return;
    const was = listening;
    listening = null;
    app.tuneRx(rx.n, was.freq);
    app.couple({ coupled: true, offset_hz: was.offset });
  }
</script>

<svelte:window onpointerup={listenUp} onpointercancel={listenUp} onblur={listenUp} />

<Popover title={$t("tx.coupling")} cls="coupling">
  {#snippet label()}
    <span class="two">
      <span>{app.coupling.coupled ? $t("tx.follows", { rx: app.coupling.rx }) : $t("tx.independent")}</span>
      <span class="dim">{summary}</span>
    </span>
  {/snippet}
  <label class="check">
    <input type="checkbox" checked={app.coupling.coupled} disabled={!app.txControls}
      onchange={(e) => app.couple({ coupled: e.currentTarget.checked })} />
    {$t("tx.follows", { rx: app.coupling.rx })}
  </label>
  {#if mixed}<span class="dim">{$t("view.radio_coupling")}</span>{/if}
  <div class="field">
    <label for="offset">{$t("tx.offset_mhz")}</label>
    <input id="offset" type="text" inputmode="decimal" disabled={!app.txControls || !app.coupling.coupled}
      value={app.coupling.offset_hz === 0 ? "0" : signed(offsetMhz)} onchange={(e) => setOffset(e.currentTarget.value)}
      lang={$lang} />
  </div>
  <div class="chips">
    <button class="chip" disabled={!app.txControls} onclick={() => app.couple({ offset_hz: 0, coupled: true })}>{$t("tx.simplex")}</button>
    {#if suggestion !== null}
      <button class="chip" disabled={!app.txControls} onclick={() => app.couple({ offset_hz: suggestion!, coupled: true })}>
        {signed(suggestion / 1e6)} MHz
      </button>
    {/if}
  </div>
  <button disabled={!app.coupling.coupled || Math.abs(app.coupling.offset_hz) < 1 || app.tx.busy || !app.txControls || rx.handTuned}
    onpointerdown={listenDown} class:on={listening !== null}>{$t("tx.listen_input")}</button>
  {#if app.rx[2].exists}
    <div class="chips">
      {#each [1, 2] as n}
        <button class="chip" class:on={app.coupling.rx === n} disabled={!app.txControls || app.tx.busy}
          onclick={() => app.txHere(n)}>RX {n}</button>
      {/each}
    </div>
  {/if}
</Popover>

<style>
  .two {
    display: flex;
    flex-direction: column;
    font-size: 0.8rem;
    line-height: 1.25;
    text-align: center;
  }
  :global(button.coupling) {
    background: var(--bg-1);
    white-space: nowrap;
  }
</style>
