<!-- Offline map of where stations are (docs/UX_CONCEPT.md section 9): own position, a great circle to every station,
     no tiles, no map service. Fills its parent; give it a height. Colours: --map-* (see <style>). -->
<script module lang="ts">
  let instances = 0;

  export interface MapLabels {
    map: string;
    zoomIn: string;
    zoomOut: string;
    fit: string;
    unplaced: string; // follows a number: "3 without position"
  }
</script>

<script lang="ts">
  import { onMount, untrack } from "svelte";
  import { distanceAndBearing, rememberLocators, resolvePosition, type KnownLocators, type Position, type Station } from "./resolve";
  import { fitView, greatCircle, nearLon, pan, placeLabels, project, spread, toScreen, zoomAt, type Box, type View } from "./view";
  import { worldPath } from "./worldData";

  interface Props {
    own: { lat: number; lon: number } | null;
    stations: Station[];
    selectedId?: string | null;
    onSelect?: (id: string) => void;
    /** locators heard earlier, e.g. from the log: callKey(call) -> locator. The map also remembers what it sees. */
    knownLocators?: KnownLocators;
    locale?: string; // for country names
    labels?: Partial<MapLabels>;
  }
  let { own, stations, selectedId = null, onSelect = () => {}, knownLocators = {}, locale = "en", labels = {} }: Props = $props();

  const text = $derived<MapLabels>({ map: "Station map", zoomIn: "Zoom in", zoomOut: "Zoom out", fit: "Show all", unplaced: "without position", ...labels });
  const landId = `station-map-land-${++instances}`;

  let land = $state("");
  let width = $state(0);
  let height = $state(0);
  let manual = $state<View | null>(null); // null: follow the stations
  let learned = $state.raw<KnownLocators>({});
  let coarse = $state(false); // touch screen: larger hit areas and buttons

  onMount(() => {
    coarse = window.matchMedia?.("(pointer: coarse)").matches ?? false;
    import("./world.json?raw")
      .then((m) => (land = worldPath(JSON.parse(m.default))))
      .catch((error) => console.error("station map: no land data", error));
  });

  $effect.pre(() => {
    const next = rememberLocators(untrack(() => learned), stations);
    learned = next;
  });

  interface Placed {
    station: Station;
    pos: Position;
    kind: "normal" | "calling" | "selected";
    world: { x: number; y: number };
  }

  const size = $derived({ width, height });
  const refLon = $derived(own?.lon ?? 10);
  const placed = $derived.by(() => {
    const known = { ...knownLocators, ...learned };
    const out: Placed[] = [];
    for (const station of stations) {
      const pos = resolvePosition(station, known);
      if (!pos) continue;
      const kind = station.id === selectedId ? "selected" : (station.kind ?? "normal");
      out.push({ station, pos, kind, world: project(pos.lat, nearLon(pos.lon, refLon)) });
    }
    // drawing order: the important ones last, so they are on top
    const rank = { normal: 0, calling: 1, selected: 2 };
    return out.sort((a, b) => rank[a.kind] - rank[b.kind]);
  });
  const home = $derived(own ? project(own.lat, own.lon) : null);
  const controls = $derived(coarse ? 50 : 34); // width of the button column
  const view = $derived(manual ?? fitView([...(home ? [home] : []), ...placed.map((p) => p.world)], size, controls));
  const paths = $derived(
    own
      ? placed.map((p) => ({
          ...p,
          d: greatCircle(own, p.pos)
            .map((q, i) => `${i ? "L" : "M"}${q.x.toFixed(3)} ${q.y.toFixed(3)}`)
            .join(""),
        }))
      : [],
  );
  const markers = $derived.by(() => {
    const onScreen = spread(placed.map((p) => ({ ...p, ...toScreen(view, size, p.world) })));
    const ranked = [...onScreen].reverse(); // most important first gets its label first
    const homeSpot = home ? [{ ...toScreen(view, size, home), text: "", keep: false }] : [];
    // not under the buttons or the two notes
    const blocked: Box[] = [[width - controls - 6, 0, width, 3 * controls + 8]];
    if (selected) blocked.push([0, 0, 220, 26]);
    if (unplaced > 0) blocked.push([0, height - 26, 160, height]);
    const wanted = ranked.map((m) => ({ x: m.x, y: m.y, text: m.station.label, keep: m.kind !== "normal" }));
    const spots = placeLabels([...homeSpot, ...wanted], size, blocked);
    const byId = new Map(ranked.map((m, i) => [m.station.id, spots[i + homeSpot.length]]));
    return onScreen.map((m) => ({ ...m, spot: byId.get(m.station.id) ?? null }));
  });
  const unplaced = $derived(stations.length - placed.length);
  const selected = $derived(placed.find((p) => p.station.id === selectedId) ?? null);

  const regions = $derived.by(() => {
    try {
      return new Intl.DisplayNames([locale], { type: "region" });
    } catch {
      return null;
    }
  });
  function describe(p: Placed): string {
    const parts = [p.station.call ?? p.station.label];
    if (own) {
      const { km, deg } = distanceAndBearing(own, p.pos);
      // the country is a guess, and so is any distance to it
      parts.push(p.pos.source === "prefix" ? `≈ ${km} km` : `${km} km`, `${deg}°`);
    }
    if (p.pos.iso) parts.push(regions?.of(p.pos.iso) ?? p.pos.iso);
    return parts.join(" · ");
  }

  // -- zoom and pan: wheel, buttons, drag, two fingers ---------------------
  const pointers = new Map<number, { x: number; y: number; startX: number; startY: number }>();
  let dragging = false;

  function local(svg: Element, e: { clientX: number; clientY: number }): { x: number; y: number } {
    const box = svg.getBoundingClientRect();
    return { x: e.clientX - box.left, y: e.clientY - box.top };
  }
  function down(e: PointerEvent): void {
    if (e.button > 0) return;
    const at = local(e.currentTarget as Element, e);
    if (!pointers.size) dragging = false;
    pointers.set(e.pointerId, { ...at, startX: at.x, startY: at.y });
  }
  function move(e: PointerEvent): void {
    const last = pointers.get(e.pointerId);
    if (!last) return;
    const svg = e.currentTarget as Element;
    const at = local(svg, e);
    // a press that hardly moves stays a click on whatever is under it
    if (!dragging && pointers.size === 1 && Math.hypot(at.x - last.startX, at.y - last.startY) < 5) return;
    if (!dragging) {
      dragging = true;
      for (const id of pointers.keys()) svg.setPointerCapture?.(id);
    }
    const other = [...pointers].find(([id]) => id !== e.pointerId)?.[1];
    let next = view;
    if (other) {
      const before = Math.hypot(last.x - other.x, last.y - other.y);
      const after = Math.hypot(at.x - other.x, at.y - other.y);
      next = pan(next, (at.x - last.x) / 2, (at.y - last.y) / 2);
      if (before > 0 && after > 0) next = zoomAt(next, size, (at.x + other.x) / 2, (at.y + other.y) / 2, after / before);
    } else next = pan(next, at.x - last.x, at.y - last.y);
    manual = next;
    pointers.set(e.pointerId, { ...last, ...at });
  }
  function up(e: PointerEvent): void {
    pointers.delete(e.pointerId);
  }
  function wheel(node: Element) {
    const onWheel = (e: Event) => {
      const w = e as WheelEvent;
      w.preventDefault(); // zoom the map, do not scroll the page
      const at = local(node, w);
      manual = zoomAt(view, size, at.x, at.y, Math.exp(-w.deltaY * (w.deltaMode === 1 ? 0.03 : 0.0015)));
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    return { destroy: () => node.removeEventListener("wheel", onWheel) };
  }
  const step = (factor: number): void => {
    manual = zoomAt(view, size, width / 2, height / 2, factor);
  };
  function key(e: KeyboardEvent, id: string): void {
    if (e.key !== "Enter" && e.key !== " ") return;
    e.preventDefault();
    e.stopPropagation(); // the space bar is also PTT
    onSelect(id);
  }
</script>

<div class="station-map" bind:clientWidth={width} bind:clientHeight={height}>
  {#if width && height}
    <svg
      {width}
      {height}
      role="group"
      aria-label={text.map}
      onpointerdown={down}
      onpointermove={move}
      onpointerup={up}
      onpointercancel={up}
      onpointerleave={up}
      use:wheel
    >
      <g transform={`translate(${width / 2 - view.cx * view.k} ${height / 2 - view.cy * view.k}) scale(${view.k})`}>
        <path id={landId} class="land" d={land} vector-effect="non-scaling-stroke" />
        <use href={`#${landId}`} x="-360" />
        <use href={`#${landId}`} x="360" />
        {#each paths as p (p.station.id)}
          <path class="line {p.kind}" class:guess={p.pos.source === "prefix"} d={p.d} vector-effect="non-scaling-stroke" />
        {/each}
      </g>
      {#each markers as m (m.station.id)}
        <g
          class="station {m.kind}"
          class:guess={m.pos.source === "prefix"}
          role="button"
          tabindex="0"
          aria-label={describe(m)}
          aria-pressed={m.kind === "selected"}
          onclick={() => onSelect(m.station.id)}
          onkeydown={(e) => key(e, m.station.id)}
        >
          <title>{describe(m)}</title>
          <circle class="hit" cx={m.x} cy={m.y} r={coarse ? 22 : 10} />
          <circle class="dot" cx={m.x} cy={m.y} r={m.pos.source === "prefix" ? 11 : 4.5} />
          {#if m.spot}
            <text x={m.spot.x} y={m.spot.y} text-anchor={m.spot.anchor}>{m.station.label}</text>
          {/if}
        </g>
      {/each}
      {#if home}
        {@const at = toScreen(view, size, home)}
        <rect class="home" x={at.x - 5} y={at.y - 5} width="10" height="10" />
      {/if}
    </svg>
    <div class="controls">
      <button type="button" aria-label={text.zoomIn} title={text.zoomIn} onclick={() => step(1.5)}>+</button>
      <button type="button" aria-label={text.zoomOut} title={text.zoomOut} onclick={() => step(1 / 1.5)}>−</button>
      <button type="button" aria-label={text.fit} title={text.fit} disabled={!manual} onclick={() => (manual = null)}>⤢</button>
    </div>
    {#if selected}<div class="note top">{describe(selected)}</div>{/if}
    {#if unplaced > 0}<div class="note bottom">{unplaced} {text.unplaced}</div>{/if}
  {/if}
</div>

<style>
  .station-map {
    position: relative;
    width: 100%;
    height: 100%;
    min-height: 180px;
    overflow: hidden;
    border-radius: var(--radius, 6px);
    background: var(--map-sea, #0a1722);
  }
  svg {
    position: absolute;
    inset: 0;
    display: block;
    touch-action: none; /* one finger pans, two zoom */
    user-select: none;
    -webkit-user-select: none;
  }
  .land {
    fill: var(--map-land, #1d2a38);
    stroke: var(--map-border, #46596e);
    stroke-width: 0.6px;
  }
  .station,
  .line {
    --c: var(--map-normal, var(--ok, #33d17a));
  }
  .calling {
    --c: var(--map-calling, #ffb020);
  }
  .selected {
    --c: var(--map-selected, var(--accent, #3ea6ff));
  }
  .line {
    fill: none;
    stroke: var(--c);
    stroke-width: 0.9px;
    opacity: 0.55;
    pointer-events: none;
  }
  .line.calling,
  .line.selected {
    stroke-width: 2.2px;
    opacity: 1;
  }
  .line.guess {
    stroke-dasharray: 4 3;
  }
  .station {
    cursor: pointer;
    outline: none;
  }
  .hit {
    fill: transparent;
  }
  .dot {
    fill: var(--c);
    stroke: var(--c);
  }
  .guess .dot {
    fill: none;
    stroke-dasharray: 3 3;
    stroke-width: 1.4px;
  }
  .station:focus-visible .dot {
    stroke: var(--map-own, #fff);
    stroke-width: 2px;
  }
  text {
    fill: var(--map-text, var(--text, #e7ecf5));
    stroke: var(--map-sea, #0a1722);
    stroke-width: 3px;
    paint-order: stroke;
    font: 10px var(--mono, monospace);
  }
  .home {
    fill: var(--map-own, #fff);
    stroke: var(--map-sea, #0a1722);
    stroke-width: 2px;
    pointer-events: none;
  }
  .controls {
    position: absolute;
    top: 6px;
    right: 6px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .controls button {
    width: 28px;
    height: 28px;
    padding: 0;
    line-height: 1;
  }
  @media (pointer: coarse) {
    .controls button {
      width: 44px;
      height: 44px;
    }
  }
  .note {
    position: absolute;
    left: 6px;
    max-width: calc(100% - 60px);
    padding: 2px 6px;
    border-radius: 4px;
    background: rgba(10, 12, 17, 0.8);
    color: var(--map-text, var(--text, #e7ecf5));
    font: 11px var(--mono, monospace);
    pointer-events: none;
  }
  .note.top {
    top: 6px;
  }
  .note.bottom {
    bottom: 6px;
  }
</style>
