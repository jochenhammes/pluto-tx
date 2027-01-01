<!-- Recording per receiver and the clips on the server (UX concept section 8). -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";
  import Icon from "../components/Icon.svelte";
  import type { RecordMode } from "../state/types";

  let receivers = $derived([app.rx[1], app.rx[2]].filter((r) => r.exists));
  const modes: RecordMode[] = ["off", "manual", "squelch"];
  let playing = $state<string | null>(null);
</script>

<div class="section">
  <h2>{$t("view.rec")}</h2>
  {#if !app.recordingAvailable}
    <span class="warn-text">{$t("rec.unavailable")}</span>
  {:else}
    {#each receivers as r (r.n)}
      <div class="line">
        <b>RX {r.n}</b>
        <div class="chips">
          {#each modes as m}
            <button class="chip" class:on={app.record[r.n] === m} class:rec={m !== "off" && app.record[r.n] === m}
              disabled={!app.ready} onclick={() => app.setRecord(r.n, m)}>{$t(`rec.mode_${m}`)}</button>
          {/each}
        </div>
      </div>
    {/each}
    <span class="dim small">{$t("rec.hint")}</span>
  {/if}
</div>
<div class="section">
  {#each app.clips as c (c.file)}
    <div class="clip">
      <button class="ghost" title={$t("rec.play")} onclick={() => (playing = playing === c.file ? null : c.file)}><Icon name="play" /></button>
      <div class="meta">
        <span class="mono">{$fmt.utcDate(c.start)} · {c.duration_s !== undefined ? `${$fmt.num(c.duration_s, 0)} s` : ""}</span>
        <span class="dim">
          {c.freq_hz ? `${$fmt.mhz(c.freq_hz, 3)} MHz` : ""} {c.mode ? modeName(c.mode) : ""} {c.call ?? ""}{c.rx === 2 ? " · RX 2" : ""}
        </span>
      </div>
      <a class="icon" href={`/clips/${encodeURIComponent(c.file)}`} download={c.file} title={$t("rec.download")}><Icon name="download" /></a>
      <button class="ghost" title={$t("common.delete")} onclick={() => app.deleteClip(c.file)}><Icon name="trash" /></button>
      {#if playing === c.file}
        <audio class="player" controls autoplay src={`/clips/${encodeURIComponent(c.file)}`}></audio>
      {/if}
    </div>
  {:else}
    <span class="dim">{$t("rec.none")}</span>
  {/each}
</div>

<style>
  .line {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .rec {
    border-color: var(--danger) !important;
    background: var(--danger-dim) !important;
  }
  .clip {
    display: grid;
    grid-template-columns: auto 1fr auto auto;
    align-items: center;
    gap: 6px;
    padding: 4px 0;
    border-bottom: 1px solid var(--border);
  }
  .meta {
    display: flex;
    flex-direction: column;
    min-width: 0;
    font-size: 0.82rem;
  }
  .icon {
    color: var(--text-dim);
    padding: 8px;
  }
  .player {
    grid-column: 1 / -1;
    width: 100%;
  }
  .small {
    font-size: 0.75rem;
  }
</style>
