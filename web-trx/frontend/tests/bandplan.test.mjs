// node --test tests/bandplan.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";

const file = (name) => fileURLToPath(new URL(`../src/lib/${name}`, import.meta.url));
const { outputFiles } = buildSync({ entryPoints: [file("bandplan.ts")], bundle: true, format: "esm", write: false });
const { SEGMENTS, segmentsIn, defaultRepeaterOffsetHz } =
  await import(`data:text/javascript,${encodeURIComponent(outputFiles[0].text)}`);

const MHz = (v) => Math.round(v * 1e6);
const kindAt = (mhz) => SEGMENTS.find((s) => MHz(mhz) >= s.fromHz && MHz(mhz) < s.toHz)?.kind;

test("segments are whole hertz, ascending and do not overlap", () => {
  let end = 0;
  for (const s of SEGMENTS) {
    assert.ok(Number.isInteger(s.fromHz) && Number.isInteger(s.toHz), `${s.fromHz}`);
    assert.ok(s.fromHz < s.toHz && s.fromHz >= end, `${s.fromHz}-${s.toHz} after ${end}`);
    end = s.toHz;
  }
});

test("every label exists in both languages", () => {
  for (const lang of ["de", "en"]) {
    const texts = JSON.parse(readFileSync(file(`i18n/${lang}/bandplan.json`), "utf8"));
    for (const s of SEGMENTS) {
      assert.equal(s.labelKey, `bandplan.${s.kind}`);
      assert.ok(texts[s.kind], `${lang}: ${s.labelKey}`);
    }
  }
});

test("known frequencies", () => {
  const known = [[1.84, "digital"], [3.7, "ssb"], [7.03, "cw"], [14.074, "digital"], [14.1, "beacon"], [29.6, "fm"],
    [29.66, "repeater_out"], [50.313, "digital"], [144.3, "ssb"], [144.8, "digital"], [145.2, "sat"], [145.5, "fm"],
    [145.6, "repeater_out"], [145.0, "repeater_in"], [432.2, "ssb"], [433.5, "fm"], [436, "sat"], [439.0, "repeater_out"],
    [1296.2, "ssb"], [1298.4, "repeater_out"], [2320.2, "ssb"], [2400.25, "sat"]];
  for (const [mhz, kind] of known) assert.equal(kindAt(mhz), kind, `${mhz} MHz`);
  for (const mhz of [1.5, 6, 27, 100, 147, 446, 868, 2300]) assert.equal(kindAt(mhz), undefined, `${mhz} MHz`);
});

test("segmentsIn returns what reaches into the range", () => {
  const seen = segmentsIn(MHz(144.35), MHz(144.45));
  assert.deepEqual(seen.map((s) => s.kind), ["ssb", "beacon"]);
  assert.equal(seen[0].fromHz, MHz(144.15)); // not cut to the range
  assert.deepEqual(segmentsIn(MHz(100), MHz(108)), []);
  assert.deepEqual(segmentsIn(MHz(146), MHz(147)), []); // an edge alone does not count
});

test("default repeater offsets", () => {
  const known = [[29.66, -0.1], [51.85, -0.6], [145.6, -0.6], [145.7875, -0.6], [438.8, -7.6], [439.0, -7.6],
    [439.85, -9.4], [1242.5, 28], [1297.1, -6], [1298.5, -28], [7.1, 0], [70.3, 0], [2367, 0], [100, 0]];
  for (const [mhz, offset] of known) assert.equal(defaultRepeaterOffsetHz(MHz(mhz)), MHz(offset), `${mhz} MHz`);
});

test("output plus offset is an input", () => {
  for (const s of SEGMENTS.filter((s) => s.kind === "repeater_out")) {
    for (const f of [s.fromHz + 20_000, (s.fromHz + s.toHz) / 2, s.toHz - 20_000]) {
      const offset = defaultRepeaterOffsetHz(f);
      // 13 cm has no offset in the plans; the inputs of the 23 cm RM channels are ATV in the DL plan
      if (offset === 0 || offset === -6_000_000) continue;
      assert.equal(kindAt((f + offset) / 1e6), "repeater_in", `${f / 1e6} MHz ${offset / 1e6}`);
    }
  }
});
