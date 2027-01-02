<!-- A frequency in MHz ("439,1500"), entry in the style of SDR++: the mouse wheel (or a vertical swipe) over a
     digit steps that digit, a click opens text entry. -->
<script lang="ts">
  import { tick } from "svelte";
  import { t, lang } from "../i18n";
  import { formatMhz, parseFrequency } from "../format";

  let { value, onCommit, disabled = false, hint = "", size = "large" }: {
    value: number; onCommit: (hz: number) => void; disabled?: boolean; hint?: string; size?: "large" | "normal";
  } = $props();

  let editing = $state(false);
  let text = $state("");
  let input = $state<HTMLInputElement>();

  let shown = $derived(formatMhz(value, $lang));

  async function startEdit(): Promise<void> {
    if (disabled) return;
    text = shown.chars.map((c) => c.c).join("");
    editing = true;
    await tick();
    input?.select();
  }
  function finish(apply: boolean): void {
    if (!editing) return;
    editing = false;
    const hz = apply ? parseFrequency(text) : null;
    if (hz !== null && hz !== Math.round(value)) onCommit(hz);
  }
  // not passive: the page must not scroll while a digit is stepped
  function wheel(node: HTMLElement): { destroy(): void } {
    const handler = (e: WheelEvent) => {
      const step = Number((e.target as HTMLElement).dataset.step);
      if (disabled || !step) return;
      e.preventDefault();
      const next = Math.round(value) + (e.deltaY < 0 ? step : -step);
      if (next > 0) onCommit(next);
    };
    node.addEventListener("wheel", handler, { passive: false });
    return { destroy: () => node.removeEventListener("wheel", handler) };
  }
</script>

{#if editing}
  <input bind:this={input} bind:value={text} class="edit {size}" type="text" inputmode="decimal"
    aria-label={$t("rx.frequency")}
    onkeydown={(e) => { e.stopPropagation(); if (e.key === "Enter") finish(true); else if (e.key === "Escape") finish(false); }}
    onblur={() => finish(true)} />
{:else}
  <div class="freq mono {size}" class:disabled role="button" tabindex="0" use:wheel
    title={hint || $t("rx.freq_hint")} aria-label={`${shown.chars.map((c) => c.c).join("")} MHz`}
    onclick={startEdit} onkeydown={(e) => e.key === "Enter" && startEdit()}>
    {#each shown.chars as c}<span class:digit={c.step > 0} class:fine={c.fine} data-step={c.step || undefined}>{c.c}</span>{/each}
    <span class="unit">MHz</span>
  </div>
{/if}

<style>
  .freq,
  .edit {
    font-size: 1.15rem;
    font-weight: 700;
    line-height: 1.15;
    letter-spacing: -0.01em;
    white-space: nowrap;
  }
  .freq {
    display: inline-flex;
    align-items: baseline;
    cursor: text;
    user-select: none;
  }
  .large {
    font-size: 1.75rem;
  }
  .edit {
    width: 10ch;
    min-height: 0;
    padding: 0 4px;
  }
  .disabled {
    opacity: 0.55;
    cursor: default;
  }
  .digit {
    border-radius: 3px;
    cursor: ns-resize;
  }
  .freq:not(.disabled) .digit:hover {
    background: var(--accent-dim);
  }
  .fine {
    font-size: 0.65em;
    color: var(--text-dim);
  }
  .unit {
    margin-left: 0.35em;
    font-size: 0.75rem;
    color: var(--text-dim);
    font-weight: 500;
  }
</style>
