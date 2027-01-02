<!-- A button with a floating panel; closes on a click outside. -->
<script lang="ts">
  import type { Snippet } from "svelte";

  let { label, title = "", on = false, align = "left", up = false, cls = "chip", open = $bindable(false), children }: {
    label: Snippet; title?: string; on?: boolean; align?: "left" | "right"; up?: boolean; cls?: string; open?: boolean;
    children: Snippet;
  } = $props();
  let root = $state<HTMLDivElement>();

  function outside(e: PointerEvent): void {
    if (open && root && !root.contains(e.target as Node)) open = false;
  }

  const MARGIN = 8;

  // The toolbar's buttons wrap with the window, so neither side a panel is aligned to is safe: move it back inside.
  function inWindow(panel: HTMLElement) {
    const place = () => {
      panel.style.translate = "";
      const { left, right } = panel.getBoundingClientRect();
      const width = document.documentElement.clientWidth;
      const shift = left < MARGIN ? MARGIN - left : Math.min(0, width - MARGIN - right);
      if (shift) panel.style.translate = `${shift}px`;
    };
    place();
    const resized = new ResizeObserver(place);
    resized.observe(panel);
    window.addEventListener("resize", place);
    return {
      destroy() {
        resized.disconnect();
        window.removeEventListener("resize", place);
      },
    };
  }
</script>

<svelte:window onpointerdown={outside} />

<div class="popover" bind:this={root}>
  <button class={cls} class:on={on || open} {title} aria-expanded={open} onclick={() => (open = !open)}>
    {@render label()}
  </button>
  {#if open}
    <div class="body {align}" class:up role="dialog" aria-label={title} use:inWindow>{@render children()}</div>
  {/if}
</div>

<style>
  .popover {
    position: relative;
  }
  .body {
    position: absolute;
    top: calc(100% + 6px);
    left: 0;
    z-index: 40;
    width: min(300px, 88vw);
    max-height: 70vh;
    overflow: auto;
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px;
    background: var(--bg-1);
    border: 1px solid var(--accent);
    border-radius: 12px;
    box-shadow: 0 10px 30px rgb(0 0 0 / 0.55);
    text-align: left;
  }
  .body.right {
    left: auto;
    right: 0;
  }
  .body.up {
    top: auto;
    bottom: calc(100% + 6px);
  }
</style>
