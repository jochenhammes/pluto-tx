<!-- Web-TRX 2.0: login, then the cockpit (desktop, tablet) or the phone layout; global keys and safety. -->
<script lang="ts">
  import { onMount } from "svelte";
  import { app } from "./lib/state/app.svelte";
  import { prefs, savePrefs } from "./lib/state/prefs.svelte";
  import { phone } from "./lib/media.svelte";
  import { t } from "./lib/i18n";
  import Login from "./lib/Login.svelte";
  import Cockpit from "./lib/components/Cockpit.svelte";
  import Phone from "./lib/components/Phone.svelte";
  import Toasts from "./lib/components/Toasts.svelte";

  onMount(() => void app.start());

  $effect(() => {
    JSON.stringify(prefs); // every change, however deep
    savePrefs();
  });
  $effect(() => {
    // what this browser needs from the server
    JSON.stringify([app.visible, app.audioOn, app.ready, prefs.mute, prefs.volume, app.rx[2].exists]);
    app.applyView();
  });
  $effect(() => {
    JSON.stringify([prefs.volume, prefs.mute, prefs.muteOnTx, prefs.splitAudio, app.tx.keyed, app.audioOn, app.rx[2].exists]);
    app.applyVolumes();
  });

  // Keep the screen on while the station is in use (iOS stops audio when it locks).
  let wakeLock: { release(): Promise<void> } | null = null;
  async function keepAwake(wanted: boolean): Promise<void> {
    const api = (navigator as Navigator & { wakeLock?: { request(type: "screen"): Promise<{ release(): Promise<void> }> } }).wakeLock;
    if (!api) return;
    await wakeLock?.release().catch(() => {});
    wakeLock = null;
    if (wanted && document.visibilityState === "visible") wakeLock = await api.request("screen").catch(() => null);
  }
  let inUse = $derived(app.audioOn || app.tx.keyed);
  $effect(() => void keepAwake(inUse));

  const isTyping = (e: KeyboardEvent) => {
    const el = e.target as HTMLElement | null;
    if (!el) return false;
    if (el.tagName === "TEXTAREA" || el.tagName === "SELECT") return true;
    return el.tagName === "INPUT" && !["checkbox", "range", "radio", "button"].includes((el as HTMLInputElement).type);
  };
  // Leaving the fullscreen map with Esc is no E-STOP, unless something is on the air or about to be. Noted in
  // the capture phase: the map closes on the same key press.
  let mapFullscreen = false;
  const noteFullscreen = (e: KeyboardEvent) => {
    if (e.key === "Escape") mapFullscreen = !!document.querySelector(".traffic.fullscreen");
  };

  // Esc: E-STOP. Space: PTT in the voice modes (hold or toggle), except while typing in a field.
  function keydown(e: KeyboardEvent): void {
    if (!app.authenticated) return;
    if (e.key === "Escape") {
      if (!mapFullscreen || app.txState === "on" || app.txState === "armed") app.estop();
      return;
    }
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      // sliders, radio buttons and the map use the arrows themselves
      const own = (e.target as HTMLElement | null)?.closest?.("input, select, textarea, .leaflet-container");
      if (own || e.altKey || e.ctrlKey || e.metaKey || e.defaultPrevented) return;
      e.preventDefault();
      app.stepTune(app.active.n, (e.key === "ArrowRight" ? 1 : -1) * (e.shiftKey ? 10 : 1));
      return;
    }
    if (e.code !== "Space" || isTyping(e) || !app.tx.voice) return;
    e.preventDefault();
    if (e.repeat) return;
    if (prefs.pttMode === "toggle" && (app.tx.keyed || app.tx.requested)) app.pttUp();
    else void app.pttDown();
  }
  function keyup(e: KeyboardEvent): void {
    if (e.code !== "Space" || isTyping(e) || !app.tx.voice) return;
    e.preventDefault(); // a focused button must not be "clicked" by the released space bar
    if (prefs.pttMode === "hold") app.pttUp();
  }
  function hidden(): void {
    if (document.visibilityState === "hidden") app.pttUp();
    else {
      if (app.audioOn) void app.audio.start(); // iOS suspends the context in the background
      void keepAwake(inUse);
    }
  }
</script>

<!-- PTT must never stay held when the page loses focus, is hidden or left (a held space bar gets no keyup) -->
<svelte:window onkeydowncapture={noteFullscreen} onkeydown={keydown} onkeyup={keyup} onblur={() => app.pttUp()} onpagehide={() => app.pttUp()} />
<svelte:document onvisibilitychange={hidden} />

{#if !app.authChecked}
  <div class="loading">{$t("common.loading")}</div>
{:else if !app.authenticated}
  <Login onSuccess={() => void app.loggedIn()} />
{:else}
  {#if phone.matches}<Phone />{:else}<Cockpit />{/if}
  <Toasts />
{/if}

<style>
  .loading {
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 100dvh;
    color: var(--text-dim);
  }
</style>
