/** One receiver (1 or 2): its device, tuning and everything it decodes. */
import type { Ft8Slot, Ft8Status, PocsagCall, RadeStatus } from "./types";
import type { Js8Message, Js8Period, Js8Status } from "../Js8Panel.svelte";
import type { JttyRow } from "../JttyPanel.svelte";
import type { TrafficAircraft } from "../trafficViews";
import type { MeshcoreChannel, MeshcoreMessage } from "../MeshcoreMessages.svelte";
import type { AprsMessage } from "../AprsMessages.svelte";
import { AdsbTraffic, AdslTraffic, AprsTraffic, MeshcoreTraffic } from "./traffic";
import type { DirSnapshot, DmrEntry, DmrSlot, DvCall, Features } from "./types";
import { appendPsk31 } from "./psk31";

type Dict = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

export const DEFAULT_MODES = ["fm", "ssb", "lsb", "m17", "pocsag"];
/** Modes that hold the tuner themselves: no frequency entry, no audio, room for the map. */
export const FIXED_TUNE_MODES = ["adsl", "adsb", "meshcore"];
export const SQUELCH_OFF = -120;
export const ZOOM_STEPS = [1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128];

export class Receiver {
  readonly n: number;
  constructor(n: number, private toLocalMs: (s: number) => number) {
    this.n = n;
    this.adslStore = new AdslTraffic(toLocalMs);
    this.adsbStore = new AdsbTraffic(toLocalMs);
    this.aprsStore = new AprsTraffic(toLocalMs);
    this.meshcoreStore = new MeshcoreTraffic(toLocalMs);
  }

  /** False: receiver 2 was not added. */
  exists = $state(false);
  deviceTypes = $state.raw<[string, string][]>([]);
  deviceType = $state("");
  /** Server's word: "" is a valid connection (auto), null means disconnected. */
  connection = $state<string | null>(null);
  scanned = $state.raw<[string, string][]>([]);
  features = $state.raw<Features>({});
  mode = $state("fm");
  freqHz = $state(145_500_000);
  /** The middle of the waterfall while it is dragged aside, else null; and how far from freqHz it can go
   * (0: not known yet). */
  viewCenterHz = $state<number | null>(null);
  viewReachHz = 0;
  /** RX parameters per mode, as last chosen or reported by the server. */
  params = $state<Record<string, Dict>>({
    fm: { deemphasis: true }, wfm: { stereo: true, deemphasis_us: 50 },
    rtty: { mark_hz: 2125, shift_hz: 170, baud: 45.45, reverse: false }, ft8: { decoder: "auto" },
    psk31: { tone_hz: 2500 },
    js8: { submode: "normal", decoder: "auto" }, jtty: { freq_hz: 1500, tolerance_hz: 50 }, meshcore: { preset: 0 },
  });
  gains = $state<Dict>({});
  rateLocked = $state<number | null>(null);
  paused = $state(false); // one device for both directions (HackRF, ESP32-S3): the transmitter has it
  loading = $state(false); // ESP32-S3: its firmware is being loaded
  levelDb = $state<number | null>(null);
  squelchOpen = $state(true);
  error = $state("");

  // -- decoders -------------------------------------------------------------------------------------------------
  rttyText = $state("");
  psk31Text = $state("");
  psk31Tone = $state<number | null>(null); // where the AFC listens
  pocsag = $state.raw<PocsagCall[]>([]);
  m17 = $state.raw<{ src: string; dst: string; time: string } | null>(null);
  rade = $state.raw<RadeStatus | null>(null);
  wfm = $state.raw<{ pilot: boolean; pilotKhz: number } | null>(null);
  ft8Slots = $state.raw<Ft8Slot[]>([]);
  ft8Status = $state.raw<Ft8Status | null>(null);
  js8Periods = $state.raw<Js8Period[]>([]);
  js8Messages = $state.raw<Js8Message[]>([]);
  js8Status = $state.raw<Js8Status | null>(null);
  jtty = $state.raw<JttyRow[]>([]);
  jttyDroppedS = $state(0);
  jttyError = $state("");
  private jttyRows = new Map<string, JttyRow>();
  dmrSlots = $state.raw<DmrSlot[]>([]);
  dmrMessages = $state.raw<DmrEntry[]>([]);
  dvCalls = $state.raw<DvCall[]>([]);
  dvMessages = $state.raw<(DmrEntry & { mode: string })[]>([]);
  /** The digital voice mode the server sees on the channel, whatever mode is selected. */
  dvDetected = $state<string | null>(null);
  adsl = $state.raw<TrafficAircraft[]>([]);
  adslStatus = $state.raw<{ channels: { channel_hz: number; packets: number; crc_failures: number }[] } | null>(null);
  adsb = $state.raw<TrafficAircraft[]>([]);
  adsbStatus = $state.raw<{ messages: number; corrected: number; crc_failures: number } | null>(null);
  aprs = $state.raw<TrafficAircraft[]>([]);
  aprsMessages = $state.raw<AprsMessage[]>([]);
  aprsFrames = $state(0);
  meshcore = $state.raw<TrafficAircraft[]>([]);
  meshcoreMessages = $state.raw<MeshcoreMessage[]>([]);
  meshcoreChannels = $state.raw<MeshcoreChannel[]>([]);
  meshcoreStatus = $state.raw<{ frames: number; invalid: number; hidden: number } | null>(null);
  meshcoreDecryptDm = $state(false);
  meshcoreShowUnverified = $state(false);
  meshcorePublicKey = $state("");

  private adslStore: AdslTraffic;
  private adsbStore: AdsbTraffic;
  private aprsStore: AprsTraffic;
  private meshcoreStore: MeshcoreTraffic;

  get connected(): boolean {
    return this.connection !== null;
  }
  /** A radio tuned by hand (AIOC): no waterfall and no tuning from here; freqHz is only what the operator noted. */
  get handTuned(): boolean {
    return this.connected && this.features.rx_device_caps?.[this.deviceType]?.frequency_range_hz === null;
  }
  get fixedTune(): boolean {
    return FIXED_TUNE_MODES.includes(this.mode);
  }
  get modes(): string[] {
    return this.features.rx_device_modes?.[this.deviceType] ?? this.features.rx_modes ?? DEFAULT_MODES;
  }
  get squelchDb(): number {
    return typeof this.gains.squelch_db === "number" ? this.gains.squelch_db : SQUELCH_OFF;
  }
  get ppm(): number {
    return Number(this.gains.freq_correction_ppm ?? 0);
  }

  /** A new server state for this receiver (hello, receiver_added). */
  load(state: Dict): void {
    this.exists = true;
    this.features = (state.features as Features) ?? {};
    this.deviceTypes = (state.device_types as { rx: [string, string][] } | undefined)?.rx ?? [];
    if (state.rx) this.applySnapshot(state.rx as DirSnapshot);
    if (!this.deviceTypes.some(([v]) => v === this.deviceType)) this.deviceType = this.deviceTypes[0]?.[0] ?? "";
    this.adsl = this.adslStore.load(state.adsl);
    this.adsb = this.adsbStore.load(state.adsb);
    this.aprs = this.aprsStore.load(state.aprs);
    this.aprsMessages = this.aprsStore.messages;
    this.meshcore = this.meshcoreStore.load(state.meshcore);
    this.meshcoreMessages = this.meshcoreStore.messages;
    this.meshcoreChannels = this.meshcoreStore.channels;
    this.meshcoreOptions({ ...(state.meshcore?.options as Dict), public_key: state.meshcore?.public_key });
    this.jttyRows.clear();
    this.jttyRowsTake((state.jtty?.messages as JttyRow[] | undefined) ?? []);
    this.dmrMessages = (state.dmr?.messages as DmrEntry[] | undefined) ?? [];
    this.dmrSlots = [];
    this.dvMessages = (state.dv?.messages as Receiver["dvMessages"] | undefined) ?? [];
    this.dvDetected = (state.dv?.detected as string | null | undefined) ?? null;
    this.dvCalls = [];
    this.error = "";
  }

  applySnapshot(s: DirSnapshot): void {
    this.connection = s.connection ?? null;
    if (s.device_type) this.deviceType = s.device_type;
    if (s.mode) this.mode = s.mode;
    this.freqHz = s.freq_hz;
    this.viewCenterHz = s.view_center_hz ?? null;
    this.gains = { ...(s.gains ?? {}) };
    this.rateLocked = s.rate_locked ?? null;
    this.paused = s.paused ?? false;
    this.loading = s.loading ?? false;
    if (s.mode && s.mode_params && s.mode in this.params) {
      this.params[s.mode] = { ...this.params[s.mode], ...(s.mode_params as Dict) };
    }
  }

  private jttyRowsTake(rows: JttyRow[]): void {
    for (const r of rows) this.jttyRows.set(r.id, r);
    this.jtty = [...this.jttyRows.values()];
  }

  private meshcoreOptions(e: Dict): void {
    this.meshcoreDecryptDm = e.decrypt_dm === true;
    this.meshcoreShowUnverified = e.show_unverified === true;
    if (typeof e.public_key === "string") this.meshcorePublicKey = e.public_key;
  }

  /** Redraws the lists that are only collected when packets arrive (called once a second). */
  flush(): void {
    if (this.adslStore.dirty) this.adsl = this.adslStore.list();
  }

  clearRtty(): void {
    this.rttyText = "";
  }
  clearPsk31(): void {
    this.psk31Text = "";
  }

  /** Decoder events of this receiver; true if the event was one of them. */
  decoderEvent(e: Dict, ackText: string): boolean {
    switch (e.event) {
      case "rx_level":
        this.levelDb = Number(e.level_db);
        this.squelchOpen = Boolean(e.squelch_open);
        return true;
      case "wfm_status":
        this.wfm = { pilot: Boolean(e.pilot), pilotKhz: Number(e.pilot_khz) };
        return true;
      case "rtty_text":
        this.rttyText = (this.rttyText + String(e.text)).slice(-20000);
        return true;
      case "psk31_text":
        this.psk31Text = appendPsk31(this.psk31Text, String(e.text));
        return true;
      case "psk31_status":
        this.psk31Tone = Number(e.tone_hz);
        return true;
      case "pocsag_message":
        if (e.direction === "rx") {
          this.pocsag = [...this.pocsag, {
            time: new Date().toISOString().slice(11, 19), ric: Number(e.ric), func: Number(e.function),
            text: String(e.text ?? ""), baud: Number(e.baud),
          }].slice(-100);
        }
        return true;
      case "m17_fields":
        if (e.src) this.m17 = { src: String(e.src), dst: String(e.dst ?? ""), time: new Date().toISOString().slice(11, 19) };
        return true;
      case "rade_status":
        this.rade = e as unknown as RadeStatus;
        return true;
      case "dmr_status":
        this.dmrSlots = e.slots as DmrSlot[];
        return true;
      case "dmr_message":
        this.dmrMessages = [...this.dmrMessages, e as unknown as DmrEntry].slice(-200);
        return true;
      case "dmr_cleared":
        this.dmrMessages = [];
        return true;
      case "dv_status":
        this.dvCalls = e.calls as DvCall[];
        return true;
      case "dv_message":
        this.dvMessages = [...this.dvMessages, e as unknown as Receiver["dvMessages"][number]].slice(-200);
        return true;
      case "dv_cleared":
        this.dvMessages = [];
        return true;
      case "dv_detected":
        this.dvDetected = (e.mode as string | null) ?? null;
        return true;
      case "adsl_packet":
        if (e.address_label) this.adslStore.packet(e);
        return true;
      case "adsl_status":
        this.adslStatus = e as unknown as Receiver["adslStatus"];
        return true;
      case "adsl_cleared":
        this.adslStore = new AdslTraffic(this.toLocalMs);
        this.adsl = [];
        return true;
      case "adsb_update":
        this.adsbStatus = e as unknown as Receiver["adsbStatus"];
        this.adsb = this.adsbStore.update(e);
        return true;
      case "adsb_cleared":
        this.adsbStore = new AdsbTraffic(this.toLocalMs);
        this.adsb = [];
        return true;
      case "aprs_update":
        this.aprsFrames = Number(e.frames_ok ?? 0);
        this.aprs = this.aprsStore.update(e);
        this.aprsMessages = this.aprsStore.messages;
        return true;
      case "aprs_sent":
        this.aprsStore.sent(e, ackText);
        this.aprsMessages = this.aprsStore.messages;
        return true;
      case "aprs_cleared":
        this.aprsStore.clear();
        this.aprs = [];
        this.aprsMessages = [];
        return true;
      case "meshcore_update":
        this.meshcoreStatus = e as unknown as Receiver["meshcoreStatus"];
        this.meshcore = this.meshcoreStore.update(e);
        this.meshcoreMessages = this.meshcoreStore.messages;
        return true;
      case "meshcore_sent":
        this.meshcoreStore.sent(e);
        this.meshcoreMessages = this.meshcoreStore.messages;
        return true;
      case "meshcore_channels":
        this.meshcoreChannels = e.channels as MeshcoreChannel[];
        return true;
      case "meshcore_options":
        this.meshcoreOptions(e);
        return true;
      case "meshcore_cleared":
        this.meshcoreStore.clear();
        this.meshcore = [];
        this.meshcoreMessages = [];
        return true;
      case "jtty_update":
        this.jttyDroppedS = Number(e.dropped_s ?? 0);
        this.jttyError = String(e.error ?? "");
        this.jttyRowsTake((e.messages ?? []) as JttyRow[]);
        return true;
      case "jtty_sent":
        this.jttyRowsTake((e.messages ?? []) as JttyRow[]);
        return true;
      case "jtty_cleared":
        this.jttyRows.clear();
        this.jtty = [];
        return true;
      case "js8_frames":
        this.js8Periods = [...this.js8Periods, e as unknown as Js8Period].slice(-120);
        return true;
      case "js8_message": {
        const m = e as unknown as Js8Message;
        this.js8Messages = [...this.js8Messages.filter((x) => x.id !== m.id), m].slice(-300);
        return true;
      }
      case "js8_status":
        this.js8Status = e as unknown as Js8Status;
        return true;
      case "ft8_slot": {
        const slot = e as unknown as Ft8Slot;
        // One entry per slot (also keys the list): a repeated slot replaces the old one.
        this.ft8Slots = [...this.ft8Slots.filter((s) => s.slot_start !== slot.slot_start), slot].slice(-40);
        return true;
      }
      case "ft8_status":
        this.ft8Status = e as unknown as Ft8Status;
        return true;
      default:
        return false;
    }
  }
}
