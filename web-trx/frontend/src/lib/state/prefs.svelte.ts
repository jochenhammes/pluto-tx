/** What this browser remembers (localStorage): volumes, waterfall settings, data level, last devices, ... */

export type PrefLevel = "auto" | "full" | "eco" | "min";
export type View = "voice" | "text" | "slots" | "map" | "rec" | "log" | "devices" | "settings";
export type LastDevice = { type: string; connection: string };

export interface RxDisplay {
  floorDb: number;
  ceilingDb: number;
  auto: boolean;
  zoomIndex: number;
}

export interface Prefs {
  level: PrefLevel;
  volume: Record<number, number>; // 0..200 %
  mute: Record<number, boolean>;
  splitAudio: boolean; // RX 1 left, RX 2 right
  muteOnTx: boolean;
  pttMode: "hold" | "toggle";
  display: Record<number, RxDisplay>;
  devices: { rx1?: LastDevice; tx?: LastDevice; rx2?: LastDevice };
  view: View;
  activeRx: number;
  stacked: boolean;
  panelOpen: boolean;
  source: { kind: "device" | "file"; deviceId: string; processingById: Record<string, boolean>; gainDb: number; loop: boolean };
  /** DMR transmit parameters; the ID identifies the operator and stays in this browser. */
  dmr: { src_id: number; dst_id: number; private: boolean; color_code: number; alias: string };
}

const KEY = "webtrx.ui";
const display = (): RxDisplay => ({ floorDb: -100, ceilingDb: -20, auto: true, zoomIndex: 0 });

function defaults(): Prefs {
  return {
    level: "auto", volume: { 1: 100, 2: 100 }, mute: { 1: false, 2: false }, splitAudio: false, muteOnTx: true,
    pttMode: "hold", display: { 1: display(), 2: display() }, devices: {}, view: "voice", activeRx: 1,
    stacked: false, panelOpen: true,
    source: { kind: "device", deviceId: "", processingById: {}, gainDb: 0, loop: false },
    dmr: { src_id: 0, dst_id: 9, private: false, color_code: 1, alias: "" },
  };
}

function load(): Prefs {
  const base = defaults();
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || "{}") as Record<string, unknown>;
    for (const key of Object.keys(base) as (keyof Prefs)[]) {
      const value = saved[key];
      if (value === undefined || value === null || typeof value !== typeof base[key]) continue;
      (base as unknown as Record<string, unknown>)[key] =
        typeof value === "object" ? { ...(base[key] as object), ...(value as object) } : value;
    }
  } catch {
    /* no storage or garbage: defaults */
  }
  return base;
}

export const prefs: Prefs = $state(load());

export function savePrefs(): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs));
  } catch {
    /* ignore */
  }
}
