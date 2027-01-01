/** FT8 decodes as a list of stations: who sent, from where, and who calls us. */
import type { Ft8Decode, Ft8Slot } from "./types";
import { callKey, type KnownLocators, type Station } from "../map/resolve";

export interface Heard {
  decode: Ft8Decode;
  slot: Ft8Slot;
  key: string;
  call: string;
  /** Locator in this message, if it carried one. */
  locator: string;
  toMe: boolean;
  cq: boolean;
}

const LOCATOR = /^[A-R]{2}\d{2}$/;

export function locatorIn(text: string): string {
  const last = text.trim().split(/\s+/).pop() ?? "";
  return LOCATOR.test(last) && last !== "RR73" ? last : "";
}

/** Newest slot first. */
export function heardList(slots: Ft8Slot[], myCall: string): Heard[] {
  const me = myCall.toUpperCase();
  const out: Heard[] = [];
  for (let i = slots.length - 1; i >= 0; i--) {
    const slot = slots[i];
    slot.decodes.forEach((decode, j) => {
      const words = decode.text.split(/\s+/);
      out.push({
        decode, slot, key: `${slot.slot_start}-${j}`, call: decode.sender ?? "",
        locator: locatorIn(decode.text), toMe: !!me && words[0] === me, cq: words[0] === "CQ",
      });
    });
  }
  return out;
}

/** Locators heard from each call in these slots (newer ones win). */
export function knownLocators(slots: Ft8Slot[]): KnownLocators {
  const known: KnownLocators = {};
  for (const slot of slots) {
    for (const d of slot.decodes) {
      const locator = locatorIn(d.text);
      if (d.sender && locator) known[callKey(d.sender)] = locator;
    }
  }
  return known;
}

/** One entry per callsign, the newest message decides. */
export function stationsOf(heard: Heard[]): Station[] {
  const seen = new Map<string, Station>();
  for (const h of heard) {
    if (!h.call) continue;
    const key = callKey(h.call);
    const old = seen.get(key);
    if (old) {
      if (!old.locator && h.locator) old.locator = h.locator;
      continue;
    }
    seen.set(key, { id: key, label: h.call, call: h.call, locator: h.locator || undefined, kind: h.toMe ? "calling" : "normal" });
  }
  return [...seen.values()];
}
