/** The one transmitter: device, tuning, mode parameters and what it is doing. */
import type { Js8AutoEvent, Js8AutoStatus, Js8InboxMsg } from "../Js8Panel.svelte";
import { DEFAULT_MODES } from "./receiver.svelte";
import type { DirSnapshot, Features, ModeOptions, Prepare, TxPower, TxSettings } from "./types";
import { prefs } from "./prefs.svelte";

type Dict = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

/** Modes where the operator holds PTT and audio goes out. */
export const VOICE_MODES = ["fm", "ssb", "lsb", "m17", "rade", "dmr", "dstar", "c4fm"];
/** Modes that send on slot boundaries. */
export const SLOT_MODES = ["ft8", "js8"];

export type Ft8Armed = { start_at: number; slot_utc: string; parity: string; repetition: number; of: number };
export type Js8Armed = { start_at: number; starts: number[]; frames: number; slot_utc: string; text?: string };
export type TxAudioStats = {
  buffer_ms: number; underruns: number; dropped_ms: number; audio_s: number; wall_s: number; max_gap_ms: number;
  final?: boolean;
};
export type JttyPreview = {
  text?: string; canonical?: string; frames?: number; duration_s?: number; substituted?: boolean; problem?: string;
};

export class Transmitter {
  deviceTypes = $state.raw<[string, string][]>([]);
  deviceType = $state("");
  connection = $state<string | null>(null);
  scanned = $state.raw<[string, string][]>([]);
  features = $state.raw<Features>({});
  mode = $state("fm");
  freqHz = $state(145_500_000);
  /** Form values per mode; what is sent with select_mode is built by paramsFor(). */
  params = $state<Record<string, Dict>>({
    fm: { deviation_hz: 2500, preemphasis: true, ctcss_hz: null, dcs: null },
    m17: { src_callsign: "", dst_callsign: "@ALL" },
    rade: { eoo: false },
    dstar: { ur: "CQCQCQ", rpt1: "", rpt2: "", suffix: "", text: "" },
    c4fm: { destination: "ALL", downlink: "", uplink: "", dgid: 0, narrow: false },
    pocsag: { ric: 1234567, text: "" },
    rtty: { mark_hz: 2125, shift_hz: 170, baud: 45.45, reverse: false, text: "" },
    psk31: { tone_hz: 2500, text: "" },
    digitext: { text: "", layout: "horizontal", zoom: 1, min_freq_hz: 4000 },
    ft8: { kind: "cq", dx_call: "", report_db: -10, free_text: "", offset_hz: 1500, slot: "any", drift_comp: true, repeat_count: 1 },
    js8: { kind: "cq", to: "", text: "", report_db: -10, submode: "normal", offset_hz: 1500, drift_comp: true },
    jtty: { text: "", tone_hz: 1500, drift_comp: true },
    aprs: { kind: "beacon", path: "WIDE1-1,WIDE2-1", symbol: "/-", comment: "", to: "", text: "" },
    meshcore: { preset: 0, kind: "advert", name: "", text: "", route: "direct", role: 1, channel: "Public", recipient: "", with_position: false },
  });
  gains = $state<Dict>({});
  power = $state.raw<TxPower | null>(null);
  settings = $state.raw<TxSettings | null>(null);
  keyed = $state(false);
  keyedAt = $state(0);
  /** PTT asked for, not yet confirmed by the hardware. */
  requested = $state(false);
  ft8Armed = $state.raw<Ft8Armed | null>(null);
  js8Armed = $state.raw<Js8Armed | null>(null);
  js8FramesSent = $state(0);
  ft8Text = $state("");
  js8Text = $state("");
  js8Frames = $state(0);
  js8DurationS = $state(0);
  js8Problem = $state("");
  jttyPreview = $state.raw<JttyPreview | null>(null);
  js8Auto = $state.raw<Js8AutoStatus | null>(null);
  js8AutoEvents = $state.raw<Js8AutoEvent[]>([]);
  js8Inbox = $state.raw<Js8InboxMsg[]>([]);
  aprsAutoAck = $state(false);
  aprsNotice = $state("");
  meshcoreSendInfo = $state<{ airtime_s: number; duty_used_s: number; duty_budget_s: number } | null>(null);
  prepare = $state.raw<Prepare>({ prepared: false, switching: null });
  /** After E-STOP the transmitter stays dark until it is set up again. */
  needsRearm = $state(false);
  error = $state("");
  latencyMs = $state<number | null>(null);
  audioStats = $state.raw<TxAudioStats | null>(null);
  compressorGrDb = $state<number | null>(null);
  /** What the server last got via select_mode (PTT sends pending form edits first). */
  lastSent = "";

  get connected(): boolean {
    return this.connection !== null;
  }
  /** A radio tuned by hand (AIOC), see Receiver.handTuned. */
  get handTuned(): boolean {
    return this.connected && this.features.tx_device_caps?.[this.deviceType]?.frequency_range_hz === null;
  }
  /** A transmitter that has to be prepared first (ESP32-S3), see Prepare. */
  get needsPrepare(): boolean {
    return this.connected && this.features.tx_device_caps?.[this.deviceType]?.prepare === true;
  }
  /** False while such a transmitter is not ready to send. */
  get prepared(): boolean {
    return !this.needsPrepare || (this.prepare.prepared && this.prepare.switching === null);
  }
  get modes(): string[] {
    return this.features.tx_device_modes?.[this.deviceType] ?? this.features.tx_modes ?? DEFAULT_MODES;
  }
  get voice(): boolean {
    return VOICE_MODES.includes(this.mode);
  }
  get armed(): boolean {
    return this.ft8Armed !== null || this.js8Armed !== null;
  }
  get busy(): boolean {
    return this.keyed || this.armed;
  }
  get ppm(): number {
    return Number(this.gains.freq_correction_ppm ?? 0);
  }

  paramsFor(mode: string): Dict {
    const p = this.params[mode];
    switch (mode) {
      case "fm":
        return { deviation_hz: p.deviation_hz, preemphasis: p.preemphasis, ctcss_hz: p.ctcss_hz === "" ? null : p.ctcss_hz, dcs: p.dcs || null };
      case "dmr": {
        const d = prefs.dmr;
        return { src_id: Math.round(Number(d.src_id) || 0), dst_id: Math.round(Number(d.dst_id) || 9), private: d.private,
          color_code: Math.round(Number(d.color_code)), alias: d.alias.trim() };
      }
      case "c4fm":
        return { ...p, dgid: Math.round(Number(p.dgid) || 0) };
      case "psk31":
        return { text: p.text, tone_hz: Number(p.tone_hz) };
      case "jtty":
        return { text: p.text, tone_hz: Number(p.tone_hz), drift_comp: p.drift_comp };
      case "meshcore":
        return { ...p, preset: Number(p.preset), role: Number(p.role) };
      case "ft8":
        return { ...p, report_db: Math.round(Number(p.report_db)), offset_hz: Number(p.offset_hz),
          repeat_count: Math.round(Number(p.repeat_count)) };
      case "js8":
        return { ...p, report_db: Math.round(Number(p.report_db)), offset_hz: Number(p.offset_hz) };
      case "ssb":
      case "lsb":
        return {};
      default:
        return p ? { ...p } : {};
    }
  }

  applySnapshot(tx: DirSnapshot, options: ModeOptions | null): void {
    this.connection = tx.connection ?? null;
    if (tx.device_type) this.deviceType = tx.device_type;
    if (tx.mode) this.mode = tx.mode;
    this.freqHz = tx.freq_hz;
    this.gains = { ...(tx.gains ?? {}) };
    const p = (tx.mode_params ?? {}) as Dict;
    if (tx.mode === "dmr") {
      // the ID stays as typed in this browser; the server's is taken over only if none was typed here
      if (!prefs.dmr.src_id && typeof p.src_id === "number") prefs.dmr.src_id = p.src_id;
    } else if (tx.mode && this.params[tx.mode]) {
      const known = Object.fromEntries(Object.entries(p).filter(([k]) => k in this.params[tx.mode!]));
      this.params[tx.mode] = { ...this.params[tx.mode], ...known };
    }
    this.keyed = !!tx.keyed;
    if (this.keyed && !this.keyedAt) this.keyedAt = Date.now();
    this.requested = false;
    // An armed series survives a page reload; its details come with the next *_armed.
    this.ft8Armed = tx.ft8_armed ? (this.ft8Armed ?? { start_at: 0, slot_utc: "…", parity: "", repetition: 0, of: 0 }) : null;
    this.js8Armed = tx.js8_armed ? (this.js8Armed ?? { start_at: 0, starts: [], frames: 0, slot_utc: "…" }) : null;
    this.prepare = tx.prepare ?? { prepared: false, switching: null };
    this.power = tx.power ?? null;
    this.settings = tx.settings ?? null;
    this.needsRearm = this.connected && !tx.mode;
    if (this.connected && tx.mode && options) this.lastSent = JSON.stringify([this.mode, this.paramsFor(this.mode)]);
  }

  applyDefaults(options: ModeOptions): void {
    if (options.ft8) this.params.ft8.offset_hz = options.ft8.tone_default_hz;
    if (options.js8) this.params.js8.offset_hz = options.js8.tone_default_hz;
    if (options.jtty) this.params.jtty.tone_hz = options.jtty.tone_default_hz;
    this.params.fm.deviation_hz = options.fm.deviation_default_hz;
    this.params.fm.preemphasis = options.fm.preemphasis_default;
  }
}
