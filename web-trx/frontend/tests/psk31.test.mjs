// node --test tests/psk31.test.mjs.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { buildSync } from "esbuild";

const { outputFiles } = buildSync({
  entryPoints: [fileURLToPath(new URL("../src/lib/state/psk31.ts", import.meta.url))], bundle: true, format: "esm", write: false,
});
const { appendPsk31 } = await import(`data:text/javascript,${encodeURIComponent(outputFiles[0].text)}`);

test("lines end at CR or LF, other control characters are dropped", () => {
  assert.equal(appendPsk31("", "CQ\rDE\n\x00\x07K\x7f"), "CQ\nDE\nK");
});

test("backspace corrects the current line only", () => {
  assert.equal(appendPsk31("CQ", "X\b DE"), "CQ DE");
  assert.equal(appendPsk31("CQ\n", "\b\bK"), "CQ\nK");
});

test("the text does not grow without bound", () => {
  assert.equal(appendPsk31("a".repeat(20000), "bc").length, 20000);
});
