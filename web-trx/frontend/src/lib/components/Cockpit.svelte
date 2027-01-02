<!-- Desktop and tablet (UX concept sections 3 and 4): header, rail, receivers with waterfall, side panel, TX bar. -->
<script lang="ts">
  import { prefs } from "../state/prefs.svelte";
  import { portrait } from "../media.svelte";
  import TopBar from "./TopBar.svelte";
  import Rail from "./Rail.svelte";
  import Center from "./Center.svelte";
  import TxBar from "./TxBar.svelte";
  import SidePanel from "../views/SidePanel.svelte";
</script>

<div class="cockpit">
  <TopBar />
  <div class="body" class:portrait={portrait.matches}>
    <Rail />
    <div class="work">
      <Center />
      {#if prefs.panelOpen}
        <aside class="panel-side" class:wide={prefs.view === "text" || prefs.view === "slots"}>
          <SidePanel />
        </aside>
      {/if}
    </div>
  </div>
  <TxBar />
</div>

<style>
  .cockpit {
    display: grid;
    grid-template-rows: auto minmax(0, 1fr) auto;
    height: 100dvh;
  }
  .body {
    display: flex;
    min-height: 0;
  }
  .work {
    display: flex;
    flex: 1;
    min-width: 0;
    min-height: 0;
  }
  .panel-side {
    width: 340px;
    flex: none;
    overflow-y: auto;
    background: var(--bg-1);
    border-left: 1px solid var(--border);
  }
  .panel-side.wide {
    width: 400px;
  }
  @media (min-width: 1600px) {
    .panel-side {
      width: 380px;
    }
    .panel-side.wide {
      width: 480px;
    }
  }
  .portrait .work {
    flex-direction: column;
  }
  .portrait .panel-side,
  .portrait .panel-side.wide {
    width: auto;
    height: 40%;
    border-left: none;
    border-top: 1px solid var(--border);
  }
</style>
