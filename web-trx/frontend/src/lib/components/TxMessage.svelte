<!-- What is sent in the text and slot modes: the message field and the button that sends or arms. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import { modeName } from "../labels";

  let tx = $derived(app.tx);
  let options = $derived(app.modeOptions);
  let ready = $derived(app.txState === "ready" && !app.linkLost);

  let jttyTimer: ReturnType<typeof setTimeout> | null = null;
  function askPreview(): void {
    if (jttyTimer) clearTimeout(jttyTimer);
    jttyTimer = setTimeout(() => app.client.request("jtty_preview", { text: tx.params.jtty.text, tone_hz: Number(tx.params.jtty.tone_hz) }), 200);
  }
  const enter = (e: KeyboardEvent) => e.key === "Enter" && ready && app.send();
  const commit = () => app.sendTxMode();

  // FT8/JS8
  let slotText = $derived(tx.mode === "ft8" ? tx.ft8Text : tx.js8Text);
  let startAt = $derived.by(() => {
    if (tx.mode === "ft8") return tx.ft8Armed?.start_at ?? 0;
    const a = tx.js8Armed;
    return a ? (a.starts?.[Math.min(tx.js8FramesSent, a.starts.length - 1)] ?? a.start_at) : 0;
  });
  let countdown = $derived(tx.armed && startAt ? Math.max(0, Math.ceil(startAt - app.now)) : 0);
  let period = $derived(tx.mode === "ft8" ? 15 : (options?.js8?.period_s[tx.params.js8.submode] ?? 15));
  let progress = $derived(tx.armed && startAt > app.now ? 1 - Math.min(1, (startAt - app.now) / (2 * period)) : tx.keyed ? ((app.now % period) / period) : 0);
  let missing = $derived.by(() => {
    if (slotText) return "";
    if (tx.mode === "js8" && tx.js8Problem) return tx.js8Problem;
    return app.station.call ? $t("tx.dx_missing") : $t("tx.call_missing");
  });
</script>

<div class="line">
  {#if tx.mode === "ft8" || tx.mode === "js8"}
    <div class="preview">
      <div class="message mono" class:empty={!slotText}>{slotText || missing}</div>
      <div class="progress"><span style="width: {progress * 100}%"></span></div>
      <div class="when dim">
        {#if tx.keyed}
          {#if tx.mode === "js8"}{$t("tx.frame_of", { n: Math.min(tx.js8FramesSent + 1, tx.js8Armed?.frames ?? 1), of: tx.js8Armed?.frames ?? 1 })}
          {:else if tx.ft8Armed?.of}{$t("tx.series_of", { n: tx.ft8Armed.repetition, of: tx.ft8Armed.of })}{/if}
        {:else if tx.armed}
          {$t("tx.starts_in", { time: $fmt.utc(startAt), seconds: countdown })}
          {#if tx.mode === "ft8" && tx.ft8Armed && tx.ft8Armed.of > 1}· {tx.ft8Armed.repetition}/{tx.ft8Armed.of}{/if}
          {#if tx.mode === "js8" && tx.js8Armed}· {tx.js8FramesSent + 1}/{tx.js8Armed.frames}{/if}
        {:else if tx.mode === "js8" && tx.js8Frames}
          {$t("tx.frames_duration", { frames: tx.js8Frames, seconds: Math.round(tx.js8DurationS) })}
        {/if}
      </div>
    </div>
    <button class="send" class:cancel={tx.armed} disabled={!tx.armed && (!ready || !slotText)} onclick={() => app.send()}>
      {tx.armed ? $t("common.cancel") : tx.mode === "ft8" ? $t("tx.arm") : $t("tx.send_message")}
    </button>
  {:else}
    {#if tx.mode === "pocsag"}
      <input class="short" type="number" aria-label="RIC" bind:value={tx.params.pocsag.ric} onchange={commit} />
      <input type="text" aria-label={$t("tx.message")} placeholder={$t("tx.message")} bind:value={tx.params.pocsag.text} onchange={commit} onkeydown={enter} />
    {:else if tx.mode === "rtty"}
      <input type="text" aria-label={$t("tx.message")} placeholder={$t("tx.message")} maxlength={options?.rtty?.max_text_len}
        bind:value={tx.params.rtty.text} onchange={commit} onkeydown={enter} />
    {:else if tx.mode === "psk31"}
      <input type="text" aria-label={$t("tx.message")} placeholder={$t("tx.message")} maxlength={options?.psk31?.max_text_len}
        bind:value={tx.params.psk31.text} onchange={commit} onkeydown={enter} />
    {:else if tx.mode === "digitext"}
      <input type="text" aria-label={$t("tx.message")} placeholder={$t("tx.message")} maxlength={options?.digitext?.max_text_len}
        bind:value={tx.params.digitext.text} onchange={commit} onkeydown={enter} />
    {:else if tx.mode === "jtty"}
      <div class="preview">
        <input type="text" aria-label={$t("tx.message")} placeholder={`CQ ${app.station.call || "…"} CQ`} maxlength={options?.jtty?.max_text_len}
          bind:value={tx.params.jtty.text} oninput={askPreview} onchange={commit} onkeydown={enter} />
        {#if tx.jttyPreview && tx.jttyPreview.text === tx.params.jtty.text}
          {#if tx.jttyPreview.problem}<span class="error-text">{tx.jttyPreview.problem}</span>
          {:else}
            <span class="dim when">{$t("tx.sends", { text: tx.jttyPreview.canonical ?? "", frames: tx.jttyPreview.frames ?? 0, seconds: tx.jttyPreview.duration_s ?? 0 })}
              {#if tx.jttyPreview.substituted} · {$t("tx.substituted")}{/if}</span>
          {/if}
        {/if}
      </div>
    {:else if tx.mode === "aprs"}
      {#if tx.params.aprs.kind === "message"}
        <input class="short" type="text" aria-label={$t("tx.to")} placeholder={$t("tx.to")} maxlength="9" bind:value={tx.params.aprs.to} onchange={commit} />
        <input type="text" aria-label={$t("tx.message")} placeholder={$t("tx.message")} maxlength="67" bind:value={tx.params.aprs.text} onchange={commit} onkeydown={enter} />
      {:else}
        <input type="text" aria-label={$t("tx.comment")} placeholder={$t("tx.comment")} maxlength="43" bind:value={tx.params.aprs.comment} onchange={commit} onkeydown={enter} />
      {/if}
    {:else if tx.mode === "meshcore"}
      {#if tx.params.meshcore.kind === "advert"}
        <span class="dim grow">{$t("tx.mc_advert_hint")}</span>
      {:else}
        <input type="text" aria-label={$t("tx.message")} placeholder={$t("tx.message")} maxlength="180" bind:value={tx.params.meshcore.text} onchange={commit} onkeydown={enter} />
      {/if}
    {:else}
      <span class="dim grow">{$t("tx.no_input", { mode: modeName(tx.mode) })}</span>
    {/if}
    <button class="send" class:keyed={tx.keyed} disabled={!ready || tx.keyed} onclick={() => app.send()}>
      {tx.keyed ? $t("tx.state_on") : $t("tx.send")}
    </button>
  {/if}
</div>

<style>
  .line {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .line > input {
    flex: 1;
    min-height: 46px;
    font-size: 1rem;
    border-color: var(--amber);
  }
  .line > input.short {
    flex: 0 0 120px;
  }
  .grow {
    flex: 1;
  }
  .preview {
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .preview > input {
    min-height: 42px;
    border-color: var(--amber);
  }
  .message {
    padding: 8px 14px;
    border: 1px solid var(--amber);
    border-radius: 10px;
    background: var(--bg-0);
    font-size: 1.1rem;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .message.empty {
    color: var(--text-dim);
    font-size: 0.9rem;
    border-color: var(--border);
  }
  .progress {
    height: 5px;
    border-radius: 3px;
    background: var(--bg-3);
    overflow: hidden;
  }
  .progress span {
    display: block;
    height: 100%;
    background: var(--amber);
  }
  .when {
    font-size: 0.75rem;
    min-height: 1em;
  }
  .send {
    flex: none;
    min-width: 130px;
    min-height: 54px;
    border: 2px solid var(--amber);
    border-radius: 12px;
    background: var(--amber-dim);
    color: var(--amber-text);
    font-weight: 700;
  }
  .send.cancel {
    border-width: 1px;
  }
  .send.keyed {
    background: var(--danger);
    border-color: var(--danger);
    color: #1a0605;
    opacity: 1;
  }
</style>
