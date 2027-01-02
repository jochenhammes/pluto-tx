<!-- D-STAR and C4FM receive: who is calling, the calls heard so far and the frequency error to apply. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";

  let rx = $derived(app.active);
  let call = $derived(rx.dvCalls.find((c) => c.mode === rx.mode) ?? null);
  // positive offset: the signal appears above the tuned frequency, the receiver tunes low
  let corrected = $derived(call === null ? 0 : Math.round((rx.ppm - (call.offset_hz / rx.freqHz) * 1e6) * 10) / 10);
  let messages = $derived(rx.dvMessages.filter((m) => m.mode === rx.mode).reverse());
  const repeater = (name: string | undefined) => (name && name !== "DIRECT" ? name : "");
</script>

<div class="section">
  {#if call}
    <div class="current">
      {#if call.from}
        <div class="call mono">{call.from}{call.to ? ` → ${call.to}` : ""}</div>
      {/if}
      <div class="dim">
        {#if repeater(call.rpt1)}<span>via {call.rpt1} / {call.rpt2}</span>{/if}
        {#if call.via}<span>via {call.via}</span>{/if}
        {#if call.dgid}<span>DG-ID {call.dgid}</span>{/if}
        {#if call.kind && call.kind !== "DN"}<span class="warn-text">{$t("rx.c4fm_not_decoded", { kind: call.kind })}</span>{/if}
      </div>
      {#if call.text}<div>{call.text}</div>{/if}
    </div>
    <div class="row">
      <span class="dim">{$t("rx.dmr_offset", { hz: $fmt.num(call.offset_hz, 0) })}</span>
      {#if Math.abs(call.offset_hz) >= 300}
        <button class="small" onclick={() => app.setRxGain(rx.n, "freq_correction_ppm", corrected)}>
          {$t("rx.dmr_apply_ppm", { ppm: $fmt.num(corrected, 1) })}
        </button>
      {/if}
    </div>
  {:else}
    <span class="dim">{$t("rx.dv_quiet")}</span>
  {/if}
  {#if messages.length}
    <div class="log">
      {#each messages as m, i (i)}
        <div class="entry">
          <span class="dim mono">{$fmt.utc(m.utc)}</span>
          <span class="dim">{m.info}</span>
          <span>{m.text}</span>
          {#if m.lat !== undefined}<span class="mono dim">{m.lat.toFixed(5)}, {m.lon?.toFixed(5)}</span>{/if}
        </div>
      {/each}
    </div>
    <button class="small" onclick={() => app.client.request("dv_clear", { rx: rx.n })}>{$t("common.clear")}</button>
  {/if}
  <span class="dim small">{$t("rx.dv_experimental")}</span>
</div>

<style>
  .current {
    border: 1px solid var(--ok);
    border-radius: var(--radius);
    padding: 6px 10px;
  }
  .current span {
    margin-right: 8px;
  }
  .call {
    font-size: 1.1rem;
  }
  .log {
    max-height: 220px;
    overflow: auto;
    font-size: 0.82rem;
  }
  .entry {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding: 2px 0;
    border-bottom: 1px solid var(--border);
  }
  .small {
    font-size: 0.74rem;
  }
</style>
