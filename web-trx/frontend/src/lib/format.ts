/** Frequency text as the display shows and accepts it. */
export interface FreqChar {
  c: string;
  /** Hz one wheel step changes, 0 for separators. */
  step: number;
  /** Below 100 Hz: shown smaller. */
  fine: boolean;
}

export function formatMhz(hz: number, language: "de" | "en"): { chars: FreqChar[] } {
  const total = Math.max(0, Math.round(hz));
  const whole = String(Math.floor(total / 1e6));
  const frac = String(total % 1_000_000).padStart(6, "0");
  const chars: FreqChar[] = [...whole].map((c, i) => ({ c, step: 10 ** (whole.length - 1 - i) * 1e6, fine: false }));
  chars.push({ c: language === "de" ? "," : ".", step: 0, fine: false });
  [...frac].forEach((c, i) => chars.push({ c, step: 10 ** (5 - i), fine: i >= 4 }));
  return { chars };
}

/** "439,15", "439.150", "439150000", "439.150.000" (Hz), "145" (MHz). Null if it is no frequency. */
export function parseFrequency(input: string): number | null {
  const t = input.trim().replace(/\s|mhz|hz/gi, "");
  if (!/^[0-9.,]+$/.test(t)) return null;
  const dots = (t.match(/\./g) || []).length;
  const commas = (t.match(/,/g) || []).length;
  let hz: number;
  if (commas === 1) hz = Number(t.replace(/\./g, "").replace(",", ".")) * 1e6;
  else if (dots >= 2 || commas >= 2) hz = Number(t.replace(/[.,]/g, ""));
  else if (dots === 1) hz = Number(t) * 1e6;
  else {
    const n = Number(t);
    hz = n < 100_000 ? n * 1e6 : n;
  }
  return Number.isFinite(hz) && hz > 0 ? Math.round(hz) : null;
}
