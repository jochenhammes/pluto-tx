// node --test tests/format.test.mjs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { transformSync } from "esbuild";

const source = readFileSync(new URL("../src/lib/format.ts", import.meta.url), "utf8");
const { code } = transformSync(source, { loader: "ts", format: "esm" });
const { formatMhz, parseFrequency } = await import(`data:text/javascript,${encodeURIComponent(code)}`);

test("MHz with a step per digit", () => {
  const { chars } = formatMhz(439_150_000, "de");
  assert.equal(chars.map((c) => c.c).join(""), "439,150000");
  assert.deepEqual(chars.map((c) => c.step), [1e8, 1e7, 1e6, 0, 1e5, 1e4, 1e3, 1e2, 10, 1]);
  assert.equal(formatMhz(7_074_000, "en").chars.map((c) => c.c).join(""), "7.074000");
});

test("entry", () => {
  for (const s of ["439,15", "439.15", "439150000", "439.150.000", "439,150 MHz"]) assert.equal(parseFrequency(s), 439_150_000, s);
  assert.equal(parseFrequency("145"), 145_000_000);
  assert.equal(parseFrequency("abc"), null);
  assert.equal(parseFrequency(""), null);
  assert.equal(parseFrequency("0"), null);
});
