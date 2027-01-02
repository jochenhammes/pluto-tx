/**
 * The page's state and what the operator does with it. The server's word counts: every display follows its
 * events, controls send requests and wait for them.
 */
import { checkSession, checkSessionOrNull, fetchTxLog, logout as apiLogout, type TxLogEntry } from "../auth";
import { AudioOut, type PlayerStats } from "../audioOut";
import { fmtNow, hasText, tr, type Params } from "../i18n";
import { AutoLevel } from "../net/levels";
import { RtcAudio, type RtcState } from "../net/rtc";
import { WebTrxClient, type ServerEvent } from "../net/ws";
import { Mic } from "./mic.svelte";
import { prefs, savePrefs, type LastDevice } from "./prefs.svelte";
import { FIXED_TUNE_MODES, Receiver, ZOOM_STEPS } from "./receiver.svelte";
import { SLOT_MODES, Transmitter, VOICE_MODES } from "./transmitter.svelte";
import type { Clip, Coupling, DirSnapshot, Level, Memory, ModeOptions, RecordMode, TxPower, TxSettings } from "./types";
import { stepped, tuneStepHz } from "../tuning";

type Dict = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

export type Direction = "rx" | "tx";
/** The four states of the transmitter (UX concept section 3). */
export type TxState = "safe" | "ready" | "armed" | "on";
export type Notice = { id: number; text: string; kind: "error" | "info" };

const PING_MS = 2000;
const PING_TIMEOUT_MS = 4000;

export class App {
  client = new WebTrxClient();
  audio = new AudioOut();
  rtc: RtcAudio;
  mic: Mic;
  rx: Record<number, Receiver>;
  tx = new Transmitter();

  authChecked = $state(false);
  authenticated = $state(false);
  wsConnected = $state(false);
  everConnected = $state(false);
  /** The first 'hello' of this connection arrived. */
  ready = $state(false);
  backend = $state("");
  webrtc = $state(false);
  rtcState = $state<RtcState>("off");
  audioOn = $state(false);
  audioStats = $state.raw<Record<number, PlayerStats>>({});
  modeOptions = $state.raw<ModeOptions | null>(null);
  coupling = $state<Coupling>({ configured: false, coupled: true, rx: 1, offset_hz: 0 });
  memories = $state.raw<Memory[]>([]);
  record = $state<Record<number, RecordMode>>({ 1: "off", 2: "off" });
  recordingAvailable = $state(false);
  clips = $state.raw<Clip[]>([]);
  /** Another browser has the transmitter. */
  txOther = $state(false);
  station = $state({ call: "", locator: "" });
  clockSynced = $state(true);
  serverOffsetS = 0;
  /** Server time, ticking. */
  now = $state(Date.now() / 1000);
  rttMs = $state<number | null>(null);
  linkLost = $state(false);
  level = $state<Level>("full");
  kbitS = $state<number | null>(null);
  txLog = $state.raw<TxLogEntry[]>([]);
  events = $state.raw<string[]>([]);
  notices = $state.raw<Notice[]>([]);
  /** Which receivers are on screen (set by the layout); the others send no waterfall. */
  visible = $state.raw<number[]>([1]);
  /** FT8 map over the waterfall, and the station chosen in list or map. */
  bigMap = $state(false);
  selectedStation = $state<string | null>(null);

  private noticeSeq = 0;
  private auto = new AutoLevel();
  private pingSent = 0;
  private pingAnswered = true;
  private sentLevel: Level | null = null;
  private sentView = "";
  private wsLostNotified = false;
  private pendingSelect = new Set<string>();
  private timers: ReturnType<typeof setInterval>[] = [];
  private bytesBefore = 0;

  constructor() {
    const toLocalMs = (serverS: number) => (serverS - this.serverOffsetS) * 1000;
    this.rx = { 1: new Receiver(1, toLocalMs), 2: new Receiver(2, toLocalMs) };
    this.rx[1].exists = true;
    this.rtc = new RtcAudio(
      (request, params) => this.client.request(request, params),
      (state) => (this.rtcState = state),
      (rx, stream) => this.audio.setStream(rx, stream),
    );
    this.mic = new Mic(this.client, () => this.rtc);
    this.mic.onEnded = (why) => {
      const held = this.tx.requested || this.tx.keyed;
      this.pttUp();
      if (why === "device_gone" && held) this.notify(tr("tx.source_gone"));
    };
    this.audio.onStats = (rx, s) => (this.audioStats = { ...this.audioStats, [rx]: s });
    this.client.onOpen = () => this.opened();
    this.client.onClose = (wasOpen, code) => this.closed(wasOpen, code);
    this.client.onEvent = (e) => this.handle(e);
    this.client.onSpectrum = (s) => this.onSpectrum(s.rx, s.row, s.centerHz, s.spanHz);
    this.client.onAudio = (a) => {
      if (this.audioOn) this.audio.push(a.rx, a.pcm16, a.sampleRateHz, a.channels);
    };
  }

  /** Set by the spectrum views: rows go straight to the canvas, not through the state. */
  spectrumSinks: Record<number, ((row: Float32Array, centerHz: number, spanHz: number) => void) | undefined> = {};
  private onSpectrum(rx: number, row: Float32Array, centerHz: number, spanHz: number): void {
    this.spectrumSinks[rx]?.(row, centerHz, spanHz);
  }

  // -- start, login ---------------------------------------------------------------------------------------------
  async start(): Promise<void> {
    this.timers.push(setInterval(() => this.tick(), 200), setInterval(() => this.everySecond(), 1000),
      setInterval(() => void this.ping(), PING_MS));
    void this.mic.refreshDevices();
    navigator.mediaDevices?.addEventListener?.("devicechange", () => void this.mic.refreshDevices());
    this.authenticated = (await checkSessionOrNull()) === true;
    this.authChecked = true;
    if (this.authenticated) this.connectWs();
  }

  async loggedIn(): Promise<void> {
    this.authenticated = true;
    this.connectWs();
  }

  async logout(): Promise<void> {
    this.client.close();
    await apiLogout();
    location.reload(); // simplest full reset of all client-side session state
  }

  private connectWs(): void {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    this.client.connect(`${proto}://${location.host}/ws`);
    void this.refreshTxLog();
  }

  async refreshTxLog(): Promise<void> {
    try {
      this.txLog = await fetchTxLog(50);
    } catch {
      /* server not reachable: keep the old one */
    }
  }

  private opened(): void {
    this.wsConnected = true;
    if (this.everConnected) this.notify(tr("app.reconnected"), "info");
    this.everConnected = true;
    this.wsLostNotified = false;
    this.pingAnswered = true;
  }

  private closed(wasOpen: boolean, code: number): void {
    this.wsConnected = false;
    this.ready = false;
    this.sentLevel = null;
    this.sentView = "";
    if (code === 4000) this.notify(tr("app.unresponsive"));
    // The server unkeys without mic audio anyway; locally just stop sending and wait for the next 'hello'.
    this.tx.requested = false;
    this.mic.release();
    this.rtc.close();
    this.audio.clearStreams();
    if (!this.wsLostNotified && this.everConnected) {
      this.notify(tr("app.lost"));
      this.wsLostNotified = true;
    }
    if (!wasOpen) {
      // Refused handshake = session gone (e.g. expired): back to the login.
      void checkSession().then((ok) => {
        if (ok === false && this.authenticated) {
          this.client.close();
          this.authenticated = false;
          this.notify(tr("app.session_expired"));
        }
      }).catch(() => {});
    }
  }

  // -- notices --------------------------------------------------------------------------------------------------
  notify(text: string, kind: Notice["kind"] = "error"): void {
    const id = ++this.noticeSeq;
    this.notices = [...this.notices.filter((n) => n.text !== text), { id, text, kind }].slice(-3);
    setTimeout(() => this.dismiss(id), kind === "error" ? 8000 : 4000);
  }
  dismiss(id: number): void {
    this.notices = this.notices.filter((n) => n.id !== id);
  }
  private log(line: string): void {
    this.events = [`${new Date().toISOString().slice(11, 19)} ${line}`, ...this.events].slice(0, 150);
  }

  /** The server's message in the operator's language where it has a code. */
  errorText(e: Dict): string {
    const key = `server.${String(e.code)}`;
    return e.code && hasText(key) ? tr(key, { ...(e.params as Params), message: String(e.message) }) : String(e.message);
  }

  // -- timers ---------------------------------------------------------------------------------------------------
  private tick(): void {
    this.now = Date.now() / 1000 + this.serverOffsetS;
  }

  private everySecond(): void {
    this.rx[1].flush();
    this.rx[2].flush();
    const bytes = this.client.bytesIn;
    this.kbitS = Math.round(((bytes - this.bytesBefore) * 8) / 1000);
    this.bytesBefore = bytes;
  }

  private async ping(): Promise<void> {
    if (!this.wsConnected) return;
    const now = performance.now();
    const timedOut = !this.pingAnswered && now - this.pingSent > PING_TIMEOUT_MS;
    this.linkLost = timedOut;
    const lossPercent = await this.rtc.lossPercent().catch(() => 0);
    this.auto.sample(Date.now(), { rttMs: this.rttMs ?? 0, lossPercent, timedOut });
    this.applyLevel();
    if (this.pingAnswered || timedOut) {
      this.pingSent = now;
      this.pingAnswered = false;
      this.client.request("ping", { t: now });
    }
  }

  applyLevel(): void {
    const level = prefs.level === "auto" ? this.auto.level : prefs.level;
    this.level = level;
    this.mic.level = level;
    if (this.ready && this.sentLevel !== level) {
      this.sentLevel = level;
      this.client.request("set_level", { level });
    }
  }

  /** Tells the server which waterfalls and audio this browser needs. */
  applyView(): void {
    if (!this.ready) return;
    const spectrum = this.visible;
    const audio = this.audioOn ? [1, 2].filter((n) => this.rx[n].exists && !prefs.mute[n] && prefs.volume[n] > 0) : [];
    const view = JSON.stringify({ spectrum, audio });
    if (view !== this.sentView) {
      this.sentView = view;
      this.client.request("view", { spectrum, audio });
    }
  }

  // -- events ---------------------------------------------------------------------------------------------------
  private handle(e: ServerEvent): void {
    const n = Number(e.rx ?? 1);
    const rx = this.rx[n] ?? this.rx[1];
    if (e.event === "hello") return this.hello(e);
    if (e.event === "pong") {
      this.rttMs = Math.round(performance.now() - Number(e.t));
      this.pingAnswered = true;
      this.linkLost = false;
      return;
    }
    if (rx.decoderEvent(e, tr("rx.ack"))) {
      if (e.event === "ft8_status" || e.event === "js8_status") {
        if (typeof e.clock_synced === "boolean") this.clockSynced = e.clock_synced;
      }
      if (e.event === "aprs_sent") {
        this.tx.aprsNotice = Number(e.early_s) > 0 ? tr("tx.aprs_early") : "";
        if (e.kind === "message") this.tx.params.aprs.text = "";
      }
      if (e.event === "meshcore_sent") {
        this.tx.meshcoreSendInfo = { airtime_s: Number(e.airtime_s), duty_used_s: Number(e.duty_used_s),
          duty_budget_s: Number(e.duty_budget_s) };
        if (e.kind !== "advert") this.tx.params.meshcore.text = "";
      }
      return;
    }
    if (e.event !== "tx_audio" || e.final) this.log(`${e.event} ${JSON.stringify(e)}`);
    const tx = this.tx;
    switch (e.event) {
      case "connected": {
        const key = e.direction === "tx" ? "tx" : `rx${n}`;
        if (e.direction === "tx") tx.connection ??= "";
        else {
          rx.connection ??= "";
          rx.viewCenterHz = null;
          rx.error = "";
        }
        if (this.pendingSelect.delete(key)) {
          if (e.direction === "tx") this.setupTx();
          else this.sendRxMode(n);
        }
        break;
      }
      case "disconnected":
        if (e.direction === "tx") {
          tx.connection = null;
          tx.ft8Armed = null;
          tx.js8Armed = null;
          tx.keyed = false;
          tx.requested = false;
          this.mic.release();
        } else {
          rx.connection = null;
          rx.levelDb = null;
          rx.loading = false;
        }
        break;
      case "tuned":
        if (e.direction === "tx") tx.freqHz = Number(e.freq_hz);
        else {
          rx.freqHz = Number(e.freq_hz);
          rx.viewCenterHz = null;
        }
        break;
      case "view_center":
        rx.viewCenterHz = e.center_hz === null ? null : Number(e.center_hz);
        if (e.reach_hz) rx.viewReachHz = Number(e.reach_hz);
        break;
      case "mode":
        if (e.direction === "tx") {
          tx.mode = String(e.mode);
          if (e.mode === "ft8") tx.ft8Text = String(e.text ?? "");
          if (e.mode === "js8") {
            tx.js8Text = String(e.text ?? "");
            tx.js8Frames = Number(e.frames ?? 0);
            tx.js8DurationS = Number(e.duration_s ?? 0);
            tx.js8Problem = String(e.problem ?? "");
          }
        } else {
          rx.mode = String(e.mode);
          rx.error = "";
          rx.rade = null;
          rx.wfm = null;
          rx.dmrSlots = [];
          rx.dvCalls = [];
        }
        break;
      case "scanned": {
        const devices = Object.entries(e.devices as Record<string, string>);
        if (e.direction === "tx") tx.scanned = devices;
        else rx.scanned = devices;
        break;
      }
      case "espdr": {
        const switching = (e.switching as "rx" | "tx" | null) ?? null;
        tx.prepare = { prepared: e.prepared === true, switching };
        rx.loading = switching === "rx" && rx.deviceType === "espdr" && rx.connected;
        break;
      }
      case "rx_paused":
        rx.paused = e.paused === true;
        break;
      case "rx_rate_locked":
        rx.rateLocked = (e.value as number | null) ?? null;
        rx.gains.sample_rate = e.value ?? e.saved;
        break;
      case "rx_fft_zoom":
        rx.gains.fft_zoom = Number(e.value);
        prefs.display[n].zoomIndex = Math.max(0, ZOOM_STEPS.indexOf(Number(e.value)));
        break;
      case "rx_gain":
        rx.gains[`stage:${e.name}`] = e.value;
        break;
      case "tx_power":
        tx.power = e.available === false ? null : (e as unknown as TxPower); // false: no power control (AIOC)
        break;
      case "tx_settings":
        tx.settings = e.settings as TxSettings;
        break;
      case "station":
        this.applyStation(e as unknown as { call?: string; locator?: string });
        break;
      case "keyed":
        tx.keyed = true;
        tx.keyedAt = Date.now();
        tx.error = "";
        if (this.pttAt) tx.latencyMs = Math.round(performance.now() - this.pttAt);
        this.pttAt = 0;
        tx.requested = false;
        break;
      case "unkeyed":
        tx.keyed = false;
        tx.requested = false;
        this.mic.release();
        void this.refreshTxLog();
        break;
      case "estop":
        tx.aprsAutoAck = false;
        tx.keyed = false;
        tx.requested = false;
        tx.ft8Armed = null;
        tx.js8Armed = null;
        tx.needsRearm = true; // the backend drops the TX flowgraph on E-STOP
        this.mic.release();
        void this.refreshTxLog();
        break;
      case "tx_audio":
        tx.audioStats = e as unknown as Transmitter["audioStats"];
        tx.compressorGrDb = (e.compressor_gr_db as number | null) ?? null;
        break;
      case "tx_aborted":
        if (e.reason === "client_unresponsive") this.notify(tr("app.tx_aborted", { seconds: Number(e.timeout_s) }));
        break;
      case "ft8_armed":
        tx.ft8Armed = e as unknown as Transmitter["ft8Armed"];
        break;
      case "ft8_done":
        tx.ft8Armed = null;
        break;
      case "ft8_cancelled":
        tx.ft8Armed = null;
        if (e.reason === "error") tx.error = `FT8: ${String(e.message ?? "")}`;
        else if (e.reason !== "ptt_off") this.notify(tr("tx.series_cancelled", { reason: String(e.reason) }), "info");
        break;
      case "js8_armed":
        tx.js8Armed = e as unknown as Transmitter["js8Armed"];
        tx.js8FramesSent = 0;
        break;
      case "js8_frame":
        tx.js8FramesSent = Number(e.frame_no);
        break;
      case "js8_done":
        tx.js8Armed = null;
        break;
      case "js8_cancelled":
        tx.js8Armed = null;
        if (e.reason === "error") tx.error = `JS8: ${String(e.message ?? "")}`;
        else if (e.reason !== "ptt_off") this.notify(tr("tx.series_cancelled", { reason: String(e.reason) }), "info");
        break;
      case "js8_auto":
        tx.js8Auto = e as unknown as Transmitter["js8Auto"];
        break;
      case "js8_auto_event": {
        const a = e as unknown as Transmitter["js8AutoEvents"][number];
        tx.js8AutoEvents = [...tx.js8AutoEvents, a].slice(-50);
        if (a.type === "confirm") this.notify(tr("tx.js8_confirm", { text: String(a.text) }), "info");
        if (a.type === "watchdog") this.notify(tr("tx.js8_watchdog", { reason: String(a.reason) }), "info");
        if (a.type === "not_sent") this.notify(tr("tx.js8_not_sent", { reason: String(a.reason) }));
        if (a.type === "inbox") this.client.request("js8_auto", { action: "inbox" });
        break;
      }
      case "js8_inbox":
        tx.js8Inbox = (e.messages as Transmitter["js8Inbox"]) ?? [];
        break;
      case "jtty_preview":
        if (e.text === tx.params.jtty.text) tx.jttyPreview = e as unknown as Transmitter["jttyPreview"];
        break;
      case "aprs_auto_ack":
        tx.aprsAutoAck = e.enabled === true;
        if (e.reason === "operator_gone") tx.aprsNotice = tr("tx.aprs_ack_off");
        break;
      case "aprs_ack_result":
        tx.aprsNotice = e.sent ? tr("tx.aprs_ack_sent", { to: String(e.to) })
          : tr("tx.aprs_ack_failed", { to: String(e.to), reason: String(e.reason) });
        break;
      case "tx_owner":
        this.txOther = e.other === true;
        break;
      case "coupling":
        this.coupling = e as unknown as Coupling;
        break;
      case "receiver_added": {
        this.rx[n].load(e.state as Dict);
        this.takeZoom(n);
        const last = this.lastDevice("rx2");
        if (last && n === 2 && this.pendingSelect.has("add")) {
          this.pendingSelect.delete("add");
          this.connectDevice("rx", 2, last.type, last.connection);
        }
        break;
      }
      case "receiver_removed":
        this.rx[n].exists = false;
        this.rx[n].connection = null;
        if (prefs.activeRx === n) prefs.activeRx = 1;
        break;
      case "memories":
        this.memories = e.memories as Memory[];
        break;
      case "record":
        this.record[n] = e.mode as RecordMode;
        break;
      case "clips":
        this.clips = e.clips as Clip[];
        break;
      case "level":
        break;
      case "rtc_answer":
        void this.rtc.answer(String(e.sdp));
        break;
      case "error":
        this.serverError(e);
        break;
      default:
        break;
    }
  }

  private serverError(e: ServerEvent): void {
    const text = this.errorText(e);
    if (e.request === "rtc_offer") {
      this.rtc.fail();
      return;
    }
    this.notify(text);
    if (e.request === "set_station") this.stationEdit = { ...this.station };
    if (e.direction === "rx") this.rx[Number(e.rx ?? 1)].error = text;
    if (e.direction !== "rx" && (e.request === "tx_prepare" || e.code === "espdr_load_failed" || e.request === "ptt_on" || e.request === "select_mode" || e.request === "set_gain" || e.request === "connect")) {
      this.tx.error = text;
    }
    if (e.request === "ptt_on") {
      this.tx.requested = false;
      this.mic.release();
    }
    if (e.request === "connect") this.pendingSelect.delete(e.direction === "tx" ? "tx" : `rx${Number(e.rx ?? 1)}`);
  }

  private hello(e: ServerEvent): void {
    this.backend = String(e.backend);
    this.webrtc = e.webrtc === true;
    this.modeOptions = e.mode_options as ModeOptions;
    this.serverOffsetS = typeof e.server_time === "number" ? e.server_time - Date.now() / 1000 : 0;
    this.clockSynced = (e.features as Dict)?.ft8?.clock_synced ?? true;
    this.rx[1].load(e as Dict);
    const others = (e.receivers ?? {}) as Record<string, Dict>;
    if (others["2"]) this.rx[2].load(others["2"]);
    else {
      this.rx[2].exists = false;
      this.rx[2].connection = null;
    }
    const tx = this.tx;
    tx.features = (e.features as Transmitter["features"]) ?? {};
    tx.deviceTypes = (e.device_types as { tx: [string, string][] }).tx;
    tx.applyDefaults(this.modeOptions);
    tx.applySnapshot(e.tx as DirSnapshot, this.modeOptions);
    if (!tx.deviceTypes.some(([v]) => v === tx.deviceType)) tx.deviceType = tx.deviceTypes[0]?.[0] ?? "";
    this.applyStation(e.station as { call?: string; locator?: string });
    this.coupling = e.coupling as Coupling;
    this.memories = (e.memories as Memory[]) ?? [];
    this.record = { 1: "off", 2: "off", ...(e.record as Record<number, RecordMode>) };
    this.recordingAvailable = e.recording_available === true;
    this.clips = (e.clips as Clip[]) ?? [];
    this.txOther = e.tx_other === true;
    tx.aprsAutoAck = (e.aprs as Dict | undefined)?.auto_ack === true;
    this.takeZoom(1);
    this.takeZoom(2);
    if (!this.rx[2].exists && prefs.activeRx === 2) prefs.activeRx = 1;
    this.ready = true;
    this.applyLevel();
    this.applyView();
    if (tx.features.js8?.tx) {
      this.client.request("js8_auto", { action: "status" });
      this.client.request("js8_auto", { action: "inbox" });
    }
    if (this.webrtc && RtcAudio.supported) void this.rtc.start();
  }

  /** The server's zoom wins over what this browser had last. */
  private takeZoom(n: number): void {
    const zoom = Number(this.rx[n].gains.fft_zoom);
    if (this.rx[n].exists && zoom) prefs.display[n].zoomIndex = Math.max(0, ZOOM_STEPS.indexOf(zoom));
  }

  // -- station --------------------------------------------------------------------------------------------------
  stationEdit = $state({ call: "", locator: "" });
  private applyStation(s: { call?: string; locator?: string } | undefined): void {
    this.station = { call: s?.call ?? "", locator: s?.locator ?? "" };
    this.stationEdit = { ...this.station };
    const m17 = this.tx.params.m17;
    if (!m17.src_callsign && this.station.call) m17.src_callsign = this.station.call;
  }
  saveStation(): void {
    this.client.request("set_station", { ...this.stationEdit });
  }

  // -- devices --------------------------------------------------------------------------------------------------
  scan(direction: Direction, n: number, type: string): void {
    this.client.request("scan", { direction, rx: n, device_type: type });
  }
  connectDevice(direction: Direction, n: number, type: string, connection: string): void {
    const key = direction === "tx" ? "tx" : `rx${n}`;
    this.pendingSelect.add(key); // after "connected": start the flowgraph with the current mode
    if (direction === "tx") this.tx.deviceType = type;
    else this.rx[n].deviceType = type;
    const last: LastDevice = { type, connection };
    prefs.devices[direction === "tx" ? "tx" : n === 1 ? "rx1" : "rx2"] = last;
    savePrefs();
    this.client.request("connect", { direction, rx: n, device_type: type, connection });
  }
  disconnect(direction: Direction, n: number): void {
    this.client.request("disconnect", { direction, rx: n });
  }
  /** The device this browser used last, unless the server no longer offers that type. */
  lastDevice(slot: "rx1" | "rx2" | "tx"): LastDevice | undefined {
    const last = prefs.devices[slot];
    const types = slot === "tx" ? this.tx.deviceTypes : this.rx[1].deviceTypes;
    return last && types.some(([type]) => type === last.type) ? last : undefined;
  }
  /** The devices used last time in this browser, if they are not connected. */
  reconnectable(): boolean {
    return (!!this.lastDevice("rx1") && !this.rx[1].connected)
      || (!!this.lastDevice("tx") && !this.tx.connected && !this.txOther)
      || (!!this.lastDevice("rx2") && !this.rx[2].connected);
  }
  reconnect(): void {
    const rx1 = this.lastDevice("rx1"), tx = this.lastDevice("tx"), rx2 = this.lastDevice("rx2");
    if (rx1 && !this.rx[1].connected) this.connectDevice("rx", 1, rx1.type, rx1.connection);
    if (tx && !this.tx.connected && !this.txOther) this.connectDevice("tx", 1, tx.type, tx.connection);
    if (rx2 && !this.rx[2].connected) {
      if (this.rx[2].exists) this.connectDevice("rx", 2, rx2.type, rx2.connection);
      else {
        this.pendingSelect.add("add");
        this.addReceiver();
      }
    }
  }
  addReceiver(): void {
    this.client.request("rx_add", { rx: 2 });
  }
  removeReceiver(): void {
    prefs.devices.rx2 = undefined;
    this.client.request("rx_remove", { rx: 2 });
  }

  // -- receive --------------------------------------------------------------------------------------------------
  get active(): Receiver {
    return this.rx[prefs.activeRx]?.exists ? this.rx[prefs.activeRx] : this.rx[1];
  }
  tuneRx(n: number, hz: number): void {
    const rx = this.rx[n];
    rx.freqHz = hz;
    rx.viewCenterHz = null; // the newly tuned frequency is in the middle again
    this.client.request("tune", { direction: "rx", rx: n, freq_hz: hz }); // without a device: for the next connect
  }
  /** Shows the spectrum around hz while the receiver stays where it is; null: around its frequency again. */
  setViewCenter(n: number, hz: number | null): void {
    this.rx[n].viewCenterHz = hz;
    this.client.request("view_center", { direction: "rx", rx: n, center_hz: hz });
  }
  /** Arrow keys and tune buttons: `steps` raster points up or down, see tuning.ts. */
  stepTune(n: number, steps: number): void {
    const rx = this.rx[n];
    if ((rx.fixedTune && rx.connected) || rx.handTuned) return; // the mode tunes itself, or the operator does
    this.tuneRx(n, stepped(rx.freqHz, tuneStepHz(rx.mode), steps));
  }
  sendRxMode(n: number): void {
    const rx = this.rx[n];
    const p = rx.params[rx.mode] ?? {};
    const params = rx.mode === "jtty" ? { freq_hz: Math.round(Number(p.freq_hz)), tolerance_hz: Math.round(Number(p.tolerance_hz)) }
      : rx.mode === "wfm" ? { stereo: p.stereo, deemphasis_us: Number(p.deemphasis_us) }
      : rx.mode === "meshcore" ? { preset: Number(p.preset) } : rx.mode === "psk31" ? { tone_hz: Number(p.tone_hz) } : p;
    this.client.request("select_mode", { direction: "rx", rx: n, mode: rx.mode, params });
  }
  /** A mode button: receiver n listens in it, and the transmitter follows if it belongs to this receiver. */
  setMode(n: number, mode: string): void {
    const rx = this.rx[n];
    if (rx.modes.includes(mode)) {
      rx.mode = mode;
      if (rx.connected) this.sendRxMode(n);
    }
    if (this.coupling.rx === n) this.followTx(mode);
  }
  setRxGain(n: number, name: string, value: number | boolean | string): void {
    const v = typeof value === "boolean" ? Number(value) : value;
    this.rx[n].gains[name] = v;
    this.client.request("set_gain", { direction: "rx", rx: n, name, value: v });
  }
  setZoom(n: number, index: number): void {
    prefs.display[n].zoomIndex = index;
    if (this.rx[n].features.fft_zoom_max) this.setRxGain(n, "fft_zoom", ZOOM_STEPS[index]);
  }

  // -- transmit -------------------------------------------------------------------------------------------------
  /** Controls of the transmitter are usable by this browser. */
  get txControls(): boolean {
    return this.wsConnected && this.ready && !this.txOther;
  }
  get txState(): TxState {
    const tx = this.tx;
    if (tx.keyed) return "on";
    if (tx.requested || tx.armed) return "armed";
    if (this.txControls && tx.connected && tx.mode && !tx.needsRearm && tx.prepared) return "ready";
    return "safe";
  }
  /** The transmitter's mode follows the receiver it belongs to (if it can send that mode at all). */
  followTx(mode: string): void {
    const tx = this.tx;
    if (this.txOther || tx.busy || tx.requested || !tx.modes.includes(mode)) return;
    tx.mode = mode;
    this.followTone();
    if (tx.connected) this.sendTxMode();
  }
  /** PSK31 answers on the tone it was heard on. */
  private followTone(): void {
    const rx = this.rx[this.coupling.rx];
    if (this.tx.mode === "psk31" && rx?.mode === "psk31") this.tx.params.psk31.tone_hz = rx.params.psk31.tone_hz;
  }
  private setupTx(): void {
    this.tx.needsRearm = false;
    const wanted = this.rx[this.coupling.rx]?.mode ?? this.tx.mode;
    if (this.tx.modes.includes(wanted)) this.tx.mode = wanted;
    else if (!this.tx.modes.includes(this.tx.mode)) this.tx.mode = this.tx.modes[0];
    this.followTone();
    this.sendTxMode();
  }
  /** Nothing after an E-STOP: only rearm() (or a new connect) brings the transmitter back. */
  sendTxMode(): void {
    const tx = this.tx;
    if (tx.needsRearm) return;
    tx.error = "";
    const params = tx.paramsFor(tx.mode);
    tx.lastSent = JSON.stringify([tx.mode, params]);
    this.client.request("select_mode", { direction: "tx", mode: tx.mode, params });
  }
  rearm(): void {
    this.tx.needsRearm = false;
    this.sendTxMode();
  }
  /** A mode only the transmitter has (Waterfall Writer): on, or back to the receiver's mode. */
  toggleTxOnly(mode: string): void {
    const tx = this.tx;
    if (this.txOther || tx.busy || tx.requested) return;
    if (tx.mode !== mode) {
      tx.mode = mode;
      if (tx.connected) this.sendTxMode();
    } else {
      const rxMode = this.rx[this.coupling.rx]?.mode ?? "";
      this.followTx(tx.modes.includes(rxMode) ? rxMode : tx.modes[0]);
    }
  }
  /** Form edits only reach the server when a field loses focus: send them before keying. */
  commitTx(): void {
    const tx = this.tx;
    if (JSON.stringify([tx.mode, tx.paramsFor(tx.mode)]) !== tx.lastSent) this.sendTxMode();
  }
  tuneTx(hz: number): void {
    this.tx.freqHz = hz;
    this.client.request("tune", { direction: "tx", freq_hz: hz });
  }
  setTxGain(name: string, value: number | boolean): void {
    this.client.request("set_gain", { direction: "tx", name, value: typeof value === "boolean" ? Number(value) : value });
  }
  /** ESP32-S3: load the transmitter firmware (on), or give the board back to the receiver. */
  prepareTx(on: boolean): void {
    if (this.txOther || this.tx.busy || this.tx.requested) return;
    this.tx.error = "";
    this.client.request("tx_prepare", { direction: "tx", on });
  }
  takeTx(): void {
    this.client.request("tx_take");
  }

  private pttAt = 0;
  get canPtt(): boolean {
    return this.txState === "ready" && !this.linkLost;
  }
  async pttDown(): Promise<void> {
    const tx = this.tx;
    if (!VOICE_MODES.includes(tx.mode) || !this.canPtt) return;
    tx.requested = true;
    tx.error = "";
    this.pttAt = performance.now();
    this.commitTx();
    this.client.request("ptt_on");
    if (!(await this.mic.press())) {
      this.notify(this.mic.error === "no_file" ? tr("tx.no_file") : tr("tx.source_error", { error: this.mic.error }));
      this.pttUp();
    }
  }
  pttUp(): void {
    const tx = this.tx;
    if (!VOICE_MODES.includes(tx.mode)) return;
    this.mic.release();
    if (!tx.requested && !tx.keyed) return;
    tx.requested = false;
    this.client.request("ptt_off");
  }
  /** Text modes: one click sends. Slot modes: arms, a second call cancels. */
  send(): void {
    const tx = this.tx;
    if (SLOT_MODES.includes(tx.mode) && tx.armed) {
      this.client.request("ptt_off");
      return;
    }
    if (this.txState !== "ready" || this.linkLost) return;
    this.commitTx();
    this.client.request("ptt_on");
  }
  /** NOTAUS: from any browser, always. */
  estop(): void {
    this.client.request("estop");
    this.tx.requested = false;
    this.mic.close();
  }

  // -- coupling -------------------------------------------------------------------------------------------------
  couple(patch: Partial<Coupling>): void {
    this.client.request("couple", { ...this.coupling, ...patch });
  }
  /** "TX hierher": the transmitter takes over frequency, mode and offset of receiver n. */
  txHere(n: number): void {
    if (this.tx.busy) return;
    this.couple({ rx: n, coupled: true });
    this.followTx(this.rx[n].mode);
  }

  // -- memories, recording --------------------------------------------------------------------------------------
  applyMemory(m: Memory): void {
    const n = this.active.n;
    const rx = this.rx[n];
    // a memory without a tone means none: it must not keep the one set before
    if (m.mode === "fm") Object.assign(this.tx.params.fm, { ctcss_hz: null, dcs: null });
    if (this.tx.params[m.mode]) Object.assign(this.tx.params[m.mode], m.params);
    const psk31Retuned = m.mode === "psk31" && typeof m.params.tone_hz === "number";
    if (psk31Retuned) rx.params.psk31.tone_hz = m.params.tone_hz;
    if (m.mode === "dmr") Object.assign(prefs.dmr, m.params);
    if (this.coupling.rx === n && !this.txOther) this.couple({ coupled: true, offset_hz: m.offset_hz });
    if (!FIXED_TUNE_MODES.includes(m.mode)) {
      if (rx.mode !== m.mode) this.setMode(n, m.mode);
      else {
        if (psk31Retuned && rx.connected) this.sendRxMode(n);
        if (this.coupling.rx === n) this.followTx(m.mode);
      }
      this.tuneRx(n, m.freq_hz);
      // a radio tuned by hand does not follow a memory: say what to set
      if (rx.handTuned) this.notify(tr("view.radio_set", { mhz: fmtNow().mhz(m.freq_hz, 4) }), "info");
    } else {
      this.setMode(n, m.mode);
    }
    if (this.coupling.rx === n && this.tx.mode === m.mode && this.tx.connected && !this.txOther && !this.tx.busy) {
      this.sendTxMode();
    }
  }
  currentAsMemory(name: string): Memory {
    const rx = this.active;
    const mine = this.coupling.rx === rx.n;
    const params: Dict = {};
    if (rx.mode === "fm") {
      const p = this.tx.params.fm;
      Object.assign(params, { ctcss_hz: p.ctcss_hz === "" ? null : p.ctcss_hz, dcs: p.dcs || null, deviation_hz: p.deviation_hz });
    }
    if (rx.mode === "psk31") params.tone_hz = Number(rx.params.psk31.tone_hz);
    if (rx.mode === "dmr") {
      const d = prefs.dmr;
      Object.assign(params, { dst_id: d.dst_id, private: d.private, color_code: d.color_code });
    }
    if (rx.mode === "m17") params.dst_callsign = this.tx.params.m17.dst_callsign;
    if (rx.mode === "dstar" || rx.mode === "c4fm") Object.assign(params, this.tx.paramsFor(rx.mode));
    const offset = !mine ? 0 : this.coupling.coupled ? this.coupling.offset_hz : this.tx.freqHz - rx.freqHz;
    return { name, freq_hz: rx.freqHz, mode: rx.mode, offset_hz: offset, params,
      rx_device: rx.deviceType || undefined, tx_device: mine ? this.tx.deviceType || undefined : undefined };
  }
  saveMemory(memory: Memory): void {
    this.client.request("memory_save", { memory });
  }
  deleteMemory(id: string): void {
    this.client.request("memory_delete", { id });
  }
  setRecord(n: number, mode: RecordMode): void {
    this.client.request("record", { rx: n, mode });
  }
  deleteClip(file: string): void {
    this.client.request("clip_delete", { file });
  }

  // -- audio ----------------------------------------------------------------------------------------------------
  async toggleAudio(): Promise<void> {
    if (this.audioOn) {
      this.audioOn = false;
      this.audio.stop();
      this.audioStats = {};
    } else {
      this.audioOn = true;
      await this.audio.start();
    }
    this.applyView();
  }

  /** Volume, left/right and muting while transmitting (called from an effect). */
  applyVolumes(): void {
    const sending = this.tx.keyed && prefs.muteOnTx;
    for (const n of [1, 2]) {
      const volume = prefs.mute[n] || sending ? 0 : prefs.volume[n] / 100;
      this.audio.setVolume(n, volume);
      this.audio.setPan(n, prefs.splitAudio && this.rx[2].exists ? (n === 1 ? -1 : 1) : 0);
    }
  }
}

export const app = new App();
