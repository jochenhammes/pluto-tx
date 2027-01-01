// node --test tests/levels.test.mjs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { transformSync } from "esbuild";

const source = readFileSync(new URL("../src/lib/net/levels.ts", import.meta.url), "utf8");
const { code } = transformSync(source, { loader: "ts", format: "esm" });
const { AutoLevel, levelFor, UP_AFTER_MS } = await import(`data:text/javascript,${encodeURIComponent(code)}`);

const good = { rttMs: 20, lossPercent: 0, timedOut: false };
const slow = { rttMs: 200, lossPercent: 0, timedOut: false };
const lossy = { rttMs: 20, lossPercent: 20, timedOut: false };

test("thresholds", () => {
  assert.equal(levelFor(good), "full");
  assert.equal(levelFor(slow), "eco");
  assert.equal(levelFor(lossy), "min");
  assert.equal(levelFor({ ...good, timedOut: true }), "min");
});

test("down after two bad samples, up one step at a time after a good while", () => {
  const a = new AutoLevel();
  assert.equal(a.sample(0, lossy), "full");
  assert.equal(a.sample(2000, lossy), "min");
  assert.equal(a.sample(4000, good), "min");
  assert.equal(a.sample(4000 + UP_AFTER_MS, good), "eco");
  assert.equal(a.sample(5000 + UP_AFTER_MS, good), "eco");
  assert.equal(a.sample(4000 + 2 * UP_AFTER_MS, good), "full");
});

test("a lost ping goes to the lowest level at once; one slow answer does nothing", () => {
  const a = new AutoLevel();
  a.sample(0, slow);
  assert.equal(a.sample(2000, good), "full");
  assert.equal(a.sample(4000, { ...good, timedOut: true }), "min");
});
