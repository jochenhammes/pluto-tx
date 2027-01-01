// node --test tests/map.test.mjs. The map's pure functions; esbuild (comes with vite) turns the TypeScript and its
// imports into one module.
import assert from "node:assert/strict";
import { readFileSync, statSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";

const path = (name) => fileURLToPath(new URL(`../src/lib/map/${name}`, import.meta.url));
const load = async (name) => {
  const { outputFiles } = buildSync({ entryPoints: [path(name)], bundle: true, format: "esm", write: false });
  return import(`data:text/javascript,${encodeURIComponent(outputFiles[0].text)}`);
};
const { callKey, prefixCall, resolvePosition, rememberLocators, distanceAndBearing, stationLocator } = await load("resolve.ts");
const { lookupPrefix, prefixTable } = await load("prefixes.ts");
const view = await load("view.ts");
const { worldPath } = await load("worldData.ts");

const station = (extra) => ({ id: "1", label: "x", ...extra });

test("callsign keys drop operating suffixes and brackets", () => {
  assert.equal(callKey("<dl1abc/p>"), "DL1ABC");
  assert.equal(callKey("DL1ABC/M"), "DL1ABC");
  assert.equal(callKey("W1AW/4"), "W1AW");
  assert.equal(callKey("EA8/DL1ABC/P"), "EA8/DL1ABC");
});

test("the part of a call that says where it is", () => {
  assert.equal(prefixCall("DL1ABC/P"), "DL1ABC");
  assert.equal(prefixCall("EA8/DL1ABC"), "EA8");
  assert.equal(prefixCall("DL1ABC/EA8"), "EA8");
  assert.equal(prefixCall("PA/DL1ABC"), "PA");
  assert.equal(prefixCall("DL1ABC/MM"), null);
  assert.equal(prefixCall("DL1ABC/AM"), null);
  assert.equal(prefixCall("CQ"), null);
  assert.equal(prefixCall("<...>"), null);
});

test("prefix lookup", () => {
  const iso = (call) => lookupPrefix(call)?.iso ?? null;
  for (const [call, country] of [
    ["DL1ABC", "DE"], ["DA2JH", "DE"], ["PA3QRS", "NL"], ["ON4XYZ", "BE"], ["F4XYZ", "FR"], ["G4ABC", "GB"],
    ["OK1XY", "CZ"], ["OM3AA", "SK"], ["OE1AA", "AT"], ["OZ1AA", "DK"], ["SM0ABC", "SE"], ["SP5AA", "PL"],
    ["SV1AA", "GR"], ["S51AA", "SI"], ["HB9AA", "CH"], ["HB0AA", "LI"], ["OH2AA", "FI"], ["OH0AA", "AX"],
    ["UA3AA", "RU"], ["UR5AA", "UA"], ["W1AW", "US"], ["K1ABC", "US"], ["AA1A", "US"], ["VE3AA", "CA"],
    ["VK2AA", "AU"], ["JA1AA", "JP"], ["BY1AA", "CN"], ["BV2AA", "TW"], ["PY2AA", "BR"], ["ZS6AA", "ZA"],
    ["3DA0AA", "SZ"], ["3D2AA", "FJ"], ["AP2AA", "PK"], ["AP4AA", "PK"], ["P40AA", "AW"], ["9A1AA", "HR"],
  ]) {
    assert.equal(iso(call), country, call);
  }
  assert.equal(iso("QQ1QQ"), null);
  // parts of a country get their own point
  assert.ok(lookupPrefix("EA8AA").lat < 30 && lookupPrefix("EA4AA").lat > 39);
  assert.ok(lookupPrefix("GM0AAA").lat > 56 && lookupPrefix("G4AAA").lat < 54);
  assert.ok(lookupPrefix("KH6AA").lon < -150 && lookupPrefix("KL7AA").lat > 60);
  assert.ok(lookupPrefix("UA9AA").lon > 60 && lookupPrefix("UA2FA").lon < 22);
});

test("every series names a country that has a point", () => {
  for (const [prefix, iso] of prefixTable.series) {
    const at = prefixTable.points.get(iso);
    assert.ok(at && Math.abs(at[0]) <= 90 && Math.abs(at[1]) <= 180, `${prefix} ${iso}`);
    assert.ok(new Intl.DisplayNames(["de"], { type: "region" }).of(iso), iso);
  }
});

test("position: sent position, locator, known locator, prefix, nothing", () => {
  const known = { DL1ABC: "JO31" };
  assert.deepEqual(resolvePosition(station({ lat: 1, lon: 2, locator: "JO43" }), known), { lat: 1, lon: 2, source: "exact" });
  assert.deepEqual(resolvePosition(station({ call: "DL1ABC", locator: "JN58" }), known), { lat: 48.5, lon: 11, source: "locator" });
  assert.deepEqual(resolvePosition(station({ call: "dl1abc/p" }), known), { lat: 51.5, lon: 7, source: "known" });
  assert.equal(resolvePosition(station({ call: "DL9ZZ" }), known).source, "prefix");
  assert.equal(resolvePosition(station({ call: "DL9ZZ" }), known).iso, "DE");
  assert.equal(resolvePosition(station({ call: "EA8/DL1ABC" }), known).iso, "ES"); // not where DL1ABC is at home
  assert.equal(resolvePosition(station({}), known), null);
  assert.equal(resolvePosition(station({ call: "QQ1QQ" }), known), null);
  assert.equal(resolvePosition(station({ lat: 200, lon: 0 }), known), null);
});

test("RR73 is a sign-off, not a locator", () => {
  assert.equal(stationLocator("RR73"), null);
  assert.equal(resolvePosition(station({ call: "DL9ZZ", locator: "RR73" })).source, "prefix");
});

test("locators are remembered, the finer one wins", () => {
  const first = rememberLocators({}, [station({ call: "DL1ABC/P", locator: "jo31ab" })]);
  assert.deepEqual(first, { DL1ABC: "JO31AB" });
  assert.equal(rememberLocators(first, [station({ call: "DL1ABC", locator: "JO31" })]), first);
  assert.equal(rememberLocators(first, [station({ call: "DL1ABC", locator: "RR73" })]), first);
  assert.equal(rememberLocators(first, [station({ call: "DL1ABC", locator: "JN58" })]).DL1ABC, "JN58");
});

test("distance and bearing", () => {
  const { km, deg } = distanceAndBearing({ lat: 53.5, lon: 9 }, { lat: 51.5, lon: 7 });
  assert.ok(km > 250 && km < 270, String(km));
  assert.ok(deg > 205 && deg < 220, String(deg));
});

test("viewport: fit, zoom about a point, pan", () => {
  const size = { width: 400, height: 300 };
  const pts = [view.project(53.5, 9), view.project(48.5, 11), view.project(59.5, 19)];
  const fitted = view.fitView(pts, size);
  for (const p of pts) {
    const s = view.toScreen(fitted, size, p);
    assert.ok(s.x >= 0 && s.x <= 400 && s.y >= 0 && s.y <= 300);
  }
  assert.ok(view.fitView([pts[0]], size).k <= 400 / 10); // one station does not zoom in without limit
  const under = { x: fitted.cx + (100 - 200) / fitted.k, y: fitted.cy + (50 - 150) / fitted.k };
  const after = view.toScreen(view.zoomAt(fitted, size, 100, 50, 2), size, under);
  assert.ok(Math.abs(after.x - 100) < 1e-6 && Math.abs(after.y - 50) < 1e-6);
  assert.equal(view.zoomAt(fitted, size, 0, 0, 1e9).k, view.MAX_K);
  const moved = view.toScreen(view.pan(fitted, 10, -5), size, under);
  assert.ok(Math.abs(moved.x - 110) < 1e-6 && Math.abs(moved.y - 45) < 1e-6);
});

test("lines take the short way round, across the date line too", () => {
  const path_ = view.greatCircle({ lat: 35, lon: 170 }, { lat: 20, lon: -157 });
  for (let i = 1; i < path_.length; i++) assert.ok(Math.abs(path_[i].x - path_[i - 1].x) < 5);
  assert.ok(path_.at(-1).x > 180);
  assert.equal(view.nearLon(-175, 9), 185);
  assert.equal(view.nearLon(-170, 9), -170);
  assert.equal(view.greatCircle({ lat: 1, lon: 1 }, { lat: 1, lon: 1 }).length, 2);
});

test("equal positions are spread, labels do not overlap", () => {
  const spread = view.spread([{ x: 100, y: 100 }, { x: 100, y: 100 }]);
  assert.ok(Math.hypot(spread[0].x - spread[1].x, spread[0].y - spread[1].y) > 10);
  const size = { width: 400, height: 300 };
  const three = [{ x: 100, y: 100, text: "DL1ABC" }, { x: 112, y: 102, text: "PA3QRS" }, { x: 106, y: 101, text: "ON4XYZ" }];
  const spots = view.placeLabels(three, size);
  assert.equal(spots[0].anchor, "end"); // the right side is taken by the other markers
  const box = (s, w) => [s.anchor === "start" ? s.x : s.x - w, s.y - 9, s.anchor === "start" ? s.x + w : s.x, s.y + 3];
  const boxes = spots.map((s, i) => s && box(s, three[i].text.length * 6.2)).filter(Boolean);
  for (const [i, a] of boxes.entries())
    for (const b of boxes.slice(i + 1)) assert.ok(!(a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1]));
  // everything blocked: only a marker that must be labelled still is
  const all = [[0, 0, 400, 300]];
  assert.equal(view.placeLabels([{ x: 100, y: 100, text: "A" }], size, all)[0], null);
  assert.ok(view.placeLabels([{ x: 100, y: 100, text: "C", keep: true }], size, all)[0]);
});

test("the land data is small and becomes a path without jumps", () => {
  assert.ok(statSync(path("world.json")).size < 300_000);
  const world = JSON.parse(readFileSync(path("world.json"), "utf8"));
  const d = worldPath(world);
  assert.ok(d.startsWith("M") && d.endsWith("Z") && !d.includes("NaN"));
  for (const ring of d.split("Z").filter(Boolean)) {
    const xs = ring.slice(1).split("L").map((p) => Number(p.split(" ")[0]));
    for (let i = 1; i < xs.length; i++) assert.ok(Math.abs(xs[i] - xs[i - 1]) <= 180);
  }
});
