// Builds world.json (land and borders for StationMap.svelte) from Natural Earth (public domain).
// The input is the TopoJSON of the npm package world-atlas@2, which is Natural Earth 1:50m unchanged apart from
// the format. Nothing of it is a dependency of the app; run this by hand when the data should change:
//
//   npm pack world-atlas@2.0.2 && tar -xzf world-atlas-2.0.2.tgz
//   node src/lib/map/make-map-data.mjs package/countries-50m.json
//
// Output format (see worldData.ts): arcs are delta-coded integers (degrees * q), rings are lists of arc indices
// (~i = arc i backwards), as in TopoJSON. Borders shared by two countries are one arc, so they stay identical.
import { readFileSync, writeFileSync } from "node:fs";

const SCALE = 50; // 1/50 degree, about 2 km
const TOLERANCE_DEG = 0.06; // Douglas-Peucker
const MIN_RING_DEG = 0.25; // rings smaller than this in both directions are dropped (tiny islands)

const input = process.argv[2];
if (!input) {
  console.error("usage: node make-map-data.mjs <countries-50m.json>");
  process.exit(2);
}
const topo = JSON.parse(readFileSync(input, "utf8"));
const [sx, sy] = topo.transform.scale;
const [tx, ty] = topo.transform.translate;
const arcs = topo.arcs.map((arc) => {
  let x = 0;
  let y = 0;
  return arc.map(([dx, dy]) => [(x += dx) * sx + tx, (y += dy) * sy + ty]);
});

function simplify(points) {
  if (points.length <= 2) return points;
  const keep = new Uint8Array(points.length);
  keep[0] = keep[points.length - 1] = 1;
  const todo = [[0, points.length - 1]];
  while (todo.length) {
    const [from, to] = todo.pop();
    const [ax, ay] = points[from];
    const [bx, by] = points[to];
    const length = Math.hypot(bx - ax, by - ay);
    let far = 0;
    let at = -1;
    for (let i = from + 1; i < to; i++) {
      const [px, py] = points[i];
      // a closed arc (island) has no chord: measure from its start point instead
      const d = length ? Math.abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / length : Math.hypot(px - ax, py - ay);
      if (d > far) [far, at] = [d, i];
    }
    if (far > TOLERANCE_DEG) {
      keep[at] = 1;
      todo.push([from, at], [at, to]);
    }
  }
  return points.filter((_, i) => keep[i]);
}
const simple = arcs.map(simplify);

const ringPoints = (ring) => ring.flatMap((i) => (i < 0 ? [...arcs[~i]].reverse() : arcs[i]));
const rings = [];
for (const country of topo.objects.countries.geometries) {
  if (country.properties.name === "Antarctica") continue; // reaches the pole, no use for a station map
  const polygons = country.type === "MultiPolygon" ? country.arcs : [country.arcs];
  for (const ring of polygons.flat()) {
    const points = ringPoints(ring);
    const xs = points.map((p) => p[0]);
    const ys = points.map((p) => p[1]);
    const width = Math.max(...xs) - Math.min(...xs);
    const height = Math.max(...ys) - Math.min(...ys);
    if (width < MIN_RING_DEG && height < MIN_RING_DEG) continue;
    rings.push(ring);
  }
}

// keep only the arcs still in use and renumber them
const index = new Map();
const used = [];
const renumbered = rings.map((ring) =>
  ring.map((i) => {
    const old = i < 0 ? ~i : i;
    if (!index.has(old)) {
      index.set(old, used.length);
      used.push(simple[old]);
    }
    return i < 0 ? ~index.get(old) : index.get(old);
  }),
);
const coded = used.map((points) => {
  let x = 0;
  let y = 0;
  const out = [];
  for (const [lon, lat] of points) {
    const qx = Math.round(lon * SCALE);
    const qy = Math.round(lat * SCALE);
    if (out.length && qx === x && qy === y) continue;
    out.push(qx - x, qy - y);
    [x, y] = [qx, qy];
  }
  return out;
});

const out = new URL("./world.json", import.meta.url);
const text = JSON.stringify({ source: "Natural Earth 1:50m (public domain), via world-atlas 2.0.2", q: SCALE, arcs: coded, rings: renumbered });
writeFileSync(out, text + "\n");
console.log(`${rings.length} rings, ${coded.length} arcs, ${(text.length / 1000).toFixed(0)} kB`);
