<!-- Frequency memories as chips; they live on the server, so every device shows the same ones. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";
  import type { Memory } from "../state/types";
  import Popover from "./Popover.svelte";

  let name = $state("");
  let editing = $state<Memory | null>(null);
  let rx = $derived(app.active);
  let open = $state(false);

  const isCurrent = (m: Memory) => Math.abs(m.freq_hz - rx.freqHz) < 1 && m.mode === rx.mode;

  function save(): void {
    const n = name.trim() || `${modeName(rx.mode)} ${$fmt.mhz(rx.freqHz, 3)}`;
    app.saveMemory(app.currentAsMemory(n.slice(0, 40)));
    name = "";
    open = false;
  }
</script>

<div class="memories">
  <span class="label">{$t("rx.memories")}</span>
  {#each app.memories as m (m.id)}
    <button class="chip" class:on={isCurrent(m)} onclick={() => app.applyMemory(m)}
      oncontextmenu={(e) => { e.preventDefault(); editing = { ...m }; }}
      title={`${$fmt.mhz(m.freq_hz)} MHz ${modeName(m.mode)}`}>{m.name}</button>
  {/each}
  <Popover title={$t("rx.memory_add")} bind:open>
    {#snippet label()}+{/snippet}
    <div class="field">
      <label for="memname">{$t("rx.memory_name")}</label>
      <input id="memname" type="text" maxlength="40" bind:value={name}
        placeholder={`${modeName(rx.mode)} ${$fmt.mhz(rx.freqHz, 3)}`} onkeydown={(e) => e.key === "Enter" && save()} />
    </div>
    <span class="dim">{$fmt.mhz(rx.freqHz)} MHz · {modeName(rx.mode)}</span>
    <button class="primary" onclick={save}>{$t("rx.memory_save")}</button>
    {#if app.memories.length}
      <span class="label">{$t("rx.memory_edit")}</span>
      <div class="chips">
        {#each app.memories as m (m.id)}<button class="chip small" onclick={() => (editing = { ...m })}>{m.name}</button>{/each}
      </div>
    {/if}
    {#if editing}
      <div class="field">
        <label for="editname">{editing.name}</label>
        <input id="editname" type="text" maxlength="40" bind:value={editing.name} />
      </div>
      <div class="chips">
        <button onclick={() => { app.saveMemory(editing!); editing = null; }}>{$t("rx.memory_rename")}</button>
        <button onclick={() => { app.saveMemory({ ...app.currentAsMemory(editing!.name), id: editing!.id }); editing = null; }}>
          {$t("rx.memory_overwrite")}
        </button>
        <button class="danger" onclick={() => { app.deleteMemory(editing!.id!); editing = null; }}>{$t("common.delete")}</button>
      </div>
    {/if}
  </Popover>
</div>

<style>
  .memories {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    padding: 5px 10px;
    border-bottom: 1px solid var(--border);
    max-height: 84px;
  }
  .memories > :global(button.chip) {
    font-size: 0.8rem;
  }
</style>
