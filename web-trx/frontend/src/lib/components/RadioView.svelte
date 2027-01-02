<!-- In place of the waterfall for a radio that is tuned by hand (AIOC): what it is set to, and how loud it sounds. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import { segmentsIn } from "../bandplan";

  let { n }: { n: number } = $props();
  let rx = $derived(app.rx[n]);
  let segment = $derived(segmentsIn(rx.freqHz, rx.freqHz + 1)[0]);
  let levelPct = $derived(rx.levelDb === null ? 0 : Math.max(0, Math.min(100, ((rx.levelDb + 120) / 120) * 100)));
</script>

<div class="radio">
  <span class="dim">{$t("view.radio_freq")}</span>
  <span class="mono big">{$fmt.mhz(rx.freqHz, 4)} MHz</span>
  <span>{segment ? $t(segment.labelKey) : $t("view.radio_band_unknown")}</span>
  <div class="level">
    <span class="meter"><span class:open={rx.squelchOpen} style="width: {levelPct}%"></span></span>
    <span class="mono dim">{rx.levelDb === null ? "—" : `${$fmt.num(rx.levelDb, 0)} dB`}</span>
  </div>
  <span class="dim hint">{$t("view.radio_freq_hint")}</span>
  {#if rx.error}<div class="error-text">{rx.error}</div>{/if}
</div>

<style>
  .radio {
    display: flex;
    flex: 1;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 10px;
    min-height: 0;
    padding: 16px;
    text-align: center;
  }
  .big {
    font-size: 2rem;
    font-weight: 700;
  }
  .level {
    display: flex;
    align-items: center;
    gap: 8px;
    width: min(360px, 100%);
  }
  .meter {
    flex: 1;
    height: 8px;
    background: var(--bg-3);
    border-radius: 4px;
    overflow: hidden;
  }
  .meter span {
    display: block;
    height: 100%;
    background: var(--text-dim);
  }
  .meter span.open {
    background: var(--ok);
  }
  .hint {
    max-width: 46ch;
    font-size: 0.8rem;
  }
</style>
