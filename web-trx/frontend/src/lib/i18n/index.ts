/**
 * Texts of the user interface (German and English).
 *
 * One JSON file per area and language: `de/<area>.json`, `en/<area>.json`, flat `"key": "text"` maps. A text is
 * addressed as `"<area>.<key>"`; `{name}` is replaced by a parameter. tests/i18n.test.mjs checks that both
 * languages have the same areas, keys and parameters, and that every key used in the sources exists.
 *
 * In components: `{$t("tx.ptt")}` -- `$t` is a store, so a language switch redraws (in runes and legacy
 * components alike). Numbers follow the language ($fmt), times are UTC. Radio terms and anything that goes on the
 * air are never translated.
 */
import { derived, get, writable } from "svelte/store";

export type Lang = "de" | "en";
export const LANGS: [Lang, string][] = [["de", "Deutsch"], ["en", "English"]];
export type Params = Record<string, string | number>;

const files = import.meta.glob<Record<string, string>>("./{de,en}/*.json", { eager: true, import: "default" });

const catalog: Record<Lang, Record<string, string>> = { de: {}, en: {} };
for (const [path, entries] of Object.entries(files)) {
  const [, language, area] = /\.\/(de|en)\/(.+)\.json$/.exec(path)!;
  for (const [key, text] of Object.entries(entries)) catalog[language as Lang][`${area}.${key}`] = text;
}

const STORAGE_KEY = "webtrx.lang";

function initialLang(): Lang {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === "de" || saved === "en") return saved;
  } catch {
    /* storage unavailable */
  }
  return (globalThis.navigator?.language ?? "de").toLowerCase().startsWith("de") ? "de" : "en";
}

export const lang = writable<Lang>(initialLang());
lang.subscribe((value) => {
  try {
    localStorage.setItem(STORAGE_KEY, value);
  } catch {
    /* ignore */
  }
  if (globalThis.document) document.documentElement.lang = value;
});

export function translate(language: Lang, key: string, params: Params = {}): string {
  const text = catalog[language][key] ?? catalog.en[key] ?? key;
  return text.replace(/\{(\w+)\}/g, (whole, name) => (name in params ? String(params[name]) : whole));
}

export type Translate = (key: string, params?: Params) => string;
export const t = derived(lang, (language): Translate => (key, params) => translate(language, key, params));
/** For code outside templates (notices, log lines): the text in the language of this moment. */
export const tr: Translate = (key, params) => translate(get(lang), key, params);
export const hasText = (key: string): boolean => key in catalog.en;

export interface Format {
  /** A number with exactly `digits` decimals. */
  num(value: number, digits?: number): string;
  /** A frequency in MHz. */
  mhz(hz: number, digits?: number): string;
  /** A frequency in Hz with thousands separators. */
  hz(hz: number): string;
  /** "HH:MM:SS" UTC of an epoch time in seconds. */
  utc(epochS: number): string;
  /** "dd.mm. HH:MM" / "mm/dd HH:MM", UTC. */
  utcDate(epochS: number): string;
}

function formatter(language: Lang): Format {
  const locale = language === "de" ? "de-DE" : "en-GB";
  const num = (value: number, digits = 0) =>
    value.toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const utc = (epochS: number) => new Date(epochS * 1000).toISOString().slice(11, 19);
  return {
    num,
    mhz: (hz, digits = 4) => num(hz / 1e6, digits),
    hz: (hz) => num(Math.round(hz)),
    utc,
    utcDate: (epochS) =>
      `${new Date(epochS * 1000).toLocaleDateString(locale, { day: "2-digit", month: "2-digit", timeZone: "UTC" })} ${utc(epochS).slice(0, 5)}`,
  };
}

export const fmt = derived(lang, formatter);
export const fmtNow = (): Format => formatter(get(lang));
