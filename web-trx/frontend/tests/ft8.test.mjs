// node --test tests/ft8.test.mjs.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { buildSync } from "esbuild";

const { outputFiles } = buildSync({
  entryPoints: [fileURLToPath(new URL("../src/lib/state/ft8.ts", import.meta.url))], bundle: true, format: "esm", write: false,
});
const { heardList, knownLocators, locatorIn, stationsOf } = await import(`data:text/javascript,${encodeURIComponent(outputFiles[0].text)}`);

const d = (text, sender) => ({ snr_db: -10, dt_s: 0.1, freq_hz: 1000, text, sender });
const slots = [
  { slot_start: 0, utc: "120000", decodes: [d("CQ DL1ABC JO31", "DL1ABC")] },
  { slot_start: 15, utc: "120015", decodes: [d("DA2JH PA3QRS -03", "PA3QRS"), d("F4XYZ DL1ABC RR73", "DL1ABC")] },
];

test("locator in a message", () => {
  assert.equal(locatorIn("CQ DL1ABC JO31"), "JO31");
  assert.equal(locatorIn("F4XYZ DL1ABC RR73"), "");
  assert.equal(locatorIn("DA2JH PA3QRS -03"), "");
});

test("newest first, calls to us marked, one station per call with its last locator", () => {
  const heard = heardList(slots, "da2jh");
  assert.deepEqual(heard.map((h) => [h.call, h.toMe, h.cq]), [["PA3QRS", true, false], ["DL1ABC", false, false], ["DL1ABC", false, true]]);
  const stations = stationsOf(heard);
  assert.deepEqual(stations.map((s) => [s.label, s.kind, s.locator]), [["PA3QRS", "calling", undefined], ["DL1ABC", "normal", "JO31"]]);
  assert.deepEqual(knownLocators(slots), { DL1ABC: "JO31" });
});
