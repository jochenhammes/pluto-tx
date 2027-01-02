<script lang="ts">
  import { app } from "../state/app.svelte";
</script>

<div class="toasts" role="status" aria-live="polite">
  {#each app.notices as n (n.id)}
    <button class="toast {n.kind}" onclick={() => app.dismiss(n.id)}>{n.text}</button>
  {/each}
</div>

<style>
  .toasts {
    position: fixed;
    top: 76px;
    left: 50%;
    transform: translateX(-50%);
    z-index: 60;
    display: flex;
    flex-direction: column;
    gap: 6px;
    width: min(520px, 92vw);
    pointer-events: none;
  }
  .toast {
    pointer-events: auto;
    text-align: left;
    padding: 8px 14px;
    background: var(--bg-2);
    border: 1px solid var(--accent);
    box-shadow: 0 6px 20px rgb(0 0 0 / 0.5);
  }
  .toast.error {
    border-color: var(--danger);
    background: var(--danger-dim);
  }
</style>
