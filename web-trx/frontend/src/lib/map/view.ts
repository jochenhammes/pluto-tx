// Projection, viewport and label placement for StationMap.svelte. Pure functions, no DOM.
// World units are degrees of longitude; y is the Mercator ordinate in the same unit, growing southwards.

const MAX_LAT = 80;
const rad = Math.PI / 180;

export const mercatorY = (lat: number): number =>
  -Math.log(Math.tan(Math.PI / 4 + (Math.max(-MAX_LAT, Math.min(MAX_LAT, lat)) * rad) / 2)) / rad;

export const project = (lat: number, lon: number): { x: number; y: number } => ({ x: lon, y: mercatorY(lat) });

/** `lon` moved by whole turns to within 180 degrees of `ref`, so that lines take the short way. */
export const nearLon = (lon: number, ref: number): number => lon - 360 * Math.round((lon - ref) / 360);

export interface View {
  cx: number; // world point in the middle of the window
  cy: number;
  k: number; // pixels per world unit
}

export interface Size {
  width: number;
  height: number;
}

export const MAX_K = 400;
export const minK = (size: Size): number => size.width / 360;
const clampK = (k: number, size: Size): number => Math.max(minK(size), Math.min(MAX_K, k));

export const toScreen = (view: View, size: Size, p: { x: number; y: number }): { x: number; y: number } => ({
  x: (p.x - view.cx) * view.k + size.width / 2,
  y: (p.y - view.cy) * view.k + size.height / 2,
});

/** View that shows all points, never closer than `minSpan` degrees across. `right` keeps a strip at the right edge free. */
export function fitView(pts: { x: number; y: number }[], size: Size, right = 0, pad = 36, minSpan = 10): View {
  if (!pts.length) return { cx: 10, cy: mercatorY(50), k: clampK(size.width / 60, size) };
  const xs = pts.map((p) => p.x);
  const ys = pts.map((p) => p.y);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const k = Math.min(
    (size.width - right - 2 * pad) / Math.max(x1 - x0, minSpan),
    (size.height - 2 * pad) / Math.max(y1 - y0, minSpan * 0.6),
  );
  const clamped = clampK(k, size);
  return { cx: (x0 + x1) / 2 + right / 2 / clamped, cy: (y0 + y1) / 2, k: clamped };
}

/** Zooms by `factor`, keeping the world point under the screen point (sx, sy) where it is. */
export function zoomAt(view: View, size: Size, sx: number, sy: number, factor: number): View {
  const k = clampK(view.k * factor, size);
  const dx = sx - size.width / 2;
  const dy = sy - size.height / 2;
  return { k, cx: view.cx + dx / view.k - dx / k, cy: view.cy + dy / view.k - dy / k };
}

export const pan = (view: View, dx: number, dy: number): View => ({
  k: view.k,
  cx: view.cx - dx / view.k,
  cy: view.cy - dy / view.k,
});

/** Great-circle path from a to b as world points; longitudes run on past +-180 instead of jumping. */
export function greatCircle(a: { lat: number; lon: number }, b: { lat: number; lon: number }, steps = 32): { x: number; y: number }[] {
  const v = (p: { lat: number; lon: number }): number[] => [
    Math.cos(p.lat * rad) * Math.cos(p.lon * rad),
    Math.cos(p.lat * rad) * Math.sin(p.lon * rad),
    Math.sin(p.lat * rad),
  ];
  const va = v(a);
  const vb = v(b);
  const omega = Math.acos(Math.max(-1, Math.min(1, va[0] * vb[0] + va[1] * vb[1] + va[2] * vb[2])));
  // same point or exactly opposite: there is no single great circle, draw the straight line
  if (omega < 1e-6 || Math.PI - omega < 1e-6) return [project(a.lat, a.lon), project(b.lat, nearLon(b.lon, a.lon))];
  const out = [];
  let last = a.lon;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const fa = Math.sin((1 - t) * omega) / Math.sin(omega);
    const fb = Math.sin(t * omega) / Math.sin(omega);
    const [x, y, z] = [0, 1, 2].map((n) => fa * va[n] + fb * vb[n]);
    last = nearLon(Math.atan2(y, x) / rad, last);
    out.push(project(Math.atan2(z, Math.hypot(x, y)) / rad, last));
  }
  return out;
}

/** Moves markers that sit on the same pixel onto a small circle, so each can be seen and clicked. */
export function spread<T extends { x: number; y: number }>(markers: T[], radius = 7): T[] {
  const groups = new Map<string, T[]>();
  for (const m of markers) {
    const key = `${Math.round(m.x / 4)},${Math.round(m.y / 4)}`;
    groups.set(key, [...(groups.get(key) ?? []), m]);
  }
  return markers.map((m) => {
    const group = groups.get(`${Math.round(m.x / 4)},${Math.round(m.y / 4)}`)!;
    if (group.length < 2) return m;
    const angle = (2 * Math.PI * group.indexOf(m)) / group.length;
    return { ...m, x: m.x + radius * Math.cos(angle), y: m.y + radius * Math.sin(angle) };
  });
}

export interface LabelSpot {
  x: number;
  y: number;
  anchor: "start" | "end";
}

const CHAR_PX = 6.2; // 10 px monospace
const LABEL_H = 12;

export type Box = [number, number, number, number]; // left, top, right, bottom

/**
 * Greedy label placement, markers given in order of importance: right of the marker, else left, else a line below or
 * above, never onto another label, a marker or a `blocked` area. Without a free spot there is no label (null), except
 * for `keep` markers, which are always labelled.
 */
export function placeLabels(
  markers: { x: number; y: number; text: string; keep?: boolean }[],
  size: Size,
  blocked: Box[] = [],
): (LabelSpot | null)[] {
  const taken: Box[] = [...blocked, ...markers.map((m): Box => [m.x - 5, m.y - 5, m.x + 5, m.y + 5])];
  return markers.map((m) => {
    const w = m.text.length * CHAR_PX;
    const sides: LabelSpot[] = [0, LABEL_H, -LABEL_H].flatMap((dy): LabelSpot[] => [
      { x: m.x + 8, y: m.y + 3 + dy, anchor: "start" },
      { x: m.x - 8, y: m.y + 3 + dy, anchor: "end" },
    ]);
    const box = (s: LabelSpot): Box => {
      const left = s.anchor === "start" ? s.x : s.x - w;
      return [left, s.y - 3 - LABEL_H / 2, left + w, s.y - 3 + LABEL_H / 2];
    };
    const free = sides.find((s) => {
      const [x0, y0, x1, y1] = box(s);
      return x0 >= 0 && x1 <= size.width && !taken.some(([a, b, c, d]) => x0 < c && x1 > a && y0 < d && y1 > b);
    });
    const spot = free ?? (m.keep ? sides[m.x + 8 + w <= size.width ? 0 : 1] : null);
    if (spot) taken.push(box(spot));
    return spot;
  });
}
