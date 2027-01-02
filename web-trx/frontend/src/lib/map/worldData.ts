// Turns world.json (written by make-map-data.mjs) into one SVG path in the world units of view.ts.
import { mercatorY, nearLon } from "./view";

export interface WorldData {
  q: number;
  arcs: number[][];
  rings: number[][];
}

export function worldPath(world: WorldData): string {
  const arcs = world.arcs.map((coded) => {
    const points: [number, number][] = [];
    let x = 0;
    let y = 0;
    for (let i = 0; i < coded.length; i += 2) points.push([(x += coded[i]) / world.q, (y += coded[i + 1]) / world.q]);
    return points;
  });
  let d = "";
  for (const ring of world.rings) {
    let lon: number | null = null;
    for (const index of ring) {
      const arc = index < 0 ? [...arcs[~index]].reverse() : arcs[index];
      for (const [x, y] of arc) {
        // a ring across the date line runs on past 180 instead of back across the whole map
        const next: number = lon === null ? x : nearLon(x, lon);
        d += `${lon === null ? "M" : "L"}${+next.toFixed(2)} ${+mercatorY(y).toFixed(2)}`;
        lon = next;
      }
    }
    if (lon !== null) d += "Z";
  }
  return d;
}
