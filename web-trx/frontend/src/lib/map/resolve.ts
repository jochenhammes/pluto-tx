// Where is a station? Pure functions, no DOM. Order (docs/UX_CONCEPT.md section 9): position it sent > locator >
// last locator known for the same callsign > country from the callsign prefix > not on the map.
import { bearingDeg, distanceKm, locatorCenter, type LatLon } from "../geo";
import { lookupPrefix } from "./prefixes";

export interface Station {
  id: string;
  label: string;
  call?: string;
  locator?: string;
  lat?: number;
  lon?: number;
  kind?: "normal" | "calling" | "selected";
}

export type PositionSource = "exact" | "locator" | "known" | "prefix";

export interface Position {
  lat: number;
  lon: number;
  source: PositionSource;
  iso?: string; // country, only for source "prefix"
}

/** callsign (see callKey) -> locator heard from it before */
export type KnownLocators = Record<string, string>;

// suffixes that say how a station operates, not who or where it is
const OPERATING_SUFFIX = /^(P|M|MM|AM|A|B|QRP|QRPP|LH|\d)$/;
const LOOKS_LIKE_CALL = /^(?=.*[A-Z])(?=.*\d)[A-Z0-9]{3,}$/;

/** "<dl1abc/p>" -> "DL1ABC", "EA8/DL1ABC/P" -> "EA8/DL1ABC": the key under which a locator is remembered. */
export function callKey(call: string): string {
  const parts = call.replace(/[<>]/g, "").trim().toUpperCase().split("/");
  while (parts.length > 1 && OPERATING_SUFFIX.test(parts[parts.length - 1])) parts.pop();
  return parts.join("/");
}

/** The part of a callsign that says where the station is, or null (at sea, in the air, not a callsign). */
export function prefixCall(call: string): string | null {
  const raw = call.replace(/[<>]/g, "").trim().toUpperCase().split("/");
  if (raw.slice(1).some((part) => part === "MM" || part === "AM")) return null;
  const parts = callKey(call).split("/");
  // "EA8/DL1ABC" and "DL1ABC/EA8": the short part is the place it operates from
  const place = parts.length > 1 ? parts.reduce((a, b) => (b.length < a.length ? b : a)) : parts[0];
  if (parts.length > 1) return /^[A-Z0-9]{1,4}$/.test(place) ? place : null;
  return LOOKS_LIKE_CALL.test(place) ? place : null;
}

/** Locator centre; "RR73" is the FT8 sign-off and would otherwise be a square near the North Pole. */
export function stationLocator(locator: string | undefined): LatLon | null {
  if (!locator || locator.trim().toUpperCase() === "RR73") return null;
  return locatorCenter(locator);
}

const inRange = (lat: unknown, lon: unknown): boolean =>
  typeof lat === "number" && typeof lon === "number" && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;

export function resolvePosition(station: Station, known: KnownLocators = {}): Position | null {
  if (inRange(station.lat, station.lon)) return { lat: station.lat!, lon: station.lon!, source: "exact" };
  const sent = stationLocator(station.locator);
  if (sent) return { lat: sent[0], lon: sent[1], source: "locator" };
  if (!station.call) return null;
  const before = stationLocator(known[callKey(station.call)]);
  if (before) return { lat: before[0], lon: before[1], source: "known" };
  const prefix = prefixCall(station.call);
  const hit = prefix ? lookupPrefix(prefix) : null;
  return hit ? { lat: hit.lat, lon: hit.lon, source: "prefix", iso: hit.iso } : null;
}

/** `known` plus the locators these stations sent; returns the same object if nothing is new. */
export function rememberLocators(known: KnownLocators, stations: Station[]): KnownLocators {
  let next = known;
  for (const s of stations) {
    if (!s.call || !stationLocator(s.locator)) continue;
    const key = callKey(s.call);
    const locator = s.locator!.trim().toUpperCase();
    // a four-character locator does not replace a six-character one of the same square
    if (next[key] === locator || next[key]?.startsWith(locator)) continue;
    next = { ...next, [key]: locator };
  }
  return next;
}

/** Distance (km) and bearing (degrees) from the own position, both rounded. */
export function distanceAndBearing(own: { lat: number; lon: number }, to: { lat: number; lon: number }): { km: number; deg: number } {
  const a: LatLon = [own.lat, own.lon];
  const b: LatLon = [to.lat, to.lon];
  return { km: Math.round(distanceKm(a, b)), deg: Math.round(bearingDeg(a, b)) % 360 };
}
