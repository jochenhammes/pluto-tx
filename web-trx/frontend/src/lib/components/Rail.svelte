<!-- The left rail: which kind of modes the right panel shows, plus log, devices and settings. -->
<script lang="ts">
  import { prefs, type View } from "../state/prefs.svelte";
  import { t } from "../i18n";
  import Icon from "./Icon.svelte";

  const top: View[] = ["voice", "text", "slots", "map", "rec"];
  const bottom: View[] = ["log", "devices", "settings"];

  function select(view: View): void {
    // the same button again folds the panel away (tablet)
    prefs.panelOpen = prefs.view === view ? !prefs.panelOpen : true;
    prefs.view = view;
  }
</script>

<nav class="rail">
  {#each top as view}
    <button class:on={prefs.view === view && prefs.panelOpen} onclick={() => select(view)}>
      <Icon name={view} size={22} /><span>{$t(`view.${view}`)}</span>
    </button>
  {/each}
  <div class="spacer"></div>
  {#each bottom as view}
    <button class:on={prefs.view === view && prefs.panelOpen} onclick={() => select(view)}>
      <Icon name={view} size={22} /><span>{$t(`view.${view}`)}</span>
    </button>
  {/each}
</nav>

<style>
  .rail {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 8px 5px;
    width: 78px;
    background: var(--bg-1);
    border-right: 1px solid var(--border);
    overflow-y: auto;
  }
  button {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 4px;
    min-height: 54px;
    padding: 4px 0;
    background: transparent;
    border-color: transparent;
    color: var(--text-dim);
    font-size: 0.7rem;
  }
  button.on {
    color: var(--text);
    border-color: var(--accent);
    background: var(--accent-dim);
  }
  .spacer {
    flex: 1;
  }
  @media (max-height: 700px) {
    button {
      min-height: 44px;
    }
  }
</style>
