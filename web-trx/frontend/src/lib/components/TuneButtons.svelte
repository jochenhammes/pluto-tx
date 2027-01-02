<!-- Two buttons that step receiver n's frequency, for screens without arrow keys. Holding one repeats. -->
<script lang="ts">
  import { onDestroy } from "svelte";
  import { app } from "../state/app.svelte";
  import { t, fmt } from "../i18n";
  import { tuneStepHz } from "../tuning";

  let { n }: { n: number } = $props();
  let rx = $derived(app.rx[n]);
  let disabled = $derived(rx.fixedTune && rx.connected);
  let stepText = $derived(`${$fmt.num(tuneStepHz(rx.mode) / 1000, tuneStepHz(rx.mode) < 1000 ? 1 : 0)} kHz`);

  const HOLD_MS = 450;
  const REPEAT_MS = 130;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function stop(): void {
    clearTimeout(timer);
    timer = undefined;
  }
  function press(direction: number, e: PointerEvent): void {
    if (e.button !== 0) return;
    stop();
    // a finger that slides off the button must still end the repeat
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    app.stepTune(n, direction);
    const again = (): void => {
      app.stepTune(n, direction);
      timer = setTimeout(again, REPEAT_MS);
    };
    timer = setTimeout(again, HOLD_MS);
  }
  onDestroy(stop);
</script>

<div class="tune">
  {#each [[-1, "‹", "rx.tune_down"], [1, "›", "rx.tune_up"]] as const as [direction, sign, label]}
    <!-- the keyboard's Enter and Space come as a click without a pointer (detail 0) -->
    <button {disabled} aria-label={`${$t(label)} (${stepText})`} title={stepText}
      onpointerdown={(e) => press(direction, e)} onpointerup={stop} onpointercancel={stop} onlostpointercapture={stop}
      onclick={(e) => e.detail === 0 && app.stepTune(n, direction)}
      oncontextmenu={(e) => e.preventDefault()}>{sign}</button>
  {/each}
</div>

<style>
  .tune {
    display: flex;
    gap: 6px;
    flex: none;
  }
  button {
    min-width: 44px;
    min-height: 40px;
    padding: 0;
    font-size: 1.5rem;
    line-height: 1;
    /* holding must repeat, not select text or open a callout */
    touch-action: none;
    user-select: none;
    -webkit-user-select: none;
    -webkit-touch-callout: none;
  }
</style>
