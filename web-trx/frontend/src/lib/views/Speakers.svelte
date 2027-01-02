<!-- What this browser plays: volume per receiver, left/right, muting while sending. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t } from "../i18n";
  import Slider from "../components/Slider.svelte";
  import Icon from "../components/Icon.svelte";

  let receivers = $derived([app.rx[1], app.rx[2]].filter((r) => r.exists));
</script>

<div class="section">
  <h3>{$t("audio.speakers")}</h3>
  {#if !app.audioOn}
    <button class="primary" onclick={() => app.toggleAudio()}>{$t("rx.audio_start")}</button>
  {/if}
  {#each receivers as r (r.n)}
    <div class="line">
      <div class="grow">
        <Slider label={`RX ${r.n}`} value={prefs.volume[r.n]} min={0} max={200} step={5}
          text={`${prefs.volume[r.n]} %`} oninput={(v) => (prefs.volume[r.n] = v)} />
      </div>
      <button class="ghost" aria-pressed={prefs.mute[r.n]} title={$t("audio.mute")} onclick={() => (prefs.mute[r.n] = !prefs.mute[r.n])}>
        <Icon name={prefs.mute[r.n] ? "muted" : "speaker"} />
      </button>
    </div>
  {/each}
  {#if receivers.length > 1}
    <label class="check"><input type="checkbox" bind:checked={prefs.splitAudio} /> {$t("audio.split")}</label>
  {/if}
  <label class="check"><input type="checkbox" bind:checked={prefs.muteOnTx} /> {$t("audio.mute_on_tx")}</label>
  {#if app.audioOn}
    <span class="dim small">
      {#if app.rtcState === "up"}WebRTC/Opus{:else if app.rtcState === "connecting"}{$t("audio.connecting")}{:else}{$t("audio.over_websocket")}{/if}
      {#each receivers as r (r.n)}
        {@const s = app.audioStats[r.n]}
        {#if s && app.rtcState !== "up"} · RX {r.n}: {$t("audio.buffer", { ms: s.bufferedMs, underruns: s.underruns })}{/if}
      {/each}
    </span>
  {/if}
</div>

<style>
  .line {
    display: flex;
    align-items: flex-end;
    gap: 6px;
  }
  .grow {
    flex: 1;
  }
  .small {
    font-size: 0.74rem;
  }
</style>
