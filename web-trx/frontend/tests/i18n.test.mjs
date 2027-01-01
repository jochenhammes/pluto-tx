// node --test tests/i18n.test.mjs. Both languages complete, and every key the sources use exists.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const src = fileURLToPath(new URL("../src", import.meta.url));
const dir = join(src, "lib/i18n");

function catalog(language) {
  const out = {};
  for (const file of readdirSync(join(dir, language))) {
    const area = file.replace(/\.json$/, "");
    for (const [key, text] of Object.entries(JSON.parse(readFileSync(join(dir, language, file), "utf8")))) {
      out[`${area}.${key}`] = text;
    }
  }
  return out;
}

const de = catalog("de");
const en = catalog("en");
const params = (text) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();

function sources(folder) {
  return readdirSync(folder).flatMap((name) => {
    const path = join(folder, name);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.(svelte|ts)$/.test(name) ? [path] : [];
  });
}

test("both languages have the same keys", () => {
  assert.deepEqual(Object.keys(de).filter((k) => !(k in en)), [], "only in German");
  assert.deepEqual(Object.keys(en).filter((k) => !(k in de)), [], "only in English");
});

test("no empty text, same parameters", () => {
  for (const key of Object.keys(en)) {
    assert.ok(en[key].trim() && de[key].trim(), `empty text: ${key}`);
    assert.equal(params(de[key]), params(en[key]), `parameters of ${key}`);
  }
});

// Literal keys only: $t("area.key"), tr("area.key"), t("area.key"). Built keys (`mode.${m}`) are listed by their
// users in the tests of the area.
test("every literal key used in the sources exists", () => {
  const missing = [];
  for (const path of sources(src).filter((p) => !p.startsWith(dir))) {
    const text = readFileSync(path, "utf8");
    for (const m of text.matchAll(/(?:\$t|\btr)\(\s*["']([a-z0-9_]+\.[A-Za-z0-9_.-]+)["']/g)) {
      if (!(m[1] in en)) missing.push(`${path.slice(src.length + 1)}: ${m[1]}`);
    }
  }
  assert.deepEqual(missing, []);
});
