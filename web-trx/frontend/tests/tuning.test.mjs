// node --test tests/tuning.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";

const file = fileURLToPath(new URL("../src/lib/tuning.ts", import.meta.url));
const { outputFiles } = buildSync({ entryPoints: [file], bundle: true, format: "esm", write: false });
const { tuneStepHz, stepped } = await import(`data:text/javascript,${encodeURIComponent(outputFiles[0].text)}`);

test("channel modes step by 12.5 kHz, SSB by 100 Hz", () => {
  assert.equal(tuneStepHz("fm"), 12_500);
  assert.equal(tuneStepHz("dmr"), 12_500);
  assert.equal(tuneStepHz("ssb"), 100);
  assert.equal(tuneStepHz("wfm"), 100_000);
});

test("a step from the raster moves one raster point", () => {
  assert.equal(stepped(144_800_000, 12_500, 1), 144_812_500);
  assert.equal(stepped(144_800_000, 12_500, -1), 144_787_500);
  assert.equal(stepped(144_300_000, 100, 10), 144_301_000);
});

test("off the raster (after a tap) the first step lands on the next raster point", () => {
  assert.equal(stepped(144_803_700, 12_500, 1), 144_812_500);
  assert.equal(stepped(144_803_700, 12_500, -1), 144_800_000);
});

test("never below zero", () => {
  assert.equal(stepped(0, 100, -1), 0);
});
