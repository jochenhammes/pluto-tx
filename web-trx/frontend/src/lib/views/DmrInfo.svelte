<!-- DMR receive: who is calling on which slot, calls, names and texts, and the frequency error to apply. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";

  let rx = $derived(app.active);
  let offset = $derived(rx.dmrSlots.length ? rx.dmrSlots[0].offset_hz : null);
  // positive offset: the signal appears above the tuned frequency, the receiver tunes low
  let corrected = $derived(offset === null ? 0 : Math.round((rx.ppm - (offset / rx.freqHz) * 1e6) * 10) / 10);
  let messages = $derived([...rx.dmrMessages].reverse());
</script>

<div class="section">
  {#each rx.dmrSlots as s (s.slot)}
    <div class="slot" class:voice={s.from !== undefined}>
      <div>
        <b>{s.slot ? `TS${s.slot}` : $t("rx.dmr_direct")}</b>
        {#if s.color_code >= 0}<span class="dim">CC {s.color_code}</span>{/if}
        {#if s.repeater}<span class="warn-text">{$t("rx.dmr_repeater")}</span>{/if}
      </div>
      {#if s.from !== undefined}
        <div class="call mono">{s.from} → {s.group ? "TG " : ""}{s.to}</div>
        {#if s.encrypted}<span class="warn-text">{$t("rx.dmr_encrypted")}</span>{/if}
      {/if}
    </div>
  {:else}
    <span class="dim">{$t("rx.dmr_quiet")}</span>
  {/each}
  {#if offset !== null}
    <div class="row">
      <span class="dim">{$t("rx.dmr_offset", { hz: $fmt.num(offset, 0) })}</span>
      {#if Math.abs(offset) >= 300}
        <button class="small" onclick={() => app.setRxGain(rx.n, "freq_correction_ppm", corrected)}>
          {$t("rx.dmr_apply_ppm", { ppm: $fmt.num(corrected, 1) })}
        </button>
      {/if}
    </div>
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
    <button class="small" onclick={() => app.client.request("dmr_clear", { rx: rx.n })}>{$t("common.clear")}</button>
  {/if}
  <span class="dim small">{$t("rx.dmr_experimental")}</span>
</div>

<style>
  .slot {
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 6px 10px;
  }
  .slot.voice {
    border-color: var(--ok);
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
