<!-- The running RTTY or PSK31 text; follows the end unless the operator scrolled up. -->
<script lang="ts">
  import { t } from "../i18n";
  let { text, onClear }: { text: string; onClear: () => void } = $props();
  let box = $state<HTMLPreElement>();
  let follow = true;
  $effect(() => {
    void text;
    if (box && follow) box.scrollTop = box.scrollHeight;
  });
</script>

<pre bind:this={box} onscroll={() => (follow = box!.scrollTop + box!.clientHeight >= box!.scrollHeight - 4)}>{text || " "}</pre>
<button class="small" onclick={onClear}>{$t("common.clear")}</button>

<style>
  pre {
    margin: 0;
    height: 220px;
    overflow: auto;
    padding: 8px;
    background: var(--bg-0);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    font-family: var(--mono);
    font-size: 0.85rem;
    white-space: pre-wrap;
    word-break: break-word;
  }
</style>
