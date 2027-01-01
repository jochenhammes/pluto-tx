<!-- What was sent (the server's TX log) and what the server said lately. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";

  let tab = $state<"tx" | "events">("tx");
  $effect(() => {
    void app.refreshTxLog();
  });
  function details(params: Record<string, unknown>): string {
    return Object.entries(params).filter(([, v]) => v !== "" && v !== null && v !== false).map(([k, v]) => `${k}=${String(v)}`).join(" ");
  }
</script>

<div class="section">
  <h2>{$t("view.log")}</h2>
  <div class="chips">
    <button class="chip" class:on={tab === "tx"} onclick={() => (tab = "tx")}>{$t("log.tx")}</button>
    <button class="chip" class:on={tab === "events"} onclick={() => (tab = "events")}>{$t("log.events")}</button>
  </div>
  {#if tab === "tx"}
    <div class="list">
      {#each app.txLog as e (e.id)}
        <div class="entry">
          <div class="mono">
            {$fmt.utcDate(e.started_at)} <b>{modeName(e.mode)}</b> {e.freq_hz ? $fmt.mhz(e.freq_hz, 4) : "—"} MHz
            <span class="dim">{e.ended_at === null ? $t("log.running") : `${$fmt.num(e.ended_at - e.started_at, 1)} s`}</span>
          </div>
          {#if details(e.params)}<div class="dim small">{details(e.params)}</div>{/if}
        </div>
      {:else}
        <span class="dim">{$t("log.none")}</span>
      {/each}
    </div>
  {:else}
    <div class="list mono small">
      {#each app.events as e, i (i)}<div class="entry">{e}</div>{/each}
    </div>
  {/if}
</div>

<style>
  .list {
    font-size: 0.82rem;
    overflow-wrap: anywhere;
  }
  .entry {
    padding: 3px 0;
    border-bottom: 1px solid var(--border);
  }
  .small {
    font-size: 0.72rem;
  }
</style>
