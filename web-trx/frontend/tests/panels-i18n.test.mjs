// node --test tests/panels-i18n.test.mjs. Keys of the panels that i18n.test.mjs cannot see, because they are data
// (trafficViews.ts, the state and inbox labels) and not a literal $t("...") call; and no German left in the panels.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";

const lib = (name) => fileURLToPath(new URL(`../src/lib/${name}`, import.meta.url));
const json = (name) => JSON.parse(readFileSync(lib(`i18n/${name}.json`), "utf8"));
const { outputFiles } = buildSync({ entryPoints: [lib("trafficViews.ts")], bundle: true, format: "esm", write: false });
const views = await import(`data:text/javascript,${encodeURIComponent(outputFiles[0].text)}`);

const PANELS = ["Js8Panel.svelte", "TrafficPanel.svelte", "TrafficMap.svelte", "JttyPanel.svelte", "AprsMessages.svelte",
  "MeshcoreMessages.svelte", "trafficViews.ts"];

test("every key the traffic views name exists", () => {
  for (const lang of ["de", "en"]) {
    const texts = json(`${lang}/traffic`);
    const keys = Object.values(views).flatMap((view) => [
      view.emptyKey, view.countKey, view.noticeKey, ...view.columns.flatMap((c) => [c.titleKey, c.tooltipKey]),
    ]);
    for (const key of keys.filter(Boolean)) assert.ok(texts[key.replace(/^traffic\./, "")], `${lang}: ${key}`);
  }
});

test("keys built from tables exist", () => {
  for (const name of PANELS) {
    const source = readFileSync(lib(name), "utf8");
    for (const [, area, key] of source.matchAll(/"(js8|jtty|aprs|meshcore|traffic)\.([a-z0-9_.]+)"/g)) {
      for (const lang of ["de", "en"]) assert.ok(json(`${lang}/${area}`)[key], `${name}, ${lang}: ${area}.${key}`);
    }
  }
});

test("the cells of the tables follow the language", () => {
  const fmt = { num: (v, d = 0) => v.toFixed(d).replace(".", ",") };
  const i18n = { t: (key) => `<${key}>`, fmt };
  const aircraft = { label: "abc", heard_ms: 0, position_ms: null, trail: [], lat: 51.5, lon: 7, on_ground: true, vrate_fpm: 640 };
  const cells = views.ADSB_VIEW.columns.map((c) => c.value(aircraft, [53.5, 9], 5000, i18n));
  assert.ok(cells.includes("+640") && cells.includes("<traffic.on_ground>"));
  assert.match(cells[6], /^\d+,\d$/); // distance, one decimal
});

test("no German text left in the panels", () => {
  const german = /[äöüÄÖÜß]|\b(Noch|keine|Nachrichten|Empfänger|Leeren|Löschen|Alle|Kanäle|Eigene)\b/;
  for (const name of PANELS) {
    const code = readFileSync(lib(name), "utf8")
      .replace(/<!--[\s\S]*?-->/g, "").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
    assert.deepEqual(code.split("\n").filter((line) => german.test(line)), [], name);
  }
});
