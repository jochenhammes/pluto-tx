<script context="module" lang="ts">
  export type MeshcoreMessage = {
    direction: "rx" | "tx"; time_ms: number; kind: string; channel: string; sender: string; text: string; verified: boolean;
  };
  export type MeshcoreChannel = { name: string; hash: number };
</script>

<script lang="ts">
  import { fmt, t } from "./i18n";

  // MeshCore messages, heard and sent, and what belongs to reading them: the channel keys and the options. A saved
  // key never comes back from the server: the list shows names only, and the field empties after saving.
  export let messages: MeshcoreMessage[] = [];
  export let channels: MeshcoreChannel[] = [];
  export let decryptDm = false;
  export let showUnverified = false;
  export let publicKey = "";
  export let onSaveChannel: (name: string, secret: string) => void = () => {};
  export let onDeleteChannel: (name: string) => void = () => {};
  export let onOptions: (options: { decrypt_dm?: boolean; show_unverified?: boolean }) => void = () => {};

  let channelName = "";
  let channelSecret = "";
  let managing = false;

  function save(): void {
    onSaveChannel(channelName, channelSecret);
    channelName = "";
    channelSecret = "";
  }
</script>

<div class="mc-messages">
  <div class="head">
    <strong>{$t("meshcore.title")}</strong>
    <label class="check" title={$t("meshcore.dm_help")}>
      <input type="checkbox" checked={decryptDm} on:change={(e) => onOptions({ decrypt_dm: e.currentTarget.checked })} /> {$t("meshcore.dm")}
    </label>
    <label class="check" title={$t("meshcore.unverified_help")}>
      <input type="checkbox" checked={showUnverified} on:change={(e) => onOptions({ show_unverified: e.currentTarget.checked })} /> {$t("meshcore.unverified")}
    </label>
    <button class="small" on:click={() => (managing = !managing)}>{$t("meshcore.channels", { n: $fmt.num(channels.length) })}</button>
  </div>
  {#if managing}
    <div class="channels">
      {#each channels as c (c.name)}
        <span class="channel"><span class="mono">{c.name}</span> <button class="small" on:click={() => onDeleteChannel(c.name)}>{$t("common.delete")}</button></span>
      {/each}
      <form class="add" autocomplete="off" on:submit|preventDefault={save}>
        <label for="mcChannelName">{$t("meshcore.name")}</label>
        <input id="mcChannelName" type="text" maxlength="32" autocomplete="off" bind:value={channelName} />
        <label for="mcChannelSecret">{$t("meshcore.key")}</label>
        <input id="mcChannelSecret" class="mono" type="password" maxlength="32" autocomplete="new-password" placeholder={$t("meshcore.key_placeholder")} bind:value={channelSecret} />
        <button class="small" type="submit" disabled={!channelName.trim() || !channelSecret}>{$t("common.save")}</button>
      </form>
      <span class="dim">{$t("meshcore.key_hint")}</span>
      {#if publicKey}<span class="dim key">{$t("meshcore.own_node")} <span class="mono">{publicKey}</span></span>{/if}
    </div>
  {/if}
  <div class="list">
    {#each [...messages].reverse() as m}
      <div class="row">
        <span class="dim">{$fmt.utc(m.time_ms / 1000)}</span>
        <span class="mono">{m.kind === "group_text" ? `# ${m.channel}` : m.kind === "direct_text" ? $t("meshcore.direct") : m.kind}</span>
        <span class="mono">{m.direction === "tx" ? "→" : ""} {m.sender}</span>
        <span class="text">{m.text}</span>
        {#if !m.verified}<span class="dim">{$t("meshcore.not_verified")}</span>{/if}
      </div>
    {:else}
      <div class="dim">{$t("meshcore.empty")}</div>
    {/each}
  </div>
</div>

<style>
  .mc-messages {
    flex: 1 1 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
    border-top: 1px solid var(--border, #333);
    padding-top: 2px;
    font-size: 0.78rem;
  }
  .head,
  .channels,
  .add {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    align-items: center;
  }
  .channels {
    padding: 4px 0;
  }
  .add input {
    width: 11em;
    min-width: 0;
  }
  .key {
    overflow-wrap: anywhere;
  }
  .list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
  }
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: 2px 8px;
    padding: 1px 0;
  }
  .mono {
    font-family: var(--mono);
  }
  .text {
    overflow-wrap: anywhere;
  }
  .dim {
    color: var(--text-dim);
  }
  @media (pointer: coarse) {
    .check {
      min-height: 44px;
    }
    .check input {
      width: 22px;
      height: 22px;
    }
    button.small,
    .add input {
      min-width: 44px;
      min-height: 44px;
    }
  }
</style>
