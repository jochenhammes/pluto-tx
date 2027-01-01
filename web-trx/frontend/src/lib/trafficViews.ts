// What the aircraft panel shows per mode. ADS-L reports metres over the ellipsoid, ADS-B what aviation uses: feet, knots.
// Texts are keys of lib/i18n (area "traffic"); TrafficPanel translates them and hands the language to value().
import { bearingDeg, distanceKm, type LatLon } from "./geo";
import type { Format, Translate } from "./i18n";

export type TrafficAircraft = {
  label: string; heard_ms: number; position_ms: number | null; trail: [number, number, number][];
  lat?: number | null; lon?: number | null; track_deg?: number | null; heading_deg?: number | null; emergency?: string;
  category?: string; alt_m?: number | null; speed_mps?: number | null; climb_mps?: number | null; packets?: number;
  callsign?: string; icao?: string; alt_ft?: number | null; alt_type?: string; speed_kt?: number | null; vrate_fpm?: number | null;
  on_ground?: boolean; squawk?: string; messages?: number;
  symbol?: string; comment?: string; heard_via?: string | null; kind?: string; course_deg?: number | null; temperature_c?: number | null;
  humidity_pct?: number | null; pressure_hpa?: number | null;
};
export type TrafficI18n = { t: Translate; fmt: Format };
export type TrafficColumn = {
  titleKey: string; tooltipKey?: string;
  value: (a: TrafficAircraft, station: LatLon | null, now: number, i18n: TrafficI18n) => string;
};
export type TrafficView = {
  columns: TrafficColumn[]; rings: number[]; emptyKey: string; tagText: (a: TrafficAircraft, format?: Format) => string;
  countKey?: string; noticeKey?: string;
};

const num = (i18n: TrafficI18n, v: number | null | undefined, digits = 0, scale = 1): string =>
  v == null ? "" : i18n.fmt.num(v * scale, digits);
const signed = (i18n: TrafficI18n, v: number | null | undefined, digits = 1): string =>
  v == null ? "" : `${v > 0 ? "+" : ""}${i18n.fmt.num(v, digits)}`;
const whole = (v: number, format?: Format): string => (format ? format.num(v) : String(Math.round(v)));
const position = (a: TrafficAircraft): LatLon | null => (a.lat != null && a.lon != null ? [a.lat, a.lon] : null);
const distance: TrafficColumn = {
  titleKey: "traffic.col.distance",
  value: (a, station, _now, i) => { const p = position(a); return p && station ? num(i, distanceKm(station, p), 1) : ""; },
};
const bearing: TrafficColumn = {
  titleKey: "traffic.col.bearing",
  value: (a, station, _now, i) => { const p = position(a); return p && station ? num(i, bearingDeg(station, p)) : ""; },
};
const age: TrafficColumn = {
  titleKey: "traffic.col.age", value: (a, _s, now, i) => i.fmt.num(Math.max(0, Math.round((now - a.heard_ms) / 1000))),
};

export const ADSL_VIEW: TrafficView = {
  rings: [25, 50, 100],
  emptyKey: "traffic.empty.packets",
  tagText: (a, format) => (a.alt_m == null ? a.label : `${a.label} · ${whole(a.alt_m, format)} m`),
  columns: [
    { titleKey: "traffic.col.address", value: (a) => a.label },
    { titleKey: "traffic.col.category", value: (a) => a.category ?? "" },
    { titleKey: "traffic.col.altitude_ellipsoid", tooltipKey: "traffic.col.altitude_ellipsoid_help", value: (a, _s, _n, i) => num(i, a.alt_m) },
    { titleKey: "traffic.col.kmh", value: (a, _s, _n, i) => num(i, a.speed_mps, 0, 3.6) },
    { titleKey: "traffic.col.climb", value: (a, _s, _n, i) => signed(i, a.climb_mps) },
    { titleKey: "traffic.col.course", value: (a, _s, _n, i) => num(i, a.track_deg) },
    distance, bearing, age,
    { titleKey: "traffic.col.packets", value: (a, _s, _n, i) => i.fmt.num(a.packets ?? 0) },
  ],
};

const weather = (a: TrafficAircraft, i: TrafficI18n): string => [
  a.temperature_c == null ? "" : `${num(i, a.temperature_c)} °C`,
  a.humidity_pct == null ? "" : `${num(i, a.humidity_pct)} %`,
  a.pressure_hpa == null ? "" : `${num(i, a.pressure_hpa)} hPa`,
].filter(Boolean).join(" · ");

export const APRS_VIEW: TrafficView = {
  rings: [25, 50, 100, 200],
  countKey: "traffic.count.stations",
  noticeKey: "traffic.notice.aprs",
  emptyKey: "traffic.empty.packets",
  tagText: (a) => a.label,
  columns: [
    { titleKey: "traffic.col.callsign", value: (a) => a.label },
    { titleKey: "traffic.col.symbol", value: (a) => a.symbol ?? "" },
    { titleKey: "traffic.col.kind", value: (a) => a.kind ?? "" },
    { titleKey: "traffic.col.altitude_ft", value: (a, _s, _n, i) => num(i, a.alt_ft) },
    { titleKey: "traffic.col.knots", value: (a, _s, _n, i) => num(i, a.speed_kt) },
    { titleKey: "traffic.col.course", value: (a, _s, _n, i) => num(i, a.course_deg) },
    distance, bearing,
    { titleKey: "traffic.col.via", tooltipKey: "traffic.col.via_help", value: (a) => a.heard_via ?? "" },
    { titleKey: "traffic.col.comment", value: (a, _s, _n, i) => (a.kind === "weather" ? weather(a, i) : a.comment ?? "") },
    age,
    { titleKey: "traffic.col.packets", value: (a, _s, _n, i) => i.fmt.num(a.packets ?? 0) },
  ],
};

export const MESHCORE_VIEW: TrafficView = {
  rings: [25, 50, 100, 200],
  countKey: "traffic.count.nodes",
  noticeKey: "traffic.notice.meshcore",
  emptyKey: "traffic.empty.meshcore",
  tagText: (a) => a.callsign ?? a.label,
  columns: [
    { titleKey: "traffic.col.name", value: (a) => a.callsign ?? "" },
    { titleKey: "traffic.col.role", value: (a) => a.kind ?? "" },
    { titleKey: "traffic.col.key", value: (a) => a.icao?.slice(0, 12) ?? "" },
    distance, bearing,
    { titleKey: "traffic.col.via", value: (a) => a.heard_via ?? "" },
    age,
    { titleKey: "traffic.col.packets", value: (a, _s, _n, i) => i.fmt.num(a.packets ?? 0) },
  ],
};

export const ADSB_VIEW: TrafficView = {
  rings: [50, 100, 200, 400],
  emptyKey: "traffic.empty.adsb",
  tagText: (a, format) => `${a.callsign || a.label}${a.alt_ft == null ? "" : ` · ${whole(a.alt_ft, format)} ft`}`,
  columns: [
    { titleKey: "traffic.col.icao", value: (a) => a.label },
    { titleKey: "traffic.col.callsign", value: (a) => a.callsign ?? "" },
    { titleKey: "traffic.col.altitude_ft", tooltipKey: "traffic.col.altitude_ft_help",
      value: (a, _s, _n, i) => (a.alt_ft == null ? "" : `${num(i, a.alt_ft)}${a.alt_type === "gnss" ? " GNSS" : ""}`) },
    { titleKey: "traffic.col.knots", value: (a, _s, _n, i) => num(i, a.speed_kt) },
    { titleKey: "traffic.col.fpm", value: (a, _s, _n, i) => signed(i, a.vrate_fpm, 0) },
    { titleKey: "traffic.col.course", value: (a, _s, _n, i) => num(i, a.track_deg ?? a.heading_deg) },
    distance, bearing,
    { titleKey: "traffic.col.status",
      value: (a, _s, _n, i) => [a.on_ground ? i.t("traffic.on_ground") : "", a.emergency && a.emergency !== "none" ? a.emergency : "", a.squawk ?? ""].filter(Boolean).join(" ") },
    age,
    { titleKey: "traffic.col.messages", value: (a, _s, _n, i) => i.fmt.num(a.messages ?? 0) },
  ],
};
