/**
 * Tap-to-tune near a signal: a finger rarely hits the middle, so find the signal in what the waterfall showed
 * around the tap and return its centre. Only for modes whose dial is the centre of their signal.
 */

/** One waterfall line: bin i was received at loHz + i * binHz. */
export type SpectrumRow = { db: Float32Array; loHz: number; binHz: number };

/** The widest signal a mode has, or null where the dial is not its centre (SSB and what is received in it). */
export function snapWidthHz(mode: string): number | null {
  if (mode === "wfm") return 250_000;
  if (mode === "fm" || mode === "aprs") return 20_000;
  if (mode === "dmr" || mode === "dstar" || mode === "c4fm" || mode === "m17" || mode === "pocsag") return 15_000;
  return null;
}

const PEAK_DB = 10; // above the noise: a signal
const SKIRT_DB = 6; // above the noise: still part of it,
const EDGE_DB = 15; // but not further below its peak than this
const GAP_HZ = 1500; // dips inside one signal

/** The strongest value of every bin over the rows, on the first row's grid. */
function maxHold(rows: SpectrumRow[]): Float32Array {
  const { db, loHz, binHz } = rows[0];
  const held = Float32Array.from(db);
  for (const row of rows.slice(1)) {
    const shift = Math.round((loHz - row.loHz) / row.binHz); // another centre: the rows of before a retune
    for (let i = Math.max(0, -shift); i < Math.min(held.length, row.db.length - shift); i++) {
      if (row.binHz === binHz && row.db[i + shift] > held[i]) held[i] = row.db[i + shift];
    }
  }
  return held;
}

/**
 * The centre of the signal at tapHz, or of the nearest one within radiusHz; null if there is none.
 * `rows` are the lines around the tapped time, newest first.
 */
export function signalCentre(rows: SpectrumRow[], tapHz: number, radiusHz: number, maxWidthHz: number): number | null {
  if (!rows.length) return null;
  const held = maxHold(rows);
  const { loHz, binHz } = rows[0];
  const floor = Float32Array.from(held).sort()[Math.floor(held.length / 2)];
  const gap = Math.max(1, Math.round(GAP_HZ / binHz));
  const tap = (tapHz - loHz) / binHz;
  const radius = radiusHz / binHz;
  const reach = radius + maxWidthHz / binHz;
  const from = Math.max(0, Math.floor(tap - reach));
  const to = Math.min(held.length - 1, Math.ceil(tap + reach));

  let best: { distance: number; centre: number } | null = null;
  for (let i = from; i <= to; i++) {
    if (held[i] < floor + SKIRT_DB) continue;
    let end = i;
    let peak = i;
    for (let j = i + 1; j < held.length && j - end <= gap; j++) {
      if (held[j] < floor + SKIRT_DB) continue;
      end = j;
      if (held[j] > held[peak]) peak = j;
    }
    let start = i;
    i = end;
    if (held[peak] < floor + PEAK_DB) continue;
    const edge = held[peak] - EDGE_DB;
    // wider than the mode can be: neighbours ran together, keep what is around the peak
    const half = maxWidthHz / binHz / 2;
    start = Math.max(start, Math.ceil(peak - half));
    end = Math.min(end, Math.floor(peak + half));
    while (start < peak && held[start] < edge) start++;
    while (end > peak && held[end] < edge) end--;
    const distance = Math.max(0, start - tap, tap - end);
    if (distance <= radius && (!best || distance < best.distance)) best = { distance, centre: (start + end) / 2 };
  }
  return best ? loHz + best.centre * binHz : null;
}
