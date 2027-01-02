<!-- What the band plan (IARU Region 1 / DL) says about the frequencies on screen. A guide, not a licence check. -->
<script lang="ts">
  import { t } from "../i18n";
  import { segmentsIn } from "../bandplan";

  let { loHz, hiHz }: { loHz: number; hiHz: number } = $props();
  let parts = $derived(
    segmentsIn(loHz, hiHz).map((s) => {
      const from = Math.max(s.fromHz, loHz);
      const to = Math.min(s.toHz, hiHz);
      return { ...s, left: ((from - loHz) / (hiHz - loHz)) * 100, width: ((to - from) / (hiHz - loHz)) * 100 };
    }),
  );
</script>

{#if parts.length}
  <div class="bandplan" role="img" aria-label={$t("rx.bandplan")}>
    {#each parts as p (p.fromHz)}
      <span class={p.kind} style="left: {p.left}%; width: {p.width}%" title={$t(p.labelKey)}>
        {p.width > 9 ? $t(p.labelKey) : ""}
      </span>
    {/each}
  </div>
{/if}

<style>
  .bandplan {
    position: relative;
    flex: none;
    height: 15px;
    overflow: hidden;
    background: var(--bg-0);
  }
  span {
    position: absolute;
    top: 1px;
    bottom: 1px;
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
    text-align: center;
    font-size: 0.65rem;
    line-height: 13px;
    color: var(--text);
    border-left: 1px solid var(--bg-0);
    background: #2a3140;
  }
  .cw {
    background: #3a3357;
  }
  .ssb {
    background: #1f3d52;
  }
  .digital {
    background: #1f4a42;
  }
  .fm {
    background: #24451f;
  }
  .repeater_in {
    background: #55401a;
  }
  .repeater_out {
    background: #55301a;
  }
  .beacon {
    background: #5a2222;
  }
  .sat {
    background: #3f3f22;
  }
</style>
