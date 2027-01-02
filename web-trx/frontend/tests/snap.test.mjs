// node --test tests/snap.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";

const file = fileURLToPath(new URL("../src/lib/snap.ts", import.meta.url));
const { outputFiles } = buildSync({ entryPoints: [file], bundle: true, format: "esm", write: false });
const { snapWidthHz, signalCentre } = await import(`data:text/javascript,${encodeURIComponent(outputFiles[0].text)}`);

const LO = 439_000_000;
const BIN = 500;
/** A noise row of 1 MHz with flat signals [centre, width, level]. */
function row(signals = [], loHz = LO) {
  const db = Float32Array.from({ length: 2048 }, (_, i) => -95 + ((i * 7919) % 11) * 0.5);
  for (const [hz, width, level] of signals) {
    for (let i = 0; i < db.length; i++) if (Math.abs(loHz + i * BIN - hz) <= width / 2) db[i] = level;
  }
  return { db, loHz, binHz: BIN };
}
const near = (actual, expected, tolerance = BIN) =>
  assert.ok(actual !== null && Math.abs(actual - expected) <= tolerance, `${actual} is not ${expected}`);

const DMR = [439_237_500, 8000, -50];

test("a tap beside a signal, or on its flank, gives its centre", () => {
  near(signalCentre([row([DMR])], 439_250_000, 17_000, 15_000), 439_237_500);
  near(signalCentre([row([DMR])], 439_234_000, 17_000, 15_000), 439_237_500);
});

test("no signal within reach: nothing to snap to", () => {
  assert.equal(signalCentre([row()], 439_250_000, 17_000, 15_000), null);
  assert.equal(signalCentre([row([DMR])], 439_300_000, 17_000, 15_000), null);
});

test("a burst that is over counts as long as one of the rows still has it", () => {
  near(signalCentre([row(), row(), row([DMR]), row()], 439_245_000, 17_000, 15_000), 439_237_500);
});

test("of two channels the one nearest to the tap wins", () => {
  const rows = [row([[439_225_000, 8000, -50], [439_262_500, 8000, -40]])];
  near(signalCentre(rows, 439_231_000, 40_000, 15_000), 439_225_000);
  near(signalCentre(rows, 439_255_000, 40_000, 15_000), 439_262_500);
});

test("rows from before a retune are lined up by frequency", () => {
  const before = row([DMR], LO - 100_000);
  near(signalCentre([row(), before], 439_245_000, 17_000, 15_000), 439_237_500);
});

test("SSB and what is received in it do not snap: their dial is not the centre", () => {
  for (const mode of ["ssb", "lsb", "ft8", "js8", "psk31", "rtty", "jtty", "rade"]) assert.equal(snapWidthHz(mode), null);
  assert.ok(snapWidthHz("fm") && snapWidthHz("dmr") && snapWidthHz("wfm"));
});
