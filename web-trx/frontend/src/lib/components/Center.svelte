<!-- The middle of the cockpit: receiver tabs, memories, band plan, waterfall -- or the map. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs } from "../state/prefs.svelte";
  import { t } from "../i18n";
  import { modeName, VIEW_MODES } from "../labels";
  import RxTabs from "./RxTabs.svelte";
  import Toolbar from "./Toolbar.svelte";
  import MemoryBar from "./MemoryBar.svelte";
  import SpectrumView from "./SpectrumView.svelte";
  import RadioView from "./RadioView.svelte";
  import TrafficCenter from "../views/TrafficCenter.svelte";
  import Ft8Map from "../views/Ft8Map.svelte";

  let rx = $derived(app.active);
  let traffic = $derived(prefs.view === "map" && VIEW_MODES.map.includes(rx.mode));
  let bigMap = $derived(app.bigMap && rx.mode === "ft8" && !traffic);
  let shown = $derived(prefs.stacked && app.rx[2].exists ? [1, 2] : [rx.n]);

  $effect(() => {
    app.visible = traffic || bigMap ? [] : shown;
  });
</script>

<main class="center">
  <RxTabs />
  {#if !traffic && !bigMap && shown.length === 1}<Toolbar n={rx.n} />{/if}
  <MemoryBar />
  {#if traffic}
    <TrafficCenter n={rx.n} />
  {:else if bigMap}
    <div class="bigmap">
      <Ft8Map />
      <button class="small close" onclick={() => (app.bigMap = false)}>{$t("common.close")}</button>
    </div>
  {:else}
    {#each shown as n (n)}
      {#if shown.length > 1}
        <div class="rx-head"><b>RX {n}</b> <span class="dim">{modeName(app.rx[n].mode)}</span></div>
        <Toolbar {n} />
      {/if}
      {#if app.rx[n].handTuned}<RadioView {n} />{:else}<SpectrumView {n} />{/if}
    {/each}
  {/if}
</main>

<style>
  .center {
    display: flex;
    flex-direction: column;
    flex: 1;
    min-width: 0;
    min-height: 0;
  }
  .bigmap {
    position: relative;
    flex: 1;
    min-height: 0;
  }
  .close {
    position: absolute;
    left: 10px;
    top: 10px;
  }
  .rx-head {
    padding: 3px 10px;
    font-size: 0.8rem;
    border-top: 1px solid var(--border);
    background: var(--bg-1);
  }
  b {
    color: var(--accent);
  }
</style>
