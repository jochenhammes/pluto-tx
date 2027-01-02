<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import type { SpectrumRow } from "./snap";

  // Follows the container's width (bind:clientWidth below); resizing the
  // canvas clears it, the waterfall just refills from the next rows.
  let width = 900;
  // Total height available (spectrum + waterfall); the parent binds it to
  // the free space in its panel so the display fills the window.
  export let height = 420;
  export let floorDb = -100;
  export let ceilingDb = -20;
  // Display-only zoom: crops each row to its centre 1/zoom. Only used with
  // backends that can't zoom themselves (SimBackend) -- GnuRadioBackend
  // runs a real zoom-FFT (features.fft_zoom_max), then this stays 1.
  export let zoom = 1;
  // Called with the frequency (Hz) the user clicked, computed from the
  // most recently rendered row's center/span and the current zoom crop. A tap with a finger also brings what was
  // received around it, and how far a finger may be off.
  export let onClickFreq: ((freqHz: number, tap?: { rows: SpectrumRow[]; radiusHz: number }) => void) | undefined
    = undefined;
  // Dragging sideways (mouse, finger or pen) moves what is shown: onPanStart gets the centre shown at that moment
  // and says whether it may be moved; onPan gets the wanted shift of the centre since then and returns the shift
  // it applies.
  export let onPanStart: ((centerHz: number) => boolean) | undefined = undefined;
  export let onPan: ((deltaHz: number, done: boolean) => number) | undefined = undefined;
  // Auto-level: tracks the noise floor (a low percentile of each row,
  // smoothed) and places floor/ceiling relative to it, reported through
  // onAutoLevel so the sliders follow. Device dB values are uncalibrated
  // (Pluto's noise sits around -45 dB, SimBackend's around -95 dB), so a
  // fixed default range can't fit every device.
  export let autoLevel = true;
  // Vertical lines in the spectrum (e.g. RX and TX frequency), drawn when
  // inside the displayed span.
  // widthHz: draw a translucent band [hz, hz + widthHz] instead of a line
  // (e.g. the FT8 audio band above the USB dial frequency).
  // edgeColor: also draw the band's two edges as thin lines, in the spectrum and (not scrolling)
  // over the waterfall -- the receive bandwidth, like pluto-advanced-rx's demod-band shading.
  export let markers: Array<{ hz: number; color: string; label: string; widthHz?: number; edgeColor?: string }> = [];
  export let onAutoLevel: ((floorDb: number, ceilingDb: number) => void) | undefined = undefined;
  const AUTO_BELOW_NOISE_DB = 5;
  const AUTO_RANGE_DB = 45;
  let noiseDb: number | null = null;
  let rowsSinceAuto = 0;

  // The spectrum takes a good quarter of the height, within limits.
  $: spectrumHeight = Math.round(Math.max(72, Math.min(220, height * 0.3)));
  // Bottom strip of the spectrum canvas holds the frequency scale; the trace uses the rest.
  const AXIS_H = 16;
  $: plotHeight = spectrumHeight - AXIS_H;
  // Names at their frequency over the spectrum (frequency memories, decoded messages).
  export let tags: Array<{ hz: number; text: string; color: string }> = [];
  // "," or "." in the scale.
  export let decimal = ",";
  $: waterfallHeight = Math.max(60, Math.floor(height) - spectrumHeight - 6);

  let waterfallCanvas: HTMLCanvasElement;
  let spectrumCanvas: HTMLCanvasElement;
  let wCtx: CanvasRenderingContext2D;
  let sCtx: CanvasRenderingContext2D;
  let lastCenterHz = 0; // centre of what is shown: the newest row's, or where a drag has moved it
  let lastSpanHz = 0;
  // The newest row, and the centre the waterfall's history is drawn for.
  let rowPixels: Float32Array | null = null;
  let rowCenterHz = 0;
  let historyCenterHz: number | null = null;
  // After a drag the view waits for the rows to arrive at the new centre; not forever, the tune may be refused.
  const HOLD_MS = 1500;
  let heldCenterHz: number | null = null;
  let heldUntil = 0;

  // Frequency -> x pixel of the current (zoomed) view; shared by markers, ticks and the band overlay.
  function hzToX(hz: number, centerHz: number, spanHz: number): number {
    const shown = spanHz / zoom;
    return ((hz - (centerHz - shown / 2)) / shown) * width;
  }

  // Band edges over the waterfall (HTML overlay, so they don't scroll with the image).
  $: tagPlaces = placeTags(tags, lastCenterHz, lastSpanHz, width, zoom);
  function placeTags(ts: typeof tags, centerHz: number, spanHz: number, w: number, _z: number) {
    if (!spanHz) return [];
    // up to three lines, so that neighbours don't cover each other
    const ends = [-1e9, -1e9, -1e9];
    return ts
      .map((tag) => ({ ...tag, x: hzToX(tag.hz, centerHz, spanHz) }))
      .filter((tag) => tag.x >= 0 && tag.x <= w)
      .sort((a, b) => a.x - b.x)
      .slice(0, 40)
      .map((tag) => {
        let line = ends.findIndex((end) => end < tag.x);
        if (line < 0) line = ends.indexOf(Math.min(...ends));
        ends[line] = tag.x + tag.text.length * 7 + 14;
        return { ...tag, x: Math.min(tag.x, w - 40), line };
      });
  }
  // (width and zoom passed explicitly so Svelte re-runs this when they change, too)
  $: bandOverlays = bandEdges(markers, lastCenterHz, lastSpanHz, width, zoom);
  function bandEdges(ms: typeof markers, centerHz: number, spanHz: number, w: number, _z: number) {
    if (!spanHz) return [];
    return ms
      .filter((m) => m.widthHz && m.edgeColor)
      .map((m) => ({
        left: Math.max(0, hzToX(m.hz, centerHz, spanHz)),
        right: Math.min(w, hzToX(m.hz + (m.widthHz ?? 0), centerHz, spanHz)),
        color: m.edgeColor!,
      }))
      .filter((b) => b.right > 0 && b.left < w);
  }

  // "Nice" tick step (1/2/5 * 10^n Hz) for about eight labels, at least MIN_TICK_PX apart.
  const MIN_TICK_PX = 70;
  function tickStep(spanHz: number): number {
    const raw = spanHz / 8;
    let mag = 10 ** Math.floor(Math.log10(raw));
    for (;;) {
      for (const f of [1, 2, 5]) {
        const step = f * mag;
        if (step >= raw * 0.75 && (step / spanHz) * width >= MIN_TICK_PX) return step;
      }
      mag *= 10;
    }
  }

  function tickLabel(hz: number, step: number): string {
    const decimals = Math.max(0, Math.ceil(-Math.log10(step / 1e6) - 1e-9));
    return (hz / 1e6).toFixed(decimals).replace(".", decimal);
  }

  function drawTicks(): void {
    const shown = lastSpanHz / zoom;
    if (!shown) return;
    const step = tickStep(shown);
    const lo = lastCenterHz - shown / 2;
    sCtx.fillStyle = "#070b12";
    sCtx.fillRect(0, plotHeight, width, AXIS_H);
    sCtx.font = "10px sans-serif";
    sCtx.textAlign = "center";
    sCtx.fillStyle = "rgba(200, 210, 230, 0.5)";
    sCtx.strokeStyle = "rgba(200, 210, 230, 0.35)";
    sCtx.lineWidth = 1;
    for (let hz = Math.ceil(lo / step) * step; hz <= lo + shown; hz += step) {
      const x = Math.round(hzToX(hz, lastCenterHz, lastSpanHz)) + 0.5;
      sCtx.beginPath();
      sCtx.moveTo(x, plotHeight);
      sCtx.lineTo(x, plotHeight + 4);
      sCtx.stroke();
      if (x > 20 && x < width - 20) sCtx.fillText(tickLabel(hz, step), x, spectrumHeight - 3);
    }
    sCtx.textAlign = "start";
  }

  onMount(() => {
    wCtx = waterfallCanvas.getContext("2d")!;
    sCtx = spectrumCanvas.getContext("2d")!;
    wCtx.fillStyle = "#04070c";
    wCtx.fillRect(0, 0, width, waterfallHeight);
    rafId = requestAnimationFrame(drawLoop);
  });
  onDestroy(() => cancelAnimationFrame(rafId));

  // Rows arrive unevenly (device USB bursts, network jitter): queue them and draw at the measured
  // average row rate instead of the moment they arrive, so the waterfall scrolls smoothly. The
  // queue stays short -- when it grows, rows are drawn faster until it has caught up.
  type QueuedRow = { row: Float32Array; centerHz?: number; spanHz?: number };
  const queue: QueuedRow[] = [];
  const MAX_QUEUE = 8;
  let rafId = 0;
  let lastArrivalMs = 0;
  let rowIntervalMs = 40;
  let nextDrawMs = 0;

  export function enqueueRow(row: Float32Array, centerHz?: number, spanHz?: number): void {
    const now = performance.now();
    if (lastArrivalMs) {
      const dt = Math.min(250, Math.max(5, now - lastArrivalMs));
      rowIntervalMs += 0.05 * (dt - rowIntervalMs);
    }
    lastArrivalMs = now;
    if (queue.length === 0 && now > nextDrawMs + rowIntervalMs) nextDrawMs = now;  // was idle: start fresh
    queue.push({ row, centerHz, spanHz });
    if (queue.length > MAX_QUEUE) queue.splice(0, queue.length - MAX_QUEUE);
  }

  function drawLoop(now: number): void {
    if (queue.length && now >= nextDrawMs) {
      const q = queue.shift()!;
      pushRow(q.row, q.centerHz, q.spanHz);
      const catchUp = queue.length > 2 ? 0.7 : 1;
      nextDrawMs = Math.max(nextDrawMs + rowIntervalMs * catchUp, now - rowIntervalMs);
    }
    rafId = requestAnimationFrame(drawLoop);
  }

  // SDR++-like palette: dark blue noise floor through cyan/green to a
  // yellow/red hot peak.
  const STOPS: Array<[number, [number, number, number]]> = [
    [0.0, [6, 10, 40]],
    [0.3, [10, 70, 140]],
    [0.55, [20, 180, 170]],
    [0.78, [240, 220, 60]],
    [1.0, [235, 40, 40]],
  ];

  function dbToColor(db: number): [number, number, number] {
    const t = Math.min(1, Math.max(0, (db - floorDb) / (ceilingDb - floorDb)));
    for (let i = 1; i < STOPS.length; i++) {
      const [t0, c0] = STOPS[i - 1];
      const [t1, c1] = STOPS[i];
      if (t <= t1) {
        const f = (t - t0) / (t1 - t0 || 1);
        return [
          Math.round(c0[0] + (c1[0] - c0[0]) * f),
          Math.round(c0[1] + (c1[1] - c0[1]) * f),
          Math.round(c0[2] + (c1[2] - c0[2]) * f),
        ];
      }
    }
    return STOPS[STOPS.length - 1][1];
  }

  function trackNoise(row: Float32Array): void {
    const sorted = Float32Array.from(row).sort();
    const p20 = sorted[Math.floor(sorted.length * 0.2)];
    const first = noiseDb === null;
    const noise = noiseDb === null ? p20 : noiseDb + 0.1 * (p20 - noiseDb);
    noiseDb = noise;
    if ((first || ++rowsSinceAuto >= 10) && onAutoLevel) {
      rowsSinceAuto = 0;
      const floor = Math.round(noise - AUTO_BELOW_NOISE_DB);
      onAutoLevel(floor, floor + AUTO_RANGE_DB);
      // Apply right away for this row too -- the props only update after
      // the parent re-renders, one row late.
      floorDb = floor;
      ceilingDb = floor + AUTO_RANGE_DB;
    }
  }

  // Strongest bin per pixel column -- plain sampling would drop narrow
  // carriers whenever there are more bins than pixels.
  function binsToPixels(slice: Float32Array): Float32Array {
    const n = slice.length;
    const px = new Float32Array(width);
    for (let x = 0; x < width; x++) {
      const lo = Math.floor((x / width) * n);
      const hi = Math.max(lo + 1, Math.floor(((x + 1) / width) * n));
      let m = slice[lo];
      for (let b = lo + 1; b < hi; b++) if (slice[b] > m) m = slice[b];
      px[x] = m;
    }
    return px;
  }

  function zoomedSlice(row: Float32Array): Float32Array {
    if (zoom <= 1) return row;
    const n = row.length;
    const keep = Math.max(8, Math.round(n / zoom));
    const start = Math.floor((n - keep) / 2);
    return row.subarray(start, start + keep);
  }

  // Moves the history sideways so that it stays under its frequencies after a retune.
  function moveHistory(centerHz: number): void {
    const shown = lastSpanHz / zoom;
    if (historyCenterHz === null || !shown) {
      historyCenterHz = centerHz;
      return;
    }
    const dx = Math.round(((historyCenterHz - centerHz) / shown) * width);
    if (!dx) return;
    wCtx.fillStyle = "#04070c";
    if (Math.abs(dx) >= width) {
      wCtx.fillRect(0, 0, width, waterfallHeight);
      historyCenterHz = centerHz;
      return;
    }
    wCtx.drawImage(waterfallCanvas, dx, 0);
    wCtx.fillRect(dx > 0 ? 0 : width + dx, 0, Math.abs(dx), waterfallHeight);
    historyCenterHz -= (dx * shown) / width; // what rounding left over counts towards the next move
  }

  // One entry per waterfall line, newest first, by frequency: what a tap near a signal is matched against.
  const history: SpectrumRow[] = [];

  // Where the newest row's first pixel belongs in the view: 0 unless the view has moved ahead of the rows.
  function rowOffset(): number {
    const shown = lastSpanHz / zoom;
    return shown ? Math.round(((rowCenterHz - lastCenterHz) / shown) * width) : 0;
  }

  export function pushRow(row: Float32Array, centerHz?: number, spanHz?: number): void {
    if (!wCtx || !sCtx) return;
    if (centerHz !== undefined) rowCenterHz = centerHz;
    if (spanHz !== undefined && spanHz !== lastSpanHz) {
      lastSpanHz = spanHz;
      historyCenterHz = heldCenterHz = null; // another scale: nothing to line up
    }
    if (heldCenterHz !== null) {
      const pixelHz = lastSpanHz / zoom / width;
      if (Math.abs(rowCenterHz - heldCenterHz) <= Math.max(pixelHz, 10) || performance.now() > heldUntil) {
        heldCenterHz = null;
      }
    }
    lastCenterHz = heldCenterHz ?? rowCenterHz;
    moveHistory(lastCenterHz);

    if (autoLevel) trackNoise(row);
    const slice = zoomedSlice(row);
    const shown = lastSpanHz / zoom;
    history.unshift({ db: slice.slice(), loHz: rowCenterHz - shown / 2, binHz: shown / slice.length });
    if (history.length > waterfallHeight) history.length = waterfallHeight;
    const px = binsToPixels(slice);
    rowPixels = px;
    const offset = rowOffset();

    // Scroll the waterfall down by one line, draw the new row at the top.
    wCtx.drawImage(waterfallCanvas, 0, 0, width, waterfallHeight - 1, 0, 1, width, waterfallHeight - 1);
    const lineImage = wCtx.createImageData(width, 1);
    for (let x = 0; x < width; x++) {
      const source = x - offset;
      const [r, g, b] = source >= 0 && source < width ? dbToColor(px[source]) : [4, 7, 12];
      const i = x * 4;
      lineImage.data[i] = r;
      lineImage.data[i + 1] = g;
      lineImage.data[i + 2] = b;
      lineImage.data[i + 3] = 255;
    }
    wCtx.putImageData(lineImage, 0, 0);
    drawSpectrum();
  }

  function drawSpectrum(): void {
    const px = rowPixels;
    if (!px || px.length !== width) return;
    const offset = rowOffset();
    sCtx.fillStyle = "#04070c";
    sCtx.fillRect(0, 0, width, spectrumHeight);
    sCtx.strokeStyle = "#5ad1ff";
    sCtx.lineWidth = 1.25;
    sCtx.beginPath();
    const first = Math.max(0, offset);
    for (let x = first; x < Math.min(width, width + offset); x++) {
      const t = Math.min(1, Math.max(0, (px[x - offset] - floorDb) / (ceilingDb - floorDb)));
      const y = plotHeight - t * plotHeight;
      if (x === first) sCtx.moveTo(x, y);
      else sCtx.lineTo(x, y);
    }
    sCtx.stroke();

    drawTicks();
    const displayedSpanHz = lastSpanHz / zoom;
    sCtx.font = "11px sans-serif";
    for (const m of markers) {
      if (!displayedSpanHz) break;
      const x = Math.round(hzToX(m.hz, lastCenterHz, lastSpanHz)) + 0.5;
      if (m.widthHz) {
        const x2 = Math.round(hzToX(m.hz + m.widthHz, lastCenterHz, lastSpanHz)) + 0.5;
        if (x2 < 0 || x > width) continue;
        sCtx.fillStyle = m.color;
        sCtx.fillRect(Math.max(0, x), 0, Math.max(1, Math.min(width, x2) - Math.max(0, x)), plotHeight);
        if (m.edgeColor) {
          sCtx.strokeStyle = m.edgeColor;
          sCtx.lineWidth = 1;
          sCtx.beginPath();
          for (const ex of [x, x2]) {
            if (ex < 0 || ex > width) continue;
            sCtx.moveTo(ex, 0);
            sCtx.lineTo(ex, plotHeight);
          }
          sCtx.stroke();
        }
        if (m.label) {
          sCtx.fillStyle = m.edgeColor ?? m.color;
          sCtx.fillText(m.label, Math.max(0, x) + 4, 24);
        }
        continue;
      }
      if (x < 0 || x > width) continue;
      sCtx.strokeStyle = m.color;
      sCtx.fillStyle = m.color;
      sCtx.setLineDash([4, 3]);
      sCtx.beginPath();
      sCtx.moveTo(x, 0);
      sCtx.lineTo(x, plotHeight);
      sCtx.stroke();
      sCtx.setLineDash([]);
      sCtx.fillText(m.label, Math.min(x + 4, width - 24), 12);
    }
  }

  // The centre the parent knows better than the rows do: null = the rows decide again.
  export function settle(centerHz: number | null): void {
    if (drag?.moved) return;
    if (centerHz === null) heldCenterHz = null;
    else if (heldCenterHz !== null) heldCenterHz = centerHz;
  }

  // A tap or click still tunes (the click below), a sideways drag moves the view. Vertical swipes of a finger stay
  // with the page (touch-action: pan-y).
  const DRAG_PX = 10;
  const MOUSE_DRAG_PX = 4;
  let dragging = false;
  type Drag = { id: number; x: number; y: number; hzPerPx: number; fromHz: number; dx: number; moved: boolean };
  let drag: Drag | null = null;
  let noClick = false;
  let fingerDown = false; // what the last press was: a click event does not say
  const FINGER_PX = 20; // how far beside a signal a tap still means it
  const TAP_ROWS = 20; // lines above and below the tapped one: a burst may just be over
  const NOW_ROWS = 50; // a tap on the spectrum: the last two seconds

  function applyDrag(d: Drag, done: boolean): void {
    if (!onPan) return;
    heldCenterHz = lastCenterHz = d.fromHz + onPan(-d.dx * d.hzPerPx, done);
    heldUntil = performance.now() + HOLD_MS;
    moveHistory(heldCenterHz);
    drawSpectrum();
  }
  function endDrag(): void {
    if (drag?.moved) {
      applyDrag(drag, true);
      noClick = true;
    }
    drag = null;
    dragging = false;
  }
  function pointerDown(ev: PointerEvent): void {
    if (!ev.isPrimary) return endDrag(); // a second finger: a pinch, not a drag
    noClick = false;
    fingerDown = ev.pointerType !== "mouse";
    if (!fingerDown && ev.button !== 0) return;
    const rect = (ev.currentTarget as HTMLElement).getBoundingClientRect();
    drag = lastSpanHz && onPan ? { id: ev.pointerId, x: ev.clientX, y: ev.clientY,
      hzPerPx: lastSpanHz / zoom / rect.width, fromHz: lastCenterHz, dx: 0, moved: false } : null;
  }
  function pointerMove(ev: PointerEvent): void {
    if (!drag || ev.pointerId !== drag.id) return;
    if (!fingerDown && !(ev.buttons & 1)) return endDrag(); // released outside the canvas
    const dx = ev.clientX - drag.x;
    if (!drag.moved) {
      if (Math.abs(dx) < (fingerDown ? DRAG_PX : MOUSE_DRAG_PX)) return;
      if ((fingerDown && Math.abs(ev.clientY - drag.y) > Math.abs(dx)) || !onPanStart?.(drag.fromHz)) {
        drag = null;
        noClick = true; // moved, so no tap either
        return;
      }
      drag.moved = dragging = true;
      (ev.currentTarget as HTMLElement).setPointerCapture(ev.pointerId);
    }
    drag.dx = dx;
    applyDrag(drag, false);
  }
  function pointerEnd(ev: PointerEvent): void {
    if (drag && ev.pointerId === drag.id) endDrag();
  }

  function handleClick(ev: MouseEvent, canvas: HTMLCanvasElement): void {
    if (noClick) {
      noClick = false;
      return;
    }
    if (!onClickFreq || lastSpanHz === 0) return;
    const rect = canvas.getBoundingClientRect();
    const xFrac = (ev.clientX - rect.left) / rect.width; // 0..1 across the CURRENT (zoomed) view
    const displayedSpanHz = lastSpanHz / zoom;
    const loHz = lastCenterHz - displayedSpanHz / 2;
    const hz = loHz + xFrac * displayedSpanHz;
    if (!fingerDown) return onClickFreq(hz);
    const line = canvas === waterfallCanvas
      ? Math.floor(((ev.clientY - rect.top) / rect.height) * waterfallHeight) : null;
    const rows = line === null ? history.slice(0, NOW_ROWS)
      : history.slice(Math.max(0, line - TAP_ROWS), line + TAP_ROWS + 1);
    onClickFreq(hz, { rows, radiusHz: (FINGER_PX / rect.width) * displayedSpanHz });
  }
</script>

<div class="waterfall-wrap" bind:clientWidth={width}>
  {#each tagPlaces as tag}
    <button class="tag" style="left: {tag.x}px; top: {6 + tag.line * 22}px; --tag: {tag.color};"
      on:click={() => onClickFreq?.(tag.hz)}>{tag.text}</button>
  {/each}
  <canvas
    bind:this={spectrumCanvas}
    width={width}
    height={spectrumHeight}
    class="clickable"
    class:dragging
    on:click={(e) => handleClick(e, spectrumCanvas)}
    on:pointerdown={pointerDown} on:pointermove={pointerMove} on:pointerup={pointerEnd} on:pointercancel={pointerEnd}
  ></canvas>
  <div class="wf-holder">
    <canvas
      bind:this={waterfallCanvas}
      width={width}
      height={waterfallHeight}
      class="clickable"
      class:dragging
      on:click={(e) => handleClick(e, waterfallCanvas)}
      on:pointerdown={pointerDown} on:pointermove={pointerMove} on:pointerup={pointerEnd} on:pointercancel={pointerEnd}
    ></canvas>
    {#each bandOverlays as b}
      <div class="band" style="left: {b.left}px; width: {Math.max(1, b.right - b.left)}px; --edge: {b.color};"></div>
    {/each}
  </div>
</div>

<style>
  .waterfall-wrap {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: 1px;
    background: #04070c;
    overflow: hidden;
    width: 100%;
  }
  .tag {
    position: absolute;
    z-index: 2;
    min-height: 0;
    padding: 1px 6px;
    font-family: var(--mono);
    font-size: 0.7rem;
    white-space: nowrap;
    background: rgb(20 25 34 / 0.85);
    border: none;
    border-left: 2px solid var(--tag);
    border-radius: 0;
  }
  canvas {
    display: block;
    width: 100%;
  }
  canvas.clickable {
    cursor: crosshair;
    touch-action: pan-y;
    user-select: none;
    -webkit-user-select: none;
    -webkit-touch-callout: none;
  }
  canvas.clickable.dragging {
    cursor: grabbing;
  }
  .wf-holder {
    position: relative;
  }
  .band {
    position: absolute;
    top: 0;
    bottom: 0;
    pointer-events: none;
    border-left: 1px solid var(--edge);
    border-right: 1px solid var(--edge);
    opacity: 0.55;
  }
</style>
