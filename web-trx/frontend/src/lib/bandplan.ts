// Amateur band plan, IARU Region 1 as used in Germany (DL), 160 m to 13 cm. Checked on 2027-01-01 against:
//  - HF: IARU Region 1 HF Band Plan, effective 16 Oct 2020
//    https://www.iaru-r1.org/wp-content/uploads/2021/06/hf_r1_bandplan.pdf
//  - 4 m, and the 23 cm repeater outputs at 1297.0-1297.5 MHz: IARU Region 1 VHF Handbook 10.03
//    https://www.iaru-r1.org/wp-content/uploads/2026/02/VHF_Handbook_V10_03_final.pdf
//  - 6 m (04/2026), 2 m (08/2017), 70 cm (05/2025), 23 cm (11/2011), 13 cm (06/2015): DARC band plans
//    https://www.darc.de/der-club/referate/vus/bandplaene/
// Where the plans name channel centres, a 23 cm repeater segment reaches half a channel (12.5 kHz) beyond them.
// A guide for the display, not a licence check: what may be sent where (bandwidth, power, national allocations, e.g.
// on 4 m) is the operator's to know. Neighbouring uses of the plans are merged into one segment each.

export type BandKind = "cw" | "ssb" | "digital" | "fm" | "repeater_in" | "repeater_out" | "beacon" | "sat" | "all";
export type BandSegment = { fromHz: number; toHz: number; kind: BandKind; labelKey: string };

// Per band: lower edge, then [upper edge, kind] of each segment, all in kHz. A segment starts where the one before ends.
const BANDS: [number, [number, BandKind][]][] = [
  [1810, [[1838, "cw"], [1843, "digital"], [2000, "ssb"]]], // 160 m
  [3500, [[3570, "cw"], [3600, "digital"], [3800, "ssb"]]], // 80 m
  [5351.5, [[5354, "cw"], [5366, "ssb"], [5366.5, "digital"]]], // 60 m
  [7000, [[7040, "cw"], [7053, "digital"], [7200, "ssb"]]], // 40 m
  [10100, [[10130, "cw"], [10150, "digital"]]], // 30 m
  [14000, [[14070, "cw"], [14099, "digital"], [14101, "beacon"], [14112, "digital"], [14350, "ssb"]]], // 20 m
  [18068, [[18095, "cw"], [18109, "digital"], [18111, "beacon"], [18120, "digital"], [18168, "ssb"]]], // 17 m
  [21000, [[21070, "cw"], [21149, "digital"], [21151, "beacon"], [21450, "ssb"]]], // 15 m
  [24890, [[24915, "cw"], [24929, "digital"], [24931, "beacon"], [24940, "digital"], [24990, "ssb"]]], // 12 m
  [28000, [ // 10 m
    [28070, "cw"], [28190, "digital"], [28225, "beacon"], [28300, "all"], [28320, "digital"], [29000, "ssb"],
    [29100, "all"], [29200, "fm"], [29300, "digital"], [29510, "sat"], [29520, "all"], [29590, "repeater_in"],
    [29620, "fm"], [29700, "repeater_out"],
  ]],
  [50000, [ // 6 m
    [50030, "beacon"], [50100, "cw"], [50300, "ssb"], [50400, "digital"], [50500, "beacon"], [51210, "all"],
    [51390, "repeater_in"], [51410, "all"], [51590, "fm"], [51810, "all"], [51990, "repeater_out"], [52000, "all"],
  ]],
  [70000, [[70100, "beacon"], [70250, "ssb"], [70500, "fm"]]], // 4 m
  [144000, [ // 2 m
    [144110, "cw"], [144150, "digital"], [144400, "ssb"], [144490, "beacon"], [144794, "all"], [144969, "digital"],
    [145194, "repeater_in"], [145206, "sat"], [145569, "fm"], [145794, "repeater_out"], [146000, "sat"],
  ]],
  [430000, [ // 70 cm
    [430400, "fm"], [432000, "repeater_in"], [432100, "cw"], [432400, "ssb"], [432490, "beacon"],
    [433000, "all"], [433600, "fm"], [433800, "digital"], [434000, "fm"], [435000, "all"], [438000, "sat"],
    [438187.5, "digital"], [439600, "repeater_out"], [439800, "digital"], [439987.5, "repeater_out"], [440000, "all"],
  ]],
  [1240000, [ // 23 cm
    [1242012.5, "all"], [1243262.5, "repeater_out"], [1260000, "all"], [1270000, "sat"], [1270012.5, "all"],
    [1271262.5, "repeater_in"], [1296000, "all"], [1296150, "cw"], [1296800, "ssb"], [1296994, "beacon"],
    [1297494, "repeater_out"], [1297981, "fm"], [1298012.5, "all"], [1298987.5, "repeater_out"], [1299750, "digital"],
    [1300000, "fm"],
  ]],
  [2320000, [ // 13 cm
    [2320150, "cw"], [2320800, "ssb"], [2321000, "beacon"], [2322000, "fm"], [2365000, "all"],
    [2370000, "repeater_out"], [2400000, "all"], [2450000, "sat"],
  ]],
];

const hz = (khz: number): number => Math.round(khz * 1000);

/** All segments, ascending and without overlap. */
export const SEGMENTS: readonly BandSegment[] = BANDS.flatMap(([start, parts]) =>
  parts.map(([to, kind], i) => ({
    fromHz: hz(i === 0 ? start : parts[i - 1][0]), toHz: hz(to), kind, labelKey: `bandplan.${kind}`,
  })));

/** The segments that reach into loHz..hiHz (a spectrum view), with their own edges, not cut to the range. */
export function segmentsIn(loHz: number, hiHz: number): BandSegment[] {
  return SEGMENTS.filter((s) => s.fromHz < hiHz && s.toHz > loHz);
}

// [from kHz, to kHz, offset Hz]: the first match counts, so the exceptions come before their band.
const OFFSETS: [number, number, number][] = [
  [28000, 29700, -100_000], // 10 m: RH1-RH8
  [50000, 52000, -600_000], // 6 m, DL (the Region 1 handbook also knows other offsets)
  [144000, 146000, -600_000], // 2 m
  [439800, 439987.5, -9_400_000], // 70 cm, digital voice and packet duplex
  [430000, 440000, -7_600_000], // 70 cm
  [1240000, 1243262.5, 28_000_000], // 23 cm, outputs next to link transmitters: the input is above
  [1296994, 1297494, -6_000_000], // 23 cm, RM0-RM19
  [1240000, 1300000, -28_000_000], // 23 cm
];

/**
 * Offset for working a repeater heard on freqHz: transmit frequency = freqHz + offset. The usual one of that part of
 * the band; 0 where the plans give none (HF below 10 m, 4 m, 13 cm). A repeater can differ, so it stays editable.
 */
export function defaultRepeaterOffsetHz(freqHz: number): number {
  return OFFSETS.find(([from, to]) => freqHz >= hz(from) && freqHz < hz(to))?.[2] ?? 0;
}
