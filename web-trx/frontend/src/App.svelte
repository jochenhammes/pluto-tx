<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import Waterfall from "./lib/Waterfall.svelte";
  import FreqInput from "./lib/FreqInput.svelte";
  import TrafficPanel from "./lib/TrafficPanel.svelte";
  import { ADSB_VIEW, ADSL_VIEW, APRS_VIEW, MESHCORE_VIEW, type TrafficAircraft } from "./lib/trafficViews";
  import MeshcoreMessages, { type MeshcoreChannel, type MeshcoreMessage } from "./lib/MeshcoreMessages.svelte";
  import AprsMessages, { type AprsMessage } from "./lib/AprsMessages.svelte";
  import { locatorCenter } from "./lib/geo";
  import RxDecoder, {
    type PocsagCall, type RadeStatus, type Ft8Slot, type Ft8Status, type Ft8Decode,
  } from "./lib/RxDecoder.svelte";
  import Js8Panel, { type Js8Message, type Js8Period, type Js8Status, type Js8AutoStatus, type Js8AutoEvent,
                    type Js8InboxMsg } from "./lib/Js8Panel.svelte";
  import Login from "./lib/Login.svelte";
  import { WebTrxClient, type ServerEvent, type SpectrumRow, type AudioChunk } from "./lib/ws";
  import { AudioPlayer, TxAudioInput, listAudioInputs, grantAudioInputs, decodeAudioFile, type TxSource,
           type PlayerStats } from "./lib/audio";
  import TxAudioSource from "./lib/TxAudioSource.svelte";
  import JttyPanel, { type JttyRow } from "./lib/JttyPanel.svelte";
  import { checkSession, checkSessionOrNull, logout as apiLogout, fetchTxLog, type TxLogEntry } from "./lib/auth";

  // Filled from the backend's "hello" event (SessionBackend.device_types()):
  // "sim" for SimBackend, pluto/hackrf/rtlsdr for GnuRadioBackend.
  let rxDeviceTypes: [string, string][] = [];
  let txDeviceTypes: [string, string][] = [];
  const MODE_LABELS: Record<string, string> = {
    fm: "FM", ssb: "SSB (USB)", lsb: "SSB (LSB)", m17: "M17", rade: "RADE",
    pocsag: "POCSAG", rtty: "RTTY", digitext: "Waterfall Writer", ft8: "FT8", js8: "JS8 (JS8Call)",
    wfm: "WFM (Rundfunk, Stereo)", adsl: "ADS-L (Luftfahrt, 868 MHz)", adsb: "ADS-B (Luftfahrt, 1090 MHz)", aprs: "APRS", meshcore: "MeshCore (LoRa)", jtty: "JTTY (WSJT-X)",
  };
  // Which modes exist comes from the backend (features.rx_modes/tx_modes:
  // e.g. RADE only where librade is installed).
  const DEFAULT_MODES = ["fm", "ssb", "lsb", "m17", "pocsag"];
  $: rxModes = (features.rx_device_modes?.[rxDeviceType] ?? features.rx_modes ?? DEFAULT_MODES).map((m) => [m, MODE_LABELS[m] ?? m] as [string, string]);
  $: if (rxModes.length && !rxModes.some(([m]) => m === rxMode)) rxMode = rxModes[0][0];
  // A radio carries only some modes (X6200: nothing that needs FM): the list follows the chosen device.
  $: txModes = (features.tx_device_modes?.[txDeviceType] ?? features.tx_modes ?? DEFAULT_MODES).map((m) => [m, MODE_LABELS[m] ?? m] as [string, string]);
  $: if (txModes.length && !txModes.some(([m]) => m === txMode)) txMode = txModes[0][0];
  // One-shot text modes: a single "send" click, the server renders the
  // whole transmission and unkeys on its own. Everything else takes the mic.
  // FT8: the click arms a series of slot-timed transmissions instead.
  // JS8: the click arms one message -- its frames go out in consecutive periods.
  const ONE_SHOT_MODES = ["pocsag", "rtty", "digitext", "ft8", "js8", "jtty", "aprs", "meshcore"];
  const isAudioMode = (mode: string) => !ONE_SHOT_MODES.includes(mode);

  let waterfall: Waterfall;
  const client = new WebTrxClient();
  const audioPlayer = new AudioPlayer();
  const mic = new TxAudioInput();

  let authChecked = false;
  let authenticated = false;
  let wsConnected = false;
  let backendName = "";
  let events: string[] = [];
  let txLog: TxLogEntry[] = [];

  // -- RX state --
  let rxDeviceType = "";
  let rxScanned: [string, string][] = [];
  let rxConnection = "";
  let rxConnected = false;
  let rxMode = "fm";
  let rxFreqHz = 432_500_000;
  let floorDb = -100;
  let ceilingDb = -20;
  let autoLevel = true;
  // Waterfall zoom/averaging/FFT size. With a backend that zooms itself
  // (features.fft_zoom_max, GnuRadioBackend) zoom is a real zoom-FFT on the
  // server; otherwise (SimBackend) the waterfall crops rows client-side.
  const ZOOM_STEPS = [1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128];
  let zoomIndex = 0;
  $: zoom = ZOOM_STEPS[zoomIndex] ?? 1;
  let features: {
    tx_device_modes?: Record<string, string[]>;
    rx_device_modes?: Record<string, string[]>;
    fft_zoom_max?: number; fft_avg_max?: number; fft_sizes?: number[]; map_tile_url?: string; rx_modes?: string[]; tx_modes?: string[];
    rx_sample_rates?: Record<string, number[]>;
    rx_gain?: Record<string, RxGainInfo>;
    rx_direct_sampling?: string[];
    rx_bands?: Record<string, [number, number]>;
    meshcore?: { presets: { name: string; frequency_hz: number; phy_verified: boolean }[] };
    ft8?: { tx: boolean; rx_backends: string[]; clock_synced: boolean };
    js8?: { tx: boolean; rx_backends: string[]; submodes: string[]; jsc: boolean; clock_synced: boolean };
  } = {};
  $: serverZoom = !!features.fft_zoom_max;
  $: zoomSteps = ZOOM_STEPS.filter((z) => z <= (features.fft_zoom_max ?? 8));
  let fftAvg = 1;
  // RX bandwidth (device sample rate, "" = device default) and oscillator
  // corrections in ppm, see radio_backend.PPM_RANGE.
  let rxSampleRate: number | "" = "";
  // RTL-SDR direct sampling (HF): off / i / q
  let rxDirectSampling = "off";
  // FT8 receive
  let rxFt8Decoder = "auto";
  let ft8Slots: Ft8Slot[] = [];
  // ADS-L aircraft: collected as packets arrive, drawn at most once per second (adslFlush below).
  const ADSL_TRAIL_POINTS = 200;
  const adslAircraft = new Map<string, TrafficAircraft>();
  let adslList: TrafficAircraft[] = [];
  let adslDirty = false;
  let adslStatus: { channels: { channel_hz: number; packets: number; crc_failures: number }[] } | null = null;
  // ADS-B: the server sends only what changed, once per second.
  // JTTY (backend jtty_update / jtty_sent / jtty_preview): a row per message, updated while its text grows
  interface JttyOptions {
    max_text_len: number; tone_range_hz: [number, number]; tone_default_hz: number; rx_freq_default_hz: number;
    tolerance_default_hz: number; tolerance_range_hz: [number, number]; dial_freqs_hz: number[];
  }
  let jttyOptions: JttyOptions | null = null;
  const jttyMessages = new Map<string, JttyRow>();
  let jttyList: JttyRow[] = [];
  let jttyDroppedS = 0;
  let jttyError = "";
  let rxJtty = { freq_hz: 1500, tolerance_hz: 50 };
  let jttyTx = { text: "", tone_hz: 1500, drift_comp: true };
  let jttyPreview: { text?: string; canonical?: string; frames?: number; duration_s?: number; substituted?: boolean; problem?: string } | null = null;
  let jttyPreviewTimer: ReturnType<typeof setTimeout> | null = null;
  // APRS (backend aprs_update / aprs_sent)
  const aprsStations = new Map<string, TrafficAircraft>();
  let aprsList: TrafficAircraft[] = [];
  let aprsMessages: AprsMessage[] = [];
  let aprsFrames = 0;
  let aprsAutoAck = false;
  let aprsNotice = "";
  let aprsTx = { kind: "beacon", path: "WIDE1-1,WIDE2-1", symbol: "/-", comment: "", to: "", text: "" };
  // MeshCore (backend meshcore_update / meshcore_sent)
  const meshcoreNodes = new Map<string, TrafficAircraft>();
  let meshcoreList: TrafficAircraft[] = [];
  let meshcoreMessages: MeshcoreMessage[] = [];
  let meshcoreChannels: MeshcoreChannel[] = [];
  let meshcoreStatus: { frames: number; invalid: number; hidden: number } | null = null;
  let meshcoreDecryptDm = false;
  let meshcoreShowUnverified = false;
  let meshcorePublicKey = "";
  let meshcoreSendInfo = "";
  let meshcoreRxPreset = 0;
  let rxRateLocked: number | null = null; // RX and TX both on a Pluto: they share one sample clock
  let meshcoreTx = { preset: 0, kind: "advert", name: "", text: "", route: "direct", role: 1, channel: "Public", recipient: "", with_position: false };
  const adsbAircraft = new Map<string, TrafficAircraft>();
  let adsbList: TrafficAircraft[] = [];
  let adsbStatus: { messages: number; corrected: number; crc_failures: number } | null = null;
  // Modes that hold the tuner themselves: no frequency entry, no audio, room for the map.
  const FIXED_TUNE_MODES = ["adsl", "adsb", "meshcore"];
  $: rxFixedTune = FIXED_TUNE_MODES.includes(rxMode);
  let ft8Status: Ft8Status | null = null;
  // JS8 receive (backend js8_frames / js8_message / js8_status)
  let rxJs8 = { submode: "normal", decoder: "auto" };
  let js8Periods: Js8Period[] = [];
  let js8Messages: Js8Message[] = [];
  let js8Status: Js8Status | null = null;
  // JS8 automation (backend js8_auto / js8_auto_event / js8_inbox, pluto-tx J9)
  let js8Auto: Js8AutoStatus | null = null;
  let js8AutoEvents: Js8AutoEvent[] = [];
  let js8Inbox: Js8InboxMsg[] = [];
  let clockSynced = true;
  // Slot clock: the server's time decides; serverOffsetS = server - browser.
  let serverOffsetS = 0;
  let nowS = Date.now() / 1000;
  setInterval(() => (nowS = Date.now() / 1000 + serverOffsetS), 200);
  $: slotPos = ((nowS % 15) + 15) % 15;
  $: slotEven = Math.floor(nowS / 15) % 2 === 0;
  $: utcNow = new Date(nowS * 1000).toISOString().slice(11, 19);
  let rxPpm = 0;
  let txPpm = 0;
  $: rxSampleRates = features.rx_sample_rates?.[rxDeviceType] ?? [];
  let fftSize = 2048;
  let wfAreaHeight = 420;
  let audioOn = false;
  let rxError = "";
  // Bottom area: one panel with tabs; its height is set by dragging the
  // divider above it (the waterfall takes the rest), kept per browser.
  type BottomTab = "rx" | "txlog" | "events";
  let bottomTab: BottomTab = "rx";
  const BOTTOM_DEFAULT_PX = 220;
  const BOTTOM_MIN_PX = 110;
  // The ADS-L map needs more room than a decoder list: a height of its own, kept separately.
  const ADSL_BOTTOM_DEFAULT_PX = 360; // leaves the RX controls and a usable waterfall on a 1000 px window
  let bottomHeight = BOTTOM_DEFAULT_PX;
  let adslBottomHeight = ADSL_BOTTOM_DEFAULT_PX;
  try {
    bottomHeight = Number(localStorage.getItem("webtrx.bottomHeight")) || BOTTOM_DEFAULT_PX;
    adslBottomHeight = Number(localStorage.getItem("webtrx.adslBottomHeight")) || ADSL_BOTTOM_DEFAULT_PX;
  } catch {
    /* storage unavailable: default height */
  }
  $: adslView = FIXED_TUNE_MODES.includes(rxMode) && bottomTab === "rx";
  $: shownBottomHeight = adslView ? clampBottom(adslBottomHeight) : bottomHeight;
  function clampBottom(px: number): number {
    // Keep at least ~260 px for header, RX controls and a usable waterfall.
    return Math.round(Math.max(BOTTOM_MIN_PX, Math.min(px, window.innerHeight - 260)));
  }
  function startResize(e: PointerEvent): void {
    const handle = e.currentTarget as HTMLElement;
    const startY = e.clientY;
    const startHeight = shownBottomHeight;
    const forAdsl = adslView;
    handle.setPointerCapture(e.pointerId);
    const move = (ev: PointerEvent) => {
      const px = clampBottom(startHeight - (ev.clientY - startY));
      if (forAdsl) adslBottomHeight = px;
      else bottomHeight = px;
    };
    const end = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", end);
      handle.removeEventListener("pointercancel", end);
      try {
        if (forAdsl) localStorage.setItem("webtrx.adslBottomHeight", String(adslBottomHeight));
        else localStorage.setItem("webtrx.bottomHeight", String(bottomHeight));
      } catch {
        /* ignore */
      }
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", end);
    handle.addEventListener("pointercancel", end);
  }
  function resetBottomHeight(): void {
    if (adslView) adslBottomHeight = ADSL_BOTTOM_DEFAULT_PX;
    else bottomHeight = BOTTOM_DEFAULT_PX;
    try {
      localStorage.removeItem(adslView ? "webtrx.adslBottomHeight" : "webtrx.bottomHeight");
    } catch {
      /* ignore */
    }
  }
  let rxAudioStats: PlayerStats | null = null;
  // RX volume: purely local to this browser (a gain node in the player),
  // remembered in localStorage.
  let volumePct = 100;
  try {
    volumePct = Number(localStorage.getItem("webtrx.volumePct") ?? 100) || 0;
  } catch {
    /* storage unavailable: default volume */
  }
  $: {
    audioPlayer.setVolume(volumePct / 100);
    try {
      localStorage.setItem("webtrx.volumePct", String(volumePct));
    } catch {
      /* ignore */
    }
  }
  // RX gain controls, built from what the device declares (features.rx_gain):
  // AGC mode (if any) plus one control per gain stage.
  type GainStage = {
    name: string; label: string; kind: "continuous_db" | "bool"; min: number; max: number;
    step: number; unit: string; default: number | boolean; controls_agc: boolean;
  };
  type RxGainInfo = { agc_modes: string[]; default_gain_mode: string | null; stages: GainStage[] };
  const AGC_LABELS: Record<string, string> = {
    manual: "Manuell", agc: "AGC", slow_attack: "AGC langsam", fast_attack: "AGC schnell", hybrid: "AGC hybrid",
  };
  // Squelch threshold (server side, gates the browser audio) and the channel
  // level it compares against (rx_level events). At or below SQUELCH_OFF: off.
  const SQUELCH_OFF = -120;
  let squelchDb = SQUELCH_OFF;
  let rxLevelDb: number | null = null;
  let squelchOpen = true;
  const LEVEL_MIN = -120;
  const LEVEL_MAX = 0;
  const levelPct = (db: number) => Math.max(0, Math.min(100, ((db - LEVEL_MIN) / (LEVEL_MAX - LEVEL_MIN)) * 100));
  let rxGainMode = "";
  let rxStageValues: Record<string, number | boolean> = {};
  $: rxGainInfo = features.rx_gain?.[rxDeviceType] ?? null;
  $: if (rxGainInfo) {
    if (!rxGainInfo.agc_modes.includes(rxGainMode)) rxGainMode = rxGainInfo.default_gain_mode ?? "";
    for (const st of rxGainInfo.stages) if (!(st.name in rxStageValues)) rxStageValues[st.name] = st.default;
  }
  function setRxGain(name: string, value: number | boolean | string): void {
    client.request("set_gain", { direction: "rx", name, value: typeof value === "boolean" ? Number(value) : value });
  }
  audioPlayer.onStats = (st) => (rxAudioStats = st);
  let rxDeemphasis = true;
  // WFM: stereo decoding and de-emphasis (changed live by the server), and what the decoder sees of the station.
  let rxWfmStereo = true;
  let rxWfmDeemph = 50;
  let wfmPilot: boolean | null = null;
  let wfmPilotKhz = 0;

  // Choice lists come from the backend's 'hello' (web_trx/modes.py), which
  // in turn is test-checked against pluto-tx's config -- no third
  // hardcoded copy of the CTCSS table or deviation choices here.
  interface FmOptions {
    deviation_choices_hz: number[];
    deviation_default_hz: number;
    preemphasis_default: boolean;
    deemphasis_default: boolean;
    ctcss_tones_hz: number[];
  }
  let fmOptions: FmOptions | null = null;
  interface RttyOptions {
    mark_hz_default: number; mark_hz_range: [number, number]; shift_hz_default: number;
    shift_hz_choices: number[]; baud_default: number; baud_choices: number[]; max_text_len: number;
  }
  interface DigitextOptions {
    layouts: string[]; zoom_range: [number, number]; min_freq_hz_range: [number, number];
    min_freq_hz_default: number; max_text_len: number;
  }
  let rttyOptions: RttyOptions | null = null;
  let digitextOptions: DigitextOptions | null = null;
  // RTTY settings, separately for RX (decoder) and TX
  let rxRtty = { mark_hz: 2125, shift_hz: 170, baud: 45.45, reverse: false };
  let txRtty = { mark_hz: 2125, shift_hz: 170, baud: 45.45, reverse: false };
  let rttyTxText = "CQ CQ DE DA2JH";
  let digitext = { text: "DA2JH", layout: "horizontal", zoom: 1, min_freq_hz: 4000 };
  let radeEoo = false;
  // FT8 transmit (backend web_trx/modes.py, ft8_series.py): manual QSO -- the
  // operator picks the message per series; the server builds the text from
  // the station data (preview in ft8TxText) and times it to the UTC slots.
  interface Ft8TxOptions {
    message_kinds: string[]; free_text_max: number; report_range_db: [number, number];
    tone_range_hz: [number, number]; tone_default_hz: number; slots: string[]; max_repeats: number;
  }
  const FT8_KIND_LABELS: Record<string, string> = {
    cq: "CQ", reply: "Antwort (Call + Locator)", report: "Rapport", r_report: "R + Rapport",
    rrr: "RRR", rr73: "RR73", "73": "73", free: "Freitext",
  };
  const FT8_SLOT_LABELS: Record<string, string> = { any: "nächster", even: "1. (:00/:30)", odd: "2. (:15/:45)" };
  let ft8Options: Ft8TxOptions | null = null;
  let ft8Tx = {
    kind: "cq", dx_call: "", report_db: -10, free_text: "", offset_hz: 1500, slot: "any",
    drift_comp: true, repeat_count: 1,
  };
  let ft8TxText = "";
  let ft8Armed: { start_at: number; slot_utc: string; parity: string; repetition: number; of: number } | null = null;
  $: ft8CountdownS = ft8Armed ? Math.max(0, Math.ceil(ft8Armed.start_at - nowS)) : 0;
  // JS8 transmit (backend web_trx/modes.py, js8_series.py): the server builds the message exactly as
  // JS8Call does (preview: js8TxText, js8TxFrames) and sends its frames in consecutive periods.
  interface Js8Options {
    submodes: string[]; rx_submodes: string[]; submode_default: string; period_s: Record<string, number>;
    bandwidth_hz: Record<string, number>; decoders: string[]; band_hz: [number, number]; message_kinds: string[];
    text_max: number; report_range_db: [number, number]; tone_range_hz: [number, number]; tone_default_hz: number;
    max_frames: number;
  }
  const JS8_KIND_LABELS: Record<string, string> = {
    cq: "CQ", hb: "Heartbeat", allcall: "@ALLCALL + Text", directed: "Text an Station", snr_query: "SNR?",
    snr_reply: "SNR-Rapport", ack: "ACK", free: "Freitext",
  };
  const JS8_SPEED_LABELS: Record<string, string> = {
    normal: "Normal (15 s)", fast: "Fast (10 s)", turbo: "Turbo (6 s)", slow: "Slow (30 s)", all: "alle vier",
  };
  let js8Options: Js8Options | null = null;
  let js8Tx = { kind: "cq", to: "", text: "", report_db: -10, submode: "normal", offset_hz: 1500, drift_comp: true };
  let js8TxText = "";
  let js8TxFrames = 0;
  let js8TxProblem = "";
  let js8Armed: { start_at: number; starts: number[]; frames: number; slot_utc: string; text?: string } | null = null;
  let js8FramesSent = 0;
  $: js8NextStart = js8Armed ? (js8Armed.starts?.[Math.min(js8FramesSent, js8Armed.starts.length - 1)] ?? js8Armed.start_at) : 0;
  $: js8CountdownS = js8Armed ? Math.max(0, Math.ceil(js8NextStart - nowS)) : 0;
  $: js8Period = js8Options?.period_s[rxJs8.submode === "all" ? "normal" : rxJs8.submode] ?? 15;
  $: js8PeriodPos = ((nowS % js8Period) + js8Period) % js8Period;
  let js8TxDurationS = 0;
  // What the receiver decoded (RxDecoder panel)
  let rttyRxText = "";
  let pocsagCalls: PocsagCall[] = [];
  let m17Caller: { src: string; dst: string; time: string } | null = null;
  let radeStatus: RadeStatus | null = null;

  // -- TX state --
  let txDeviceType = "";
  let txScanned: [string, string][] = [];
  let txConnection = "";
  let txConnected = false;
  let txMode = "fm";
  let txFreqHz = 432_500_000;
  let ctcssHz: number | "" = "";
  let fmDeviationHz = 2500;
  let fmPreemphasis = true;
  let srcCallsign = "";
  // Station data (backend web_trx/station.py): used by FT8 and as the M17
  // source callsign when that is still empty.
  let stationCall = "";
  let stationLocator = "";
  let stationSaved = { call: "", locator: "" }; // the server's value, restored after a refused edit
  $: adslStation = locatorCenter(stationSaved.locator);
  function applyStation(st: { call?: string; locator?: string } | undefined): void {
    stationSaved = { call: st?.call ?? "", locator: st?.locator ?? "" };
    stationCall = stationSaved.call;
    stationLocator = stationSaved.locator;
    if (!srcCallsign && stationCall) srcCallsign = stationCall;
  }
  function saveStation(): void {
    client.request("set_station", { call: stationCall, locator: stationLocator });
  }
  let dstCallsign = "@ALL";
  let ric = 1234567;
  let pocsagText = "DE DA2JH";
  let keyed = false;
  let micError = "";
  let pttHeld = false; // voice modes: mic audio is only sent while held
  let pttRequestedAt = 0;
  let keyLatencyMs: number | null = null;
  let txAudioStats: {
    buffer_ms: number; underruns: number; dropped_ms: number;
    audio_s: number; wall_s: number; max_gap_ms: number; final?: boolean;
  } | null = null;
  type TxPower = {
    label: string; unit: string; min: number; ceiling: number; value: number;
    max?: number; default_ceiling?: number;
    // further switchable stages, e.g. the HackRF's RF amp (+14 dB); off on every new connect
    secondary?: Array<{ name: string; label: string; kind: string; min: number; max: number; unit: string;
      value: number | boolean }>;
  };
  let txPower: TxPower | null = null;
  // FM/SSB audio processing (backend TX_SETTINGS in radio_backend.py);
  // null with a backend that has none (SimBackend).
  type TxSettings = {
    nf_gain: number; gate_enabled: boolean; gate_threshold_db: number;
    compressor_enabled: boolean; compressor_threshold_db: number; compressor_ratio: number;
    limiter_enabled: boolean; subtone_level_pct: number;
  };
  let txSettings: TxSettings | null = null;
  let micLevelDb = -90;
  let micMonitor = false; // mic open without keying, to set levels
  // TX audio source (docs/BROWSER_AUDIO.md): an input device of this computer or an audio file. The choice is
  // remembered in this browser (localStorage), a file is not.
  const SRC_KEY = "webtrx.txAudioSource";
  let srcKind: "device" | "file" = "device";
  let srcDevices: { deviceId: string; label: string }[] = [];
  let srcDeviceId = "";
  let srcProcessing = true;
  let srcProcessingById: Record<string, boolean> = {};
  let srcGainDb = 0;
  let srcLoop = false;
  let srcFile: AudioBuffer | null = null;
  let srcFileName = "";
  let srcFileError = "";
  let txSource: TxSource | null = null;      // the object TxAudioInput has open (same object = same source)
  try {
    const saved = JSON.parse(localStorage.getItem(SRC_KEY) || "{}");
    if (saved.kind === "device" || saved.kind === "file") srcKind = saved.kind;
    if (typeof saved.deviceId === "string") srcDeviceId = saved.deviceId;
    if (saved.processingById && typeof saved.processingById === "object") srcProcessingById = saved.processingById;
    if (typeof saved.gainDb === "number") srcGainDb = saved.gainDb;
    if (typeof saved.loop === "boolean") srcLoop = saved.loop;
  } catch {
    /* no storage (private window) or garbage: defaults */
  }
  srcProcessing = srcProcessingById[srcDeviceId] ?? true;
  mic.setGainDb(srcGainDb);
  let compressorGrDb: number | null = null;
  // After E-STOP the TX side stays dark until the operator re-arms it.
  let txNeedsRearm = false;
  let txError = "";
  // What the server last got via select_mode for TX -- PTT sends pending
  // field edits first (a field only fires "change" on blur, and the PTT
  // button deliberately doesn't take focus).
  let lastTxModeRequest = "";
  let pttStartCtxTime = 0;
  // Set when THIS client asked to connect: after "connected" it starts the
  // flowgraph with the selected mode (the real backend only builds it on
  // select_mode; without it the waterfall stays empty).
  const pendingModeSelect = { rx: false, tx: false };

  function log(line: string): void {
    events = [line, ...events].slice(0, 80);
  }

  // -- messages shown as banners below the header (errors, connection state) --
  type Notice = { id: number; text: string; kind: "error" | "info" };
  let notices: Notice[] = [];
  let noticeSeq = 0;
  function pushNotice(text: string, kind: Notice["kind"] = "error"): void {
    const id = ++noticeSeq;
    notices = [...notices.filter((n) => n.text !== text), { id, text, kind }].slice(-3);
    setTimeout(() => dismissNotice(id), kind === "error" ? 8000 : 3000);
  }
  function dismissNotice(id: number): void {
    notices = notices.filter((n) => n.id !== id);
  }

  let wsEverConnected = false;
  let wsLostNotified = false;
  client.onOpen = () => {
    wsConnected = true;
    if (wsEverConnected) pushNotice("Verbindung zum Server wiederhergestellt", "info");
    wsEverConnected = true;
    wsLostNotified = false;
    log("WS verbunden");
  };
  client.onClose = (wasOpen, code) => {
    wsConnected = false;
    if (code === 4000) {
      pushNotice("Verbindung getrennt: der Browser hat nicht mehr reagiert — eine laufende Aussendung wurde beendet");
    }
    // The server's watchdog unkeys a voice over without mic audio anyway;
    // locally just stop sending and wait for the fresh 'hello'.
    pttHeld = false;
    if (wasOpen) log("WS getrennt");
    if (!wsLostNotified && wsEverConnected) {
      pushNotice("Verbindung zum Server verloren — verbinde neu…");
      wsLostNotified = true;
    }
    if (!wasOpen) {
      // Refused handshake = session gone (e.g. expired) -> back to login.
      void checkSessionOrNull().then((ok) => {
        if (ok === false && authenticated) {
          client.close();
          authenticated = false;
          pushNotice("Sitzung abgelaufen — bitte neu anmelden");
        }
      });
    }
  };
  type DirSnapshot = { device_type: string | null; connection: string | null; mode: string | null;
    freq_hz: number; mode_params: Record<string, unknown>; power?: TxPower | null; settings?: TxSettings;
    gains?: Record<string, number>; ft8_armed?: boolean; js8_armed?: boolean; keyed?: boolean };

  // Take over the server's actual state -- another tab or a script may have
  // changed it, and the server (not this page) is what actually transmits.
  function applySnapshot(rx: DirSnapshot, tx: DirSnapshot): void {
    // "" is a valid connection (auto-detect, e.g. RTL-SDR/HackRF); only null means disconnected.
    rxConnected = rx.connection !== null && rx.connection !== undefined;
    if (rx.device_type) rxDeviceType = rx.device_type;
    if (rx.mode) rxMode = rx.mode;
    rxFreqHz = rx.freq_hz;
    const g = rx.gains || {};
    if (g.fft_zoom) zoomIndex = Math.max(0, ZOOM_STEPS.indexOf(g.fft_zoom));
    if (g.fft_avg) fftAvg = g.fft_avg;
    if (g.fft_size) fftSize = g.fft_size;
    rxRateLocked = (rx as { rate_locked?: number | null }).rate_locked ?? null;
    rxSampleRate = rxRateLocked ?? g.sample_rate ?? "";
    rxDirectSampling = (rx.gains as Record<string, unknown> | undefined)?.direct_sampling as string ?? "off";
    rxPpm = g.freq_correction_ppm ?? 0;
    const rawGains = (rx.gains ?? {}) as Record<string, unknown>;
    squelchDb = typeof rawGains.squelch_db === "number" ? rawGains.squelch_db : SQUELCH_OFF;
    if (typeof rawGains.gain_mode === "string") rxGainMode = rawGains.gain_mode;
    rxStageValues = {};
    for (const [k, v] of Object.entries(rawGains)) if (k.startsWith("stage:")) rxStageValues[k.slice(6)] = v as number | boolean;
    txPpm = tx.gains?.freq_correction_ppm ?? 0;
    txConnected = tx.connection !== null && tx.connection !== undefined;
    if (tx.device_type) txDeviceType = tx.device_type;
    if (tx.mode) txMode = tx.mode;
    txFreqHz = tx.freq_hz;
    const p = tx.mode_params || {};
    if (tx.mode === "pocsag") {
      if (p.ric !== undefined) ric = Number(p.ric);
      if (p.text !== undefined) pocsagText = String(p.text);
    }
    if (tx.mode === "m17") {
      if (p.src_callsign !== undefined) srcCallsign = String(p.src_callsign);
      if (p.dst_callsign !== undefined) dstCallsign = String(p.dst_callsign);
    }
    if (tx.mode === "fm") {
      ctcssHz = typeof p.ctcss_hz === "number" ? p.ctcss_hz : "";
      if (typeof p.deviation_hz === "number") fmDeviationHz = p.deviation_hz;
      if (typeof p.preemphasis === "boolean") fmPreemphasis = p.preemphasis;
    }
    if (rx.mode === "fm" && typeof rx.mode_params?.deemphasis === "boolean") rxDeemphasis = rx.mode_params.deemphasis;
    if (rx.mode === "wfm") {
      if (typeof rx.mode_params?.stereo === "boolean") rxWfmStereo = rx.mode_params.stereo;
      if (typeof rx.mode_params?.deemphasis_us === "number") rxWfmDeemph = rx.mode_params.deemphasis_us;
    }
    if (rx.mode === "rtty") rxRtty = { ...rxRtty, ...(rx.mode_params as typeof rxRtty) };
    if (rx.mode === "ft8" && typeof rx.mode_params?.decoder === "string") rxFt8Decoder = rx.mode_params.decoder;
    if (rx.mode === "meshcore" && typeof rx.mode_params?.preset === "number") meshcoreRxPreset = rx.mode_params.preset;
    if (rx.mode === "js8") rxJs8 = { ...rxJs8, ...(rx.mode_params as Partial<typeof rxJs8>) };
    if (rx.mode === "jtty") rxJtty = { ...rxJtty, ...(rx.mode_params as Partial<typeof rxJtty>) };
    if (tx.mode === "rtty") {
      const { text, ...rest } = p as typeof txRtty & { text?: string };
      txRtty = { ...txRtty, ...rest };
      if (typeof text === "string") rttyTxText = text;
    }
    if (tx.mode === "digitext") digitext = { ...digitext, ...(p as typeof digitext) };
    if (tx.mode === "rade" && typeof p.eoo === "boolean") radeEoo = p.eoo;
    if (tx.mode === "ft8") ft8Tx = { ...ft8Tx, ...(p as Partial<typeof ft8Tx>) };
    if (tx.mode === "js8") js8Tx = { ...js8Tx, ...(p as Partial<typeof js8Tx>) };
    if (tx.mode === "jtty") jttyTx = { ...jttyTx, ...(p as Partial<typeof jttyTx>) };
    js8Armed = tx.js8_armed ? (js8Armed ?? { start_at: 0, starts: [], frames: 0, slot_utc: "…" }) : null;
    // Keyed or not is the server's word too: after a reconnect (e.g. the server ended a transmission while
    // this page was frozen) a stale local "keyed" must not survive.
    keyed = !!tx.keyed;
    // An armed series survives a page reload; its details come with the next ft8_armed.
    ft8Armed = tx.ft8_armed ? (ft8Armed ?? { start_at: 0, slot_utc: "…", parity: "", repetition: 0, of: 0 }) : null;
    txPower = tx.power ?? null;
    txSettings = tx.settings ?? null;
    txNeedsRearm = txConnected && !tx.mode;
    if (txConnected && tx.mode) lastTxModeRequest = JSON.stringify([txMode, txModeParams()]);
  }

  client.onEvent = (e: ServerEvent) => {
    if (e.event === "hello") {
      backendName = String(e.backend);
      features = (e.features as typeof features) ?? {};
      if (features.js8?.tx) client.request("js8_auto", { action: "status" });
      if (typeof e.server_time === "number") serverOffsetS = e.server_time - Date.now() / 1000;
      clockSynced = features.ft8?.clock_synced ?? true;
      adslLoadSnapshot(e.adsl as { aircraft?: Record<string, unknown>[] } | undefined);
      adsbLoadSnapshot(e.adsb as { aircraft?: Record<string, unknown>[] } | undefined);
      meshcoreLoadSnapshot(e.meshcore as Record<string, unknown> | undefined);
      jttyMessages.clear();
      jttyTakeRows(((e.jtty as { messages?: JttyRow[] } | undefined)?.messages) ?? []);
      jttyOptions = (e.mode_options as { jtty?: JttyOptions }).jtty ?? null;
      aprsLoadSnapshot(e.aprs as { stations?: Record<string, unknown>[]; packets?: Record<string, unknown>[]; auto_ack?: boolean } | undefined);
      if (fmOptions === null) {
        fmOptions = (e.mode_options as { fm: FmOptions }).fm;
        fmDeviationHz = fmOptions.deviation_default_hz;
        fmPreemphasis = fmOptions.preemphasis_default;
        rxDeemphasis = fmOptions.deemphasis_default;
      }
      const opts = e.mode_options as { rtty?: RttyOptions; digitext?: DigitextOptions; ft8?: Ft8TxOptions; js8?: Js8Options };
      if (js8Options === null && opts.js8?.message_kinds) {
        js8Options = opts.js8;
        js8Tx.offset_hz = js8Options.tone_default_hz;
      }
      rttyOptions = opts.rtty ?? null;
      digitextOptions = opts.digitext ?? null;
      if (ft8Options === null && opts.ft8?.message_kinds) {
        ft8Options = opts.ft8;
        ft8Tx.offset_hz = ft8Options.tone_default_hz;
      }
      const types = e.device_types as { rx: [string, string][]; tx: [string, string][] };
      rxDeviceTypes = types.rx;
      txDeviceTypes = types.tx;
      if (!rxDeviceTypes.some(([v]) => v === rxDeviceType)) rxDeviceType = rxDeviceTypes[0]?.[0] ?? "";
      if (!txDeviceTypes.some(([v]) => v === txDeviceType)) txDeviceType = txDeviceTypes[0]?.[0] ?? "";
      applySnapshot(e.rx as DirSnapshot, e.tx as DirSnapshot);
      applyStation(e.station as { call?: string; locator?: string });
    }
    if (e.event === "connected") {
      if (e.direction === "rx") rxConnected = true;
      if (e.direction === "tx") txConnected = true;
      const dir = e.direction as "rx" | "tx";
      if (pendingModeSelect[dir]) {
        pendingModeSelect[dir] = false;
        if (dir === "rx") selectRxMode();
        else selectTxMode();
      }
    }
    if (e.event === "tuned") {
      if (e.direction === "rx") rxFreqHz = Number(e.freq_hz);
      if (e.direction === "tx") txFreqHz = Number(e.freq_hz);
    }
    if (e.event === "mode") {
      if (e.direction === "rx") rxMode = String(e.mode);
      if (e.direction === "tx") txMode = String(e.mode);
      if (e.direction === "tx" && e.mode === "ft8") ft8TxText = String(e.text ?? "");
      if (e.direction === "tx" && e.mode === "js8") {
        js8TxText = String(e.text ?? "");
        js8TxFrames = Number(e.frames ?? 0);
        js8TxDurationS = Number(e.duration_s ?? 0);
        js8TxProblem = String(e.problem ?? "");
      }
    }
    if (e.event === "ft8_armed") ft8Armed = e as unknown as typeof ft8Armed;
    if (e.event === "js8_armed") {
      js8Armed = e as unknown as typeof js8Armed;
      js8FramesSent = 0;
    }
    if (e.event === "js8_frame") js8FramesSent = Number(e.frame_no);
    if (e.event === "js8_done") js8Armed = null;
    if (e.event === "js8_cancelled") {
      js8Armed = null;
      if (e.reason === "error") txError = `JS8: ${String(e.message ?? "")}`;
      else if (e.reason !== "ptt_off") pushNotice(`JS8-Nachricht abgebrochen (${String(e.reason)})`, "info");
    }
    if (e.event === "js8_frames") js8Periods = [...js8Periods, e as unknown as Js8Period].slice(-120);
    if (e.event === "js8_message") {
      const m = e as unknown as Js8Message;
      js8Messages = [...js8Messages.filter((x) => x.id !== m.id), m].slice(-300);
    }
    if (e.event === "tx_aborted" && e.reason === "client_unresponsive") {
      pushNotice(`Aussendung beendet: kein Browser hat ${String(e.timeout_s)} s lang reagiert`);
    }
    if (e.event === "js8_auto") js8Auto = e as unknown as Js8AutoStatus;
    if (e.event === "js8_auto_event") {
      const ae = e as unknown as Js8AutoEvent;
      js8AutoEvents = [...js8AutoEvents, ae].slice(-50);
      if (ae.type === "confirm") pushNotice(`JS8-Automatik: senden? „${ae.text}“ (Reiter Automatik)`, "info");
      if (ae.type === "watchdog") pushNotice(`JS8-Automatik abgeschaltet: ${String(ae.reason)}`, "info");
      if (ae.type === "not_sent") pushNotice(`JS8-Automatik: nicht gesendet — ${String(ae.reason)}`);
      if (ae.type === "inbox") client.request("js8_auto", { action: "inbox" });
    }
    if (e.event === "js8_inbox") js8Inbox = (e.messages as Js8InboxMsg[]) ?? [];
    if (e.event === "js8_status") {
      js8Status = e as unknown as Js8Status;
      if (typeof js8Status.clock_synced === "boolean") clockSynced = js8Status.clock_synced;
    }
    if (e.event === "ft8_done") ft8Armed = null;
    if (e.event === "ft8_cancelled") {
      ft8Armed = null;
      if (e.reason === "error") txError = `FT8: ${String(e.message ?? "")}`;
      else if (e.reason !== "ptt_off") pushNotice(`FT8-Serie abgebrochen (${String(e.reason)})`, "info");
    }
    if (e.event === "tx_settings") txSettings = e.settings as TxSettings;
    if (e.event === "station") applyStation(e as { call?: string; locator?: string });
    if (e.event === "rtty_text") rttyRxText = (rttyRxText + String(e.text)).slice(-20000);
    if (e.event === "pocsag_message" && e.direction === "rx") {
      pocsagCalls = [...pocsagCalls, {
        time: new Date().toLocaleTimeString(), ric: Number(e.ric), func: Number(e.function),
        text: String(e.text ?? ""), baud: Number(e.baud),
      }].slice(-100);
    }
    if (e.event === "m17_fields" && e.src) {
      m17Caller = { src: String(e.src), dst: String(e.dst ?? ""), time: new Date().toLocaleTimeString() };
    }
    if (e.event === "rade_status") radeStatus = e as unknown as RadeStatus;
    if (e.event === "adsl_packet" && e.address_label) adslOnPacket(e);
    if (e.event === "adsl_status") adslStatus = e as unknown as typeof adslStatus;
    if (e.event === "meshcore_update") meshcoreOnUpdate(e);
    if (e.event === "meshcore_sent") meshcoreOnSent(e);
    if (e.event === "meshcore_channels") meshcoreChannels = e.channels as MeshcoreChannel[];
    if (e.event === "meshcore_options") meshcoreOnOptions(e);
    if (e.event === "meshcore_cleared") {
      meshcoreNodes.clear();
      meshcoreList = [];
      meshcoreMessages = [];
    }
    if (e.event === "rx_rate_locked") {
      rxRateLocked = (e.value as number | null) ?? null;
      rxSampleRate = rxRateLocked ?? (e.saved as number | undefined) ?? "";
    }
    if (e.event === "jtty_update") {
      jttyDroppedS = Number(e.dropped_s ?? 0);
      jttyError = String(e.error ?? "");
      jttyTakeRows((e.messages ?? []) as JttyRow[]);
    }
    if (e.event === "jtty_sent") jttyTakeRows((e.messages ?? []) as JttyRow[]);
    if (e.event === "jtty_preview" && e.text === jttyTx.text) jttyPreview = e as typeof jttyPreview;
    if (e.event === "jtty_cleared") {
      jttyMessages.clear();
      jttyList = [];
    }
    if (e.event === "aprs_update") aprsOnUpdate(e);
    if (e.event === "aprs_sent") aprsOnSent(e);
    if (e.event === "aprs_auto_ack") {
      aprsAutoAck = e.enabled === true;
      if (e.reason === "operator_gone") aprsNotice = "Automatisch bestätigen wurde ausgeschaltet: kein Browser verbunden.";
    }
    if (e.event === "aprs_ack_result") {
      aprsNotice = e.sent ? `Bestätigung an ${e.to} gesendet.` : `Bestätigung an ${e.to} nicht gesendet: ${e.reason}`;
    }
    if (e.event === "aprs_cleared") {
      aprsStations.clear();
      aprsList = [];
      aprsMessages = [];
      aprsNotice = "";
    }
    if (e.event === "adsb_update") adsbOnUpdate(e);
    if (e.event === "adsb_cleared") {
      adsbAircraft.clear();
      adsbList = [];
    }
    if (e.event === "rx_fft_zoom") zoomIndex = Math.max(0, ZOOM_STEPS.indexOf(Number(e.value)));
    if (e.event === "rx_gain") rxStageValues = { ...rxStageValues, [String(e.name)]: e.value as number | boolean };
    if (e.event === "adsl_cleared") {
      adslAircraft.clear();
      adslDirty = true;
      adslFlush();
    }
    if (e.event === "ft8_slot") {
      const slot = e as unknown as Ft8Slot;
      // One entry per slot (also keys the table): a repeated slot replaces the old one.
      ft8Slots = [...ft8Slots.filter((s) => s.slot_start !== slot.slot_start), slot].slice(-40);
    }
    if (e.event === "ft8_status") {
      ft8Status = e as unknown as Ft8Status;
      if (typeof ft8Status.clock_synced === "boolean") clockSynced = ft8Status.clock_synced;
    }
    if (e.event === "rx_level") {
      rxLevelDb = Number(e.level_db);
      squelchOpen = Boolean(e.squelch_open);
      return; // 5x per second -- not worth an event-log line
    }
    if (e.event === "wfm_status") {
      wfmPilot = Boolean(e.pilot);
      wfmPilotKhz = Number(e.pilot_khz);
      return; // once a second and on every change -- not worth an event-log line
    }
    if (e.event === "mode" && e.direction === "rx") {
      radeStatus = null;
      wfmPilot = null;
    }
    if (e.event === "disconnected") {
      if (e.direction === "rx") rxConnected = false;
      if (e.direction === "tx") {
        txConnected = false;
        ft8Armed = null;
        js8Armed = null;
      }
    }
    if (e.event === "scanned") {
      const devices = Object.entries(e.devices as Record<string, string>);
      if (e.direction === "rx") rxScanned = devices;
      if (e.direction === "tx") txScanned = devices;
    }
    if (e.event === "tx_power") txPower = e as unknown as TxPower;
    if (e.event === "tx_audio") {
      txAudioStats = e as unknown as typeof txAudioStats;
      compressorGrDb = (e.compressor_gr_db as number | null) ?? null;
    }
    if (e.event === "error") {
      pushNotice(String(e.message));
      if (e.request === "set_station") {
        stationCall = stationSaved.call;
        stationLocator = stationSaved.locator;
      }
      if (e.direction === "rx") rxError = String(e.message);
    }
    if (e.event === "connected" && e.direction === "rx") rxError = "";
    if (e.event === "mode" && e.direction === "rx") rxError = "";
    if (e.event === "error" && e.direction !== "rx" && (e.request === "ptt_on" || e.request === "select_mode" || e.request === "set_gain")) {
      txError = String(e.message);
      if (e.request === "ptt_on") pttHeld = false;
    }
    if (e.event === "keyed") {
      keyed = true;
      txError = "";
      if (pttRequestedAt) keyLatencyMs = Math.round(performance.now() - pttRequestedAt);
      pttRequestedAt = 0;
    }
    if (e.event === "unkeyed") {
      keyed = false;
      void refreshTxLog();
    }
    if (e.event === "estop") {
      aprsAutoAck = false;
      keyed = false;
      ft8Armed = null;
      js8Armed = null;
      txNeedsRearm = true; // the backend drops the TX flowgraph on E-STOP
      void refreshTxLog();
    }
    if (e.event !== "tx_audio" || e.final) log(`${e.event} ${JSON.stringify(e)}`);
  };
  client.onSpectrum = (s: SpectrumRow) => waterfall?.enqueueRow(s.row, s.centerHz, s.spanHz);
  client.onAudio = (a: AudioChunk) => {
    if (audioOn) audioPlayer.push(a.pcm16, a.sampleRateHz, a.channels);
  };

  function connectWs(): void {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    client.connect(`${proto}://${location.host}/ws`);
  }

  async function refreshTxLog(): Promise<void> {
    txLog = await fetchTxLog(20);
  }

  async function handleLoginSuccess(): Promise<void> {
    authenticated = true;
    connectWs();
    await refreshTxLog();
  }

  async function doLogout(): Promise<void> {
    client.close();
    await apiLogout();
    location.reload(); // simplest full reset of all client-side session state
  }

  async function refreshAudioInputs(): Promise<void> {
    try {
      srcDevices = await listAudioInputs();
    } catch {
      srcDevices = [];
    }
    // the chosen input went away while it is in use: PTT off, never keep transmitting on another input
    if (srcKind === "device" && srcDeviceId && mic.isActive && !srcDevices.some((d) => d.deviceId === srcDeviceId)) {
      audioSourceGone();
    }
  }
  function audioSourceGone(): void {
    const wasHeld = pttHeld;
    stopAudioTx();
    mic.stop();
    micMonitor = false;
    micLevelDb = -90;
    txSource = null;
    if (wasHeld) pushNotice("Audio-Eingang nicht mehr verfügbar — PTT freigegeben");
  }
  mic.onSourceEnded = (why) => {
    if (why === "file_end") stopAudioTx();
    else audioSourceGone();
  };
  /** The source for TxAudioInput: the same object while nothing changed, so an open input stays open. */
  function currentSource(): TxSource | null {
    if (srcKind === "file") {
      if (!srcFile) return null;
      if (txSource?.kind !== "file" || txSource.buffer !== srcFile || txSource.loop !== srcLoop)
        txSource = { kind: "file", buffer: srcFile, loop: srcLoop };
    } else if (txSource?.kind !== "device" || txSource.deviceId !== srcDeviceId || txSource.processing !== srcProcessing) {
      txSource = { kind: "device", deviceId: srcDeviceId, processing: srcProcessing };
    }
    return txSource;
  }
  function onSourceChange(): void {
    if (srcKind === "device") srcProcessingById = { ...srcProcessingById, [srcDeviceId]: srcProcessing };
    mic.setGainDb(srcGainDb);
    try {
      localStorage.setItem(SRC_KEY, JSON.stringify({ kind: srcKind, deviceId: srcDeviceId,
        processingById: srcProcessingById, gainDb: srcGainDb, loop: srcLoop }));
    } catch {
      /* no storage: the choice lasts for this page only */
    }
    const before = txSource;
    if (currentSource() !== before && mic.isActive && !pttHeld) {
      mic.stop();                                 // reopened with the new source on the next PTT / level view
      const wasMonitoring = micMonitor;
      micMonitor = false;
      micLevelDb = -90;
      if (wasMonitoring && srcKind === "device") void toggleMicMonitor();
    }
  }
  function onDeviceSelect(): void {
    srcProcessing = srcProcessingById[srcDeviceId] ?? true;
    onSourceChange();
  }
  async function grantInputs(): Promise<void> {
    try {
      await grantAudioInputs();
      micError = "";
    } catch (err) {
      micError = `Audioquelle: ${(err as Error).message}`;
    }
    await refreshAudioInputs();
  }
  async function chooseFile(f: File): Promise<void> {
    srcFileError = "";
    try {
      srcFile = await decodeAudioFile(f);
      srcFileName = f.name;
    } catch (err) {
      srcFile = null;
      srcFileName = "";
      srcFileError = (err as Error).message || "Datei kann nicht gelesen werden";
    }
    onSourceChange();
  }

  onMount(() => {
    void refreshAudioInputs();
    navigator.mediaDevices?.addEventListener?.("devicechange", refreshAudioInputs);
    void (async () => {
      authenticated = await checkSession();
      authChecked = true;
      if (authenticated) {
        connectWs();
        await refreshTxLog();
      }
    })();
    return () => {
      navigator.mediaDevices?.removeEventListener?.("devicechange", refreshAudioInputs);
      client.close();
    };
  });

  // -- RX actions --
  function scanRx(): void {
    client.request("scan", { direction: "rx", device_type: rxDeviceType });
  }
  function connectRx(): void {
    pendingModeSelect.rx = true;
    client.request("connect", { direction: "rx", device_type: rxDeviceType, connection: rxConnection });
  }
  function disconnectRx(): void {
    client.request("disconnect", { direction: "rx" });
  }
  function selectRxMode(): void {
    const params = rxMode === "fm" ? { deemphasis: rxDeemphasis } : rxMode === "rtty" ? rxRtty
      : rxMode === "wfm" ? { stereo: rxWfmStereo, deemphasis_us: Number(rxWfmDeemph) }
      : rxMode === "ft8" ? { decoder: rxFt8Decoder } : rxMode === "js8" ? { ...rxJs8 }
      : rxMode === "jtty" ? { freq_hz: Math.round(Number(rxJtty.freq_hz)), tolerance_hz: Math.round(Number(rxJtty.tolerance_hz)) }
      : rxMode === "meshcore" ? { preset: Number(meshcoreRxPreset) } : {};
    client.request("select_mode", { direction: "rx", mode: rxMode, params });
  }
  // -- ADS-L --
  const toLocalMs = (serverS: number): number => (serverS - serverOffsetS) * 1000;
  function adslLoadSnapshot(snapshot: { aircraft?: Record<string, unknown>[] } | undefined): void {
    adslAircraft.clear();
    for (const a of snapshot?.aircraft ?? []) {
      const trail = (a.trail ?? []) as [number, number, number][];
      adslAircraft.set(String(a.label), {
        ...(a as unknown as TrafficAircraft),
        heard_ms: toLocalMs(Number(a.time)),
        position_ms: trail.length ? toLocalMs(trail[trail.length - 1][0]) : null,
      });
    }
    adslDirty = true;
    adslFlush();
  }
  function adslOnPacket(e: Record<string, unknown>): void {
    const label = String(e.address_label);
    const old = adslAircraft.get(label);
    const hasPosition = e.lat != null && e.lon != null;
    const trail = old?.trail ?? [];
    if (hasPosition) {
      trail.push([Number(e.time), Number(e.lat), Number(e.lon)]);
      trail.splice(0, trail.length - ADSL_TRAIL_POINTS);
    }
    // Same rule as AdslState: a field marked invalid (null) replaces the old value, an absent one keeps it.
    adslAircraft.set(label, {
      ...old, ...(e as unknown as Partial<TrafficAircraft>), label, trail, packets: (old?.packets ?? 0) + 1,
      heard_ms: Date.now(), position_ms: hasPosition ? Date.now() : (old?.position_ms ?? null),
    });
    adslDirty = true;
  }
  function adslFlush(): void {
    if (!adslDirty) return;
    adslDirty = false;
    adslList = [...adslAircraft.values()];
  }
  const adslFlushTimer = setInterval(adslFlush, 1000);
  onDestroy(() => clearInterval(adslFlushTimer));
  function clearAdsl(): void {
    client.request("adsl_clear", {});
  }

  // -- MeshCore --
  function meshcoreNode(n: Record<string, unknown>, old: TrafficAircraft | undefined): TrafficAircraft {
    const key = String(n.public_key);
    const heard = toLocalMs(Number(n.time));
    return {
      label: key, callsign: String(n.name ?? ""), icao: key, kind: String(n.role ?? ""), trail: [],
      lat: n.latitude == null ? null : Number(n.latitude), lon: n.longitude == null ? null : Number(n.longitude),
      heard_ms: heard, position_ms: n.latitude == null ? null : heard, heard_via: n.route == null ? null : String(n.route),
      packets: (old?.packets ?? 0) + 1,
    };
  }
  function meshcoreMessage(p: Record<string, unknown>, direction: "rx" | "tx", timeMs: number): MeshcoreMessage {
    return {
      direction, time_ms: timeMs, kind: String(p.kind), channel: String(p.channel ?? ""), verified: p.verified === true,
      sender: String(p.sender ?? p.sender_key ?? p.recipient ?? "").slice(0, 32), text: String(p.text ?? p.type ?? ""),
    };
  }
  function meshcoreOnPackets(packets: Record<string, unknown>[]): void {
    const shown = packets.filter((p) => p.kind !== "advert");
    if (shown.length) meshcoreMessages = [...meshcoreMessages, ...shown.map((p) => meshcoreMessage(p, "rx", toLocalMs(Number(p.time))))].slice(-200);
  }
  function meshcoreOnOptions(e: Record<string, unknown>): void {
    meshcoreDecryptDm = e.decrypt_dm === true;
    meshcoreShowUnverified = e.show_unverified === true;
    if (typeof e.public_key === "string") meshcorePublicKey = e.public_key;
  }
  function meshcoreLoadSnapshot(s: Record<string, unknown> | undefined): void {
    meshcoreNodes.clear();
    for (const n of (s?.nodes ?? []) as Record<string, unknown>[]) meshcoreNodes.set(String(n.public_key), meshcoreNode(n, undefined));
    meshcoreList = [...meshcoreNodes.values()];
    meshcoreMessages = meshcoreMessages.filter((m) => m.direction === "tx");
    meshcoreOnPackets((s?.packets ?? []) as Record<string, unknown>[]);
    meshcoreChannels = (s?.channels ?? []) as MeshcoreChannel[];
    meshcoreOnOptions({ ...(s?.options as object), public_key: s?.public_key });
  }
  function meshcoreOnUpdate(e: Record<string, unknown>): void {
    meshcoreStatus = e as unknown as typeof meshcoreStatus;
    for (const n of (e.nodes ?? []) as Record<string, unknown>[]) {
      meshcoreNodes.set(String(n.public_key), meshcoreNode(n, meshcoreNodes.get(String(n.public_key))));
    }
    meshcoreList = [...meshcoreNodes.values()];
    meshcoreOnPackets((e.packets ?? []) as Record<string, unknown>[]);
  }
  function meshcoreOnSent(e: Record<string, unknown>): void {
    meshcoreSendInfo = `Gesendet: ${Number(e.airtime_s).toFixed(2)} s Sendezeit · ${Math.round(Number(e.duty_used_s))} von ${Math.round(Number(e.duty_budget_s))} s Stundenbudget`;
    if (e.kind !== "advert") {
      meshcoreMessages = [...meshcoreMessages, meshcoreMessage(e, "tx", Date.now())].slice(-200);
      meshcoreTx = { ...meshcoreTx, text: "" };
    }
  }
  function clearMeshcore(): void {
    client.request("meshcore_clear", {});
  }
  $: meshcorePresets = features.meshcore?.presets ?? [];
  $: meshcoreHeadline = `${(rxFreqHz / 1e6).toFixed(3).replace(".", ",")} MHz · ${meshcoreStatus?.frames ?? 0} Pakete · ${meshcoreStatus?.hidden ?? 0} ausgeblendet`;

  // -- JTTY --
  function jttyTakeRows(rows: JttyRow[]): void {
    for (const r of rows) jttyMessages.set(r.id, r);
    jttyList = [...jttyMessages.values()];
  }
  function jttyAskPreview(): void {
    if (jttyPreviewTimer) clearTimeout(jttyPreviewTimer);
    jttyPreviewTimer = setTimeout(() => client.request("jtty_preview", { text: jttyTx.text, tone_hz: Number(jttyTx.tone_hz) }), 200);
  }
  // -- APRS --
  function aprsStation(a: Record<string, unknown>, old: TrafficAircraft | undefined, trail: [number, number, number][]): TrafficAircraft {
    const time = a.position_time ? Number(a.position_time) : null;
    return {
      ...old, ...(a as unknown as TrafficAircraft), label: String(a.label), trail, track_deg: (a.course_deg as number | null) ?? null,
      heard_ms: toLocalMs(Number(a.time)), position_ms: time == null ? null : toLocalMs(time),
    };
  }
  function aprsMessageRow(p: Record<string, unknown>): AprsMessage {
    return { direction: "rx", time_ms: toLocalMs(Number(p.time)), source: String(p.source), addressee: String(p.addressee ?? ""),
             text: String(p.message ?? ""), message_id: String(p.message_id ?? "") };
  }
  function aprsTakeAck(p: Record<string, unknown>): void {
    aprsMessages = aprsMessages.map((m) => (m.direction === "tx" && m.addressee === p.source && m.message_id === p.message_id
      ? { ...m, acked: true } : m));
  }
  function aprsOnPackets(packets: Record<string, unknown>[]): void {
    for (const p of packets) {
      if (p.kind === "message" || p.kind === "bulletin") aprsMessages = [...aprsMessages, aprsMessageRow(p)].slice(-200);
      if (p.kind === "ack") aprsTakeAck(p);
    }
  }
  function aprsLoadSnapshot(snapshot: { stations?: Record<string, unknown>[]; packets?: Record<string, unknown>[]; auto_ack?: boolean } | undefined): void {
    aprsStations.clear();
    for (const a of snapshot?.stations ?? []) {
      aprsStations.set(String(a.label), aprsStation(a, undefined, (a.trail ?? []) as [number, number, number][]));
    }
    aprsList = [...aprsStations.values()];
    aprsMessages = aprsMessages.filter((m) => m.direction === "tx");
    aprsOnPackets(snapshot?.packets ?? []);
    aprsAutoAck = snapshot?.auto_ack === true;
  }
  function aprsOnUpdate(e: Record<string, unknown>): void {
    aprsFrames = Number(e.frames_ok ?? 0);
    for (const a of (e.stations ?? []) as Record<string, unknown>[]) {
      const label = String(a.label);
      const old = aprsStations.get(label);
      const trail = old?.trail ?? [];
      const time = a.position_time == null ? null : Number(a.position_time);
      if (time != null && a.lat != null && a.lon != null && (trail.length === 0 || trail[trail.length - 1][0] !== time)) {
        trail.push([time, Number(a.lat), Number(a.lon)]);
        trail.splice(0, trail.length - ADSL_TRAIL_POINTS);
      }
      aprsStations.set(label, aprsStation(a, old, trail));
    }
    aprsList = [...aprsStations.values()];
    aprsOnPackets((e.packets ?? []) as Record<string, unknown>[]);
  }
  function aprsOnSent(e: Record<string, unknown>): void {
    aprsNotice = Number(e.early_s) > 0 ? "Gesendet, obwohl die letzte Sendung keine 30 s zurückliegt. Der Kanal wird geteilt." : "";
    if (e.kind === "message" || e.kind === "ack") {
      aprsMessages = [...aprsMessages, {
        direction: "tx" as const, time_ms: Date.now(), source: String(e.source), addressee: String(e.addressee ?? ""),
        text: e.kind === "ack" ? `Bestätigung ${e.message_id}` : String(e.message ?? ""),
        message_id: e.kind === "ack" ? "" : String(e.message_id ?? ""),
      }].slice(-200);
    }
    if (e.kind === "message") aprsTx = { ...aprsTx, text: "" };
  }
  function clearAprs(): void {
    client.request("aprs_clear", {});
  }
  $: aprsHeadline = `${(rxFreqHz / 1e6).toFixed(3).replace(".", ",")} MHz · ${aprsFrames} Pakete`;

  // -- ADS-B --
  function adsbLoadSnapshot(snapshot: { aircraft?: Record<string, unknown>[] } | undefined): void {
    adsbAircraft.clear();
    for (const a of snapshot?.aircraft ?? []) {
      adsbAircraft.set(String(a.icao), {
        ...(a as unknown as TrafficAircraft), label: String(a.icao),
        heard_ms: toLocalMs(Number(a.time)),
        position_ms: a.position_time ? toLocalMs(Number(a.position_time)) : null,
      });
    }
    adsbList = [...adsbAircraft.values()];
  }
  const ADSB_REMOVE_MS = 15 * 60 * 1000; // as the server does, which only ever reports what changed
  function adsbOnUpdate(e: Record<string, unknown>): void {
    adsbStatus = e as unknown as typeof adsbStatus;
    for (const a of (e.aircraft ?? []) as Record<string, unknown>[]) {
      const label = String(a.icao);
      const old = adsbAircraft.get(label);
      const trail = old?.trail ?? [];
      const time = a.position_time == null ? null : Number(a.position_time);
      if (time != null && a.lat != null && a.lon != null && (trail.length === 0 || trail[trail.length - 1][0] !== time)) {
        trail.push([time, Number(a.lat), Number(a.lon)]);
        trail.splice(0, trail.length - ADSL_TRAIL_POINTS);
      }
      adsbAircraft.set(label, {
        ...old, ...(a as unknown as TrafficAircraft), label, trail,
        heard_ms: Date.now(), position_ms: time == null ? null : toLocalMs(time),
      });
    }
    const now = Date.now();
    for (const [label, a] of adsbAircraft) if (now - a.heard_ms > ADSB_REMOVE_MS) adsbAircraft.delete(label);
    adsbList = [...adsbAircraft.values()];
  }
  function clearAdsb(): void {
    client.request("adsb_clear", {});
  }
  const sum = (channels: { packets: number; crc_failures: number }[] | undefined, key: "packets" | "crc_failures"): number =>
    channels?.reduce((total, c) => total + c[key], 0) ?? 0;
  $: adslHeadline = `868,2 + 868,4 MHz · ${sum(adslStatus?.channels, "packets")} Pakete · ${sum(adslStatus?.channels, "crc_failures")} CRC-Fehler`;
  $: adsbHeadline = `1090 MHz · ${adsbStatus?.messages ?? 0} Nachrichten · ${adsbStatus?.corrected ?? 0} korrigiert · ${adsbStatus?.crc_failures ?? 0} CRC-Fehler`;

  function tuneRx(hz: number): void {
    rxFreqHz = hz;
    if (rxConnected) client.request("tune", { direction: "rx", freq_hz: hz });
  }
  function onWaterfallClick(freqHz: number): void {
    if (rxFixedTune) return; // the mode tunes itself
    tuneRx(Math.round(freqHz / 100) * 100);
  }
  function toggleAudio(): void {
    audioOn = !audioOn;
    if (audioOn) audioPlayer.ensureStarted();
    else {
      audioPlayer.stop();
      rxAudioStats = null;
    }
  }

  // -- TX actions --
  function scanTx(): void {
    client.request("scan", { direction: "tx", device_type: txDeviceType });
  }
  function connectTx(): void {
    pendingModeSelect.tx = true;
    client.request("connect", { direction: "tx", device_type: txDeviceType, connection: txConnection });
  }
  function disconnectTx(): void {
    client.request("disconnect", { direction: "tx" });
  }
  function txModeParams(): Record<string, unknown> {
    if (txMode === "fm") {
      return { deviation_hz: fmDeviationHz, preemphasis: fmPreemphasis, ctcss_hz: ctcssHz === "" ? null : ctcssHz };
    }
    if (txMode === "m17") return { src_callsign: srcCallsign, dst_callsign: dstCallsign };
    if (txMode === "pocsag") return { ric, text: pocsagText };
    if (txMode === "aprs") return { ...aprsTx };
    if (txMode === "jtty") return { text: jttyTx.text, tone_hz: Number(jttyTx.tone_hz), drift_comp: jttyTx.drift_comp };
    if (txMode === "meshcore") return { ...meshcoreTx, preset: Number(meshcoreTx.preset), role: Number(meshcoreTx.role) };
    if (txMode === "rtty") return { ...txRtty, text: rttyTxText };
    if (txMode === "digitext") return { ...digitext };
    if (txMode === "rade") return { eoo: radeEoo };
    if (txMode === "ft8") return { ...ft8Tx, report_db: Math.round(Number(ft8Tx.report_db)),
                                   offset_hz: Number(ft8Tx.offset_hz), repeat_count: Math.round(Number(ft8Tx.repeat_count)) };
    if (txMode === "js8") return { ...js8Tx, report_db: Math.round(Number(js8Tx.report_db)), offset_hz: Number(js8Tx.offset_hz) };
    return {};
  }
  function selectTxMode(): void {
    txNeedsRearm = false;
    txError = "";
    lastTxModeRequest = JSON.stringify([txMode, txModeParams()]);
    client.request("select_mode", { direction: "tx", mode: txMode, params: txModeParams() });
  }
  function tuneTx(hz: number): void {
    txFreqHz = hz;
    if (txConnected) client.request("tune", { direction: "tx", freq_hz: hz });
  }
  function setTxSetting(name: keyof TxSettings, value: number | boolean): void {
    client.request("set_gain", { direction: "tx", name, value: typeof value === "boolean" ? Number(value) : value });
  }
  const isVoiceMode = (mode: string) => mode === "fm" || mode === "ssb" || mode === "lsb";

  function commitPendingTxParams(): void {
    if (JSON.stringify([txMode, txModeParams()]) !== lastTxModeRequest) selectTxMode();
  }
  function setRxDisplay(name: string, value: number | string): void {
    client.request("set_gain", { direction: "rx", name, value });
  }
  function onZoomChange(): void {
    if (serverZoom) setRxDisplay("fft_zoom", zoom);
  }

  mic.onChunk = (pcm16, sr, captureTime) => {
    let peak = 0;
    for (let i = 0; i < pcm16.length; i++) peak = Math.max(peak, Math.abs(pcm16[i]));
    micLevelDb = peak > 0 ? 20 * Math.log10(peak / 32768) : -90;
    if (pttHeld && captureTime >= pttStartCtxTime) client.sendTxAudio(sr, pcm16);
  };
  async function toggleMicMonitor(): Promise<void> {
    if (micMonitor) {
      micMonitor = false;
      if (!pttHeld) mic.stop();
      micLevelDb = -90;
      return;
    }
    const src = currentSource();
    if (!src || src.kind !== "device") return;
    try {
      await mic.start(src);
      micMonitor = true;
      micError = "";
      void refreshAudioInputs();                 // names appear once recording was allowed
    } catch (err) {
      micError = `Audioquelle: ${(err as Error).message}`;
    }
  }
  function estop(): void {
    client.request("estop");
    pttHeld = false;
    micMonitor = false;
    if (mic.isActive) mic.stop();
  }
  function setTxPower(value: number): void {
    client.request("set_gain", { direction: "tx", name: "power", value });
  }

  // Audio TX modes (FM/SSB/LSB/M17): press-and-hold PTT, mic streamed for
  // the duration. POCSAG: a single click, the backend keys, sends the
  // message and auto-unkeys itself (see SimBackend.ptt()) -- no mic
  // involved, matching pluto-tx's own text-digimode PTT model.
  async function startAudioTx(): Promise<void> {
    if (!isAudioMode(txMode) || pttHeld || !txConnected) return;
    pttHeld = true;
    pttRequestedAt = performance.now();
    const src = currentSource();
    if (!src) {
      pttHeld = false;
      micError = "Audioquelle: keine Datei gewählt";
      return;
    }
    pttStartCtxTime = mic.isActive ? mic.currentTime - 0.05 : 0;
    commitPendingTxParams();
    client.request("ptt_on");
    try {
      // The input stays open after the first PTT (permission prompt, device
      // start-up) -- chunks are only sent while pttHeld, see mic.onChunk.
      await mic.start(src);
      micError = "";
      if (src.kind === "file" && pttHeld) {
        pttStartCtxTime = mic.currentTime - 0.05;   // a file plays from its start, from now on
        mic.playFromStart();
      }
    } catch (err) {
      micError = `Audioquelle: ${(err as Error).message}`;
      log(`error audio source: ${(err as Error).message}`);
      stopAudioTx();
    }
  }
  function stopAudioTx(): void {
    mic.stopPlayback();
    if (!pttHeld) return;
    pttHeld = false;
    client.request("ptt_off");
  }
  function isTyping(e: KeyboardEvent): boolean {
    const t = e.target as HTMLElement | null;
    return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT");
  }
  // Space bar = PTT for voice modes (hold), except while typing in a field.
  function onKeyDown(e: KeyboardEvent): void {
    if (e.code !== "Space" || e.repeat || isTyping(e) || !isAudioMode(txMode)) return;
    e.preventDefault();
    void startAudioTx();
  }
  function onKeyUp(e: KeyboardEvent): void {
    if (e.code !== "Space" || !isAudioMode(txMode)) return;
    e.preventDefault();
    stopAudioTx();
  }
  function pocsagPtt(): void {
    commitPendingTxParams();
    client.request("ptt_on"); // one-shot; SimBackend/real POCSAG both auto-unkey, see docs/PROJECT_PLAN.md section 4
  }
  // FT8: first click arms the series (the server waits for the slot), a
  // second click cancels it -- in any state, also while transmitting.
  function ft8Ptt(): void {
    if (ft8Armed) {
      client.request("ptt_off");
      return;
    }
    commitPendingTxParams();
    client.request("ptt_on");
  }
  // JS8: first click arms the message (its frames go out in consecutive periods), a second click
  // cancels the rest -- in any state, also while a frame is on the air.
  function js8Ptt(): void {
    if (js8Armed) {
      client.request("ptt_off");
      return;
    }
    commitPendingTxParams();
    client.request("ptt_on");
  }
  // Click on a JS8 station/message: its callsign becomes the "To" field (text to that station).
  function js8AutoRequest(action: string, params: Record<string, unknown> = {}): void {
    client.request("js8_auto", { action, ...params });
  }
  // An automation reply the operator wants to send by hand: into the JS8 TX message as free text.
  function useJs8Text(text: string): void {
    if (js8Armed) return;
    js8Tx.kind = "free";
    js8Tx.text = text;
    if (txMode === "js8" && txConnected) selectTxMode();
  }
  function pickJs8(call: string): void {
    if (js8Armed) return;
    js8Tx.to = call;
    if (!["directed", "snr_query", "snr_reply", "ack"].includes(js8Tx.kind)) js8Tx.kind = "directed";
    if (txMode === "js8" && txConnected) selectTxMode();
  }
  // Click on a received decode: its sender becomes the DX callsign, and the
  // reply goes into the other slot parity. The message kind stays the operator's.
  function pickFt8Decode(d: Ft8Decode, slot: Ft8Slot): void {
    if (!d.sender || ft8Armed) return;
    ft8Tx.dx_call = d.sender;
    ft8Tx.slot = Math.floor(slot.slot_start / 15) % 2 === 0 ? "odd" : "even";
    if (txMode === "ft8" && txConnected) selectTxMode();
  }

  function fmtFreq(hz: number | null): string {
    return hz === null ? "—" : `${Math.round(hz).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".")} Hz`;
  }
  function fmtTime(epochS: number): string {
    return new Date(epochS * 1000).toLocaleTimeString();
  }
  function fmtDuration(startedAt: number, endedAt: number | null): string {
    if (endedAt === null) return "läuft…";
    return `${(endedAt - startedAt).toFixed(1)} s`;
  }
</script>

<!-- PTT must never stay held when the page loses focus, is hidden or left (a held space bar gets no keyup) -->
<svelte:window on:keydown={onKeyDown} on:keyup={onKeyUp} on:blur={stopAudioTx} on:pagehide={stopAudioTx} />
<svelte:document on:visibilitychange={() => document.visibilityState === "hidden" && stopAudioTx()} />

{#if !authChecked}
  <div class="loading">Web-TRX &mdash; lade&hellip;</div>
{:else if !authenticated}
  <Login onSuccess={handleLoginSuccess} />
{:else}
<div class="app">
<header class="topbar">
  <h1>Web-TRX</h1>
  <span class="status-pill" class:ok={wsConnected}>
    {wsConnected ? `verbunden · ${backendName}` : wsEverConnected ? "getrennt — verbinde neu…" : "verbinde…"}
  </span>
  <div class="spacer"></div>
  <div class="station" title="Eigenes Rufzeichen und Locator (für FT8, Vorbelegung M17)">
    <span class="dim">Station</span>
    <input class="st-call" type="text" placeholder="Rufzeichen" bind:value={stationCall} on:change={saveStation} />
    <input class="st-loc" type="text" placeholder="Locator" bind:value={stationLocator} on:change={saveStation} />
  </div>
  <button on:click={doLogout}>Abmelden</button>
  <button class="danger" on:click={estop}>NOTAUS</button>
</header>
{#if notices.length}
  <div class="notices">
    {#each notices as n (n.id)}
      <button class="notice {n.kind}" on:click={() => dismissNotice(n.id)} title="Klicken zum Schließen">{n.text}</button>
    {/each}
  </div>
{/if}

<div class="layout">
  <section class="panel rx-panel">
    <div class="panel-title">Empfang (RX)</div>

    <div class="row">
      <select bind:value={rxDeviceType} disabled={rxConnected}>
        {#each rxDeviceTypes as [v, l]}<option value={v}>{l}</option>{/each}
      </select>
      <button on:click={scanRx} disabled={rxConnected}>Scan</button>
      <select bind:value={rxConnection} disabled={rxConnected}>
        <option value="">(auto)</option>
        {#each rxScanned as [v, l]}<option value={v}>{l}</option>{/each}
      </select>
      {#if !rxConnected}
        <button class="primary" on:click={connectRx}>Verbinden</button>
      {:else}
        <button on:click={disconnectRx}>Trennen</button>
      {/if}
    </div>

    <div class="row rx-freq-row">
      <FreqInput value={rxFreqHz} onCommit={tuneRx} size="large" disabled={rxFixedTune && rxConnected}
        hint={rxFixedTune && rxConnected ? "Vom Modus festgelegt. Zum Ändern den Modus wechseln." : ""} />
      {#if rxFixedTune && rxConnected}
        <span class="freq-locked">Vom Modus festgelegt.<br />Zum Ändern den Modus wechseln.</span>
      {/if}
      {#if features.rx_direct_sampling?.includes(rxDeviceType)}
        <div class="field narrow">
          <label for="rxDirect" title="RTL-SDR ohne Tuner direkt abtasten: KW bis 28,8 MHz (über 14,4 MHz gespiegelt). RTL-SDR Blog V3: Q">Direct Sampling</label>
          <select id="rxDirect" bind:value={rxDirectSampling} disabled={!rxConnected}
            on:change={() => setRxDisplay("direct_sampling", rxDirectSampling)}>
            <option value="off">aus</option>
            <option value="i">I-Zweig</option>
            <option value="q">Q-Zweig (KW)</option>
          </select>
        </div>
      {/if}
      {#if rxSampleRates.length}
        <div class="field narrow">
          <label for="rxRate">Bandbreite</label>
          <select id="rxRate" bind:value={rxSampleRate} disabled={!rxConnected || rxRateLocked !== null}
            title={rxRateLocked !== null ? "RX und TX teilen sich den Takt des Pluto: Die Rate ist fest, solange beide verbunden sind." : ""}
            on:change={() => rxSampleRate !== "" && setRxDisplay("sample_rate", rxSampleRate)}>
            <option value="">Standard</option>
            {#each rxSampleRates as r}<option value={r}>{(r / 1e6).toLocaleString("de-DE")} MS/s</option>{/each}
          </select>
        </div>
      {/if}
      <div class="field narrow">
        <label for="rxPpm" title="Oszillator-Korrektur des Empfängers (positiv = Gerät liegt zu hoch)">Korr. ppm</label>
        <input id="rxPpm" class="ppm" type="number" step="0.1" bind:value={rxPpm}
          on:change={() => setRxDisplay("freq_correction_ppm", Number(rxPpm))} />
      </div>
      <div class="field narrow">
        <label for="rxModeSel">Modus</label>
        <select id="rxModeSel" bind:value={rxMode} on:change={selectRxMode} disabled={!rxConnected}>
          {#each rxModes as [v, l]}<option value={v}>{l}</option>{/each}
        </select>
      </div>
      {#if rxMode === "meshcore"}
        <div class="field narrow">
          <label for="rxMcPreset">Preset</label>
          <select id="rxMcPreset" bind:value={meshcoreRxPreset} on:change={selectRxMode} disabled={!rxConnected}>
            {#each meshcorePresets as p, i}<option value={i}>{p.name}</option>{/each}
          </select>
        </div>
      {/if}
      <div class="field narrow">
        <label for="rxAudioBtn">Audio</label>
        <button id="rxAudioBtn" on:click={toggleAudio} disabled={rxFixedTune}
          title={rxFixedTune ? "Dieser Modus empfängt nur Daten, ohne Ton" : ""}>{audioOn ? "\u{1F50A} RX-Audio an" : "\u{1F507} RX-Audio aus"}</button>
      </div>
      <div class="field narrow volume">
        <label for="rxVolume">Lautstärke {volumePct} %</label>
        <input id="rxVolume" type="range" min="0" max="200" step="5" bind:value={volumePct} />
      </div>
      {#if audioOn && rxAudioStats}
        <span class="dim" title="Jitter-Puffer der RX-Wiedergabe">Puffer {rxAudioStats.bufferedMs} ms · Aussetzer {rxAudioStats.underruns}</span>
      {/if}
      {#if rxMode === "fm"}
        <div class="field narrow">
          <span class="field-spacer" aria-hidden="true">&nbsp;</span>
          <label class="check">
            <input type="checkbox" bind:checked={rxDeemphasis} on:change={selectRxMode} disabled={!rxConnected} />
            De-Emphasis 750 &micro;s
          </label>
        </div>
      {/if}
      {#if rxMode === "wfm"}
        <div class="field narrow">
          <span class="field-spacer" aria-hidden="true">&nbsp;</span>
          <label class="check" title="Das Stereo-Differenzsignal dekodieren, sobald der Sender den 19-kHz-Pilotton sendet. Aus: nur die Summe (Mono), rauschärmer bei schwachem Sender.">
            <input type="checkbox" bind:checked={rxWfmStereo} on:change={selectRxMode} disabled={!rxConnected} />
            Stereo
          </label>
        </div>
        <div class="field narrow">
          <label for="rxWfmDeemph">De-Emphasis</label>
          <select id="rxWfmDeemph" bind:value={rxWfmDeemph} on:change={selectRxMode} disabled={!rxConnected}>
            <option value={50}>50 µs (Europa)</option>
            <option value={75}>75 µs (Amerika)</option>
            <option value={0}>aus</option>
          </select>
        </div>
        <span class="dim" title="Pilotton des Senders: Stereo-Sendung">
          {wfmPilot === null ? "—" : wfmPilot ? (rxWfmStereo ? `Stereo · Pilot ${wfmPilotKhz.toFixed(1)} kHz` : "Pilot da, Stereo aus") : "Mono (kein Pilot)"}
        </span>
      {/if}
    </div>
    {#if rxGainInfo}
      <div class="row rx-gain">
        {#if rxGainInfo.agc_modes.length}
          <div class="field narrow">
            <label for="rxGainMode">Verstärkung</label>
            <select id="rxGainMode" bind:value={rxGainMode} on:change={() => setRxGain("gain_mode", rxGainMode)}>
              {#each rxGainInfo.agc_modes as m}<option value={m}>{AGC_LABELS[m] ?? m}</option>{/each}
            </select>
          </div>
        {/if}
        <div class="field squelch">
          <label for="squelch">
            <span class="sq-dot" class:open={squelchOpen} title={squelchOpen ? "Squelch offen" : "Squelch zu"}></span>
            Squelch {squelchDb <= SQUELCH_OFF ? "aus" : `${squelchDb} dB`}
            {#if rxLevelDb !== null}<span class="dim">· Pegel {rxLevelDb.toFixed(0)} dB</span>{/if}
          </label>
          <div class="level" title="Kanalpegel, Strich = Squelch-Schwelle">
            <div class="level-fill" class:open={squelchOpen} style="width: {rxLevelDb === null ? 0 : levelPct(rxLevelDb)}%"></div>
            {#if squelchDb > SQUELCH_OFF}<div class="level-mark" style="left: {levelPct(squelchDb)}%"></div>{/if}
          </div>
          <input id="squelch" type="range" min={SQUELCH_OFF} max="0" step="1" bind:value={squelchDb}
            on:change={() => setRxGain("squelch_db", Number(squelchDb))} />
        </div>
        {#each rxGainInfo.stages as st (st.name)}
          {#if st.kind === "bool"}
            <label class="check"><input type="checkbox" checked={!!rxStageValues[st.name]}
              on:change={(e) => { rxStageValues[st.name] = e.currentTarget.checked; setRxGain(`stage:${st.name}`, e.currentTarget.checked); }} />
              {st.label}</label>
          {:else}
            {@const agcActive = st.controls_agc && rxGainMode !== "manual" && rxGainInfo.agc_modes.length > 0}
            <div class="field grow">
              <label for={`rxStage-${st.name}`}>{st.label} {agcActive ? "(AGC regelt)" : `${Number(rxStageValues[st.name]).toFixed(1)} ${st.unit}`}</label>
              <input id={`rxStage-${st.name}`} type="range" min={st.min} max={st.max} step={st.step || 0.5}
                value={Number(rxStageValues[st.name])} disabled={agcActive}
                on:change={(e) => { rxStageValues[st.name] = Number(e.currentTarget.value); setRxGain(`stage:${st.name}`, Number(e.currentTarget.value)); }} />
            </div>
          {/if}
        {/each}
      </div>
    {/if}
    {#if rxMode === "ft8"}
      <div class="row ft8-row">
        <div class="field narrow">
          <label for="rxFt8Dec">Decoder</label>
          <select id="rxFt8Dec" bind:value={rxFt8Decoder} on:change={selectRxMode}>
            <option value="auto">automatisch</option>
            {#each features.ft8?.rx_backends ?? [] as d}<option value={d}>{d}</option>{/each}
          </select>
        </div>
        <div class="slot-clock" title="15-s-Slots nach Server-Uhr">
          <div class="slot-label">{utcNow} UTC · {slotEven ? "1. Slot (:00/:30)" : "2. Slot (:15/:45)"}</div>
          <div class="slot-bar"><div class="slot-fill" class:odd={!slotEven} style="width: {(slotPos / 15) * 100}%"></div></div>
        </div>
        <span class="dim">USB, Decoder wertet jeden Slot nach ~14,8 s aus</span>
      </div>
      {#if !clockSynced}
        <div class="mic-error">Server-Uhr ist nicht per NTP synchronisiert — FT8 braucht ±1 s Genauigkeit.</div>
      {/if}
    {/if}
    {#if rxMode === "jtty" && jttyOptions}
      <div class="row">
        <div class="field">
          <label for="rxJttyDial">Treffpunkt</label>
          <select id="rxJttyDial" value="" on:change={(e) => { if (e.currentTarget.value) tuneRx(Number(e.currentTarget.value)); e.currentTarget.value = ""; }}>
            <option value="">wählen …</option>
            {#each jttyOptions.dial_freqs_hz as hz}<option value={hz}>{(hz / 1e6).toFixed(3)} MHz</option>{/each}
          </select>
        </div>
        <div class="field narrow">
          <label for="rxJttyFreq" title="Dort sucht der Decoder, außerdem in zwei festen Kanälen bei 1200–1800 Hz. Er durchsucht nicht das ganze Band.">Audio Hz</label>
          <input id="rxJttyFreq" type="number" min={jttyOptions.tone_range_hz[0]} max={jttyOptions.tone_range_hz[1]} step="10" bind:value={rxJtty.freq_hz} on:change={selectRxMode} />
        </div>
        <div class="field narrow">
          <label for="rxJttyTol">± Hz</label>
          <input id="rxJttyTol" type="number" min={jttyOptions.tolerance_range_hz[0]} max={jttyOptions.tolerance_range_hz[1]} step="10" bind:value={rxJtty.tolerance_hz} on:change={selectRxMode} />
        </div>
        <span class="dim">USB, Decoder von WSJT-X (Testversion)</span>
      </div>
    {/if}
    {#if rxMode === "js8" && js8Options}
      <div class="row ft8-row">
        <div class="field narrow">
          <label for="rxJs8Speed">Speed</label>
          <select id="rxJs8Speed" bind:value={rxJs8.submode} on:change={selectRxMode}>
            {#each js8Options.rx_submodes as sm}<option value={sm}>{JS8_SPEED_LABELS[sm] ?? sm}</option>{/each}
          </select>
        </div>
        <div class="field narrow">
          <label for="rxJs8Dec">Decoder</label>
          <select id="rxJs8Dec" bind:value={rxJs8.decoder} on:change={selectRxMode}>
            <option value="auto">automatisch</option>
            {#each features.js8?.rx_backends ?? [] as d}<option value={d}>{d === "js8" ? "JS8Call" : d === "own" ? "eigener" : d}</option>{/each}
          </select>
        </div>
        <div class="slot-clock" title="Perioden nach Server-Uhr">
          <div class="slot-label">{utcNow} UTC · Periode {js8Period} s</div>
          <div class="slot-bar"><div class="slot-fill" style="width: {(js8PeriodPos / js8Period) * 100}%"></div></div>
        </div>
        <span class="dim">USB, 7,078 / 14,078 / 144,178 MHz · automatische Antworten: Reiter „Automatik“ unten (aus, bis eingeschaltet)</span>
      </div>
      {#if !clockSynced}
        <div class="mic-error">Server-Uhr ist nicht per NTP synchronisiert — JS8 braucht ±1 s Genauigkeit.</div>
      {/if}
    {/if}
    {#if rxMode === "rtty" && rttyOptions}
      <div class="row">
        <div class="field">
          <label for="rxRttyMark">Mark Hz</label>
          <input id="rxRttyMark" type="number" min={rttyOptions.mark_hz_range[0]} max={rttyOptions.mark_hz_range[1]}
            step="5" bind:value={rxRtty.mark_hz} on:change={selectRxMode} />
        </div>
        <div class="field">
          <label for="rxRttyShift">Shift</label>
          <select id="rxRttyShift" bind:value={rxRtty.shift_hz} on:change={selectRxMode}>
            {#each rttyOptions.shift_hz_choices as v}<option value={v}>{v} Hz</option>{/each}
          </select>
        </div>
        <div class="field">
          <label for="rxRttyBaud">Baud</label>
          <select id="rxRttyBaud" bind:value={rxRtty.baud} on:change={selectRxMode}>
            {#each rttyOptions.baud_choices as v}<option value={v}>{v}</option>{/each}
          </select>
        </div>
        <label class="check"><input type="checkbox" bind:checked={rxRtty.reverse} on:change={selectRxMode} /> Reverse</label>
        <span class="dim">USB, Mark/Space-Töne im Audio · AFC läuft mit</span>
      </div>
    {/if}

    <div class="wf-area" bind:clientHeight={wfAreaHeight}>
    <Waterfall bind:this={waterfall} height={wfAreaHeight} {floorDb} {ceilingDb} zoom={serverZoom ? 1 : zoom} autoLevel={autoLevel && !keyed}
      markers={[
        ...(rxMode === "ft8" ? [{ hz: rxFreqHz + 200, widthHz: 2800, color: "rgba(62, 166, 255, 0.18)", label: "FT8" }] : []),
        ...(rxMode === "js8" ? [{ hz: rxFreqHz + 200, widthHz: 2800, color: "rgba(62, 166, 255, 0.18)", label: "JS8" }] : []),
        // receive bandwidth of the current mode (features.rx_bands: [low, high] offsets from the RX frequency)
        ...(rxConnected && features.rx_bands?.[rxMode] ? [{
          hz: rxFreqHz + features.rx_bands[rxMode][0], widthHz: features.rx_bands[rxMode][1] - features.rx_bands[rxMode][0],
          color: "rgba(137, 147, 168, 0.12)", edgeColor: "rgba(170, 180, 200, 0.7)", label: "" }] : []),
        { hz: rxFreqHz, color: "#8993a8", label: "RX" },
        ...(txConnected ? [{ hz: txFreqHz, color: keyed ? "#ff4d4d" : "#f5c211", label: "TX" }] : []),
        // FT8: where our own signal sits (dial + offset, 8 tones = 50 Hz)
        ...(txConnected && txMode === "ft8" ? [{ hz: txFreqHz + Number(ft8Tx.offset_hz), widthHz: 50,
          color: keyed ? "rgba(255, 77, 77, 0.45)" : "rgba(245, 194, 17, 0.3)", label: "FT8 TX" }] : []),
        // JS8: our own signal (dial + offset, 8 tones: 25-160 Hz depending on the speed)
        ...(txConnected && txMode === "js8" ? [{ hz: txFreqHz + Number(js8Tx.offset_hz),
          widthHz: js8Options?.bandwidth_hz[js8Tx.submode] ?? 50,
          color: keyed ? "rgba(255, 77, 77, 0.45)" : "rgba(245, 194, 17, 0.3)", label: "JS8 TX" }] : []),
      ]}
      onClickFreq={onWaterfallClick}
      onAutoLevel={(f, c) => { floorDb = f; ceilingDb = c; }} />
    </div>
    {#if rxError}<div class="mic-error">Empfänger: {rxError}</div>{/if}
    {#if !rxConnected}
      <div class="dim hint">Empfänger nicht verbunden — „Verbinden“ startet ihn im gewählten Modus.</div>
    {/if}

    <div class="row sliders wf-controls">
      <div class="field">
        <label for="floorDb">Floor {floorDb} dB</label>
        <input id="floorDb" type="range" min="-140" max="0" bind:value={floorDb} on:input={() => (autoLevel = false)} />
      </div>
      <div class="field">
        <label for="ceilingDb">Ceiling {ceilingDb} dB</label>
        <input id="ceilingDb" type="range" min="-100" max="40" bind:value={ceilingDb} on:input={() => (autoLevel = false)} />
      </div>
      <div class="field">
        <label for="zoomInput">Zoom ×{zoom}</label>
        <input id="zoomInput" type="range" min="0" max={zoomSteps.length - 1} step="1" bind:value={zoomIndex}
          on:change={onZoomChange} />
      </div>
      {#if features.fft_avg_max}
        <div class="field">
          <label for="fftAvg">Mittelung {fftAvg === 1 ? "aus" : `${fftAvg} Zeilen`}</label>
          <input id="fftAvg" type="range" min="1" max={features.fft_avg_max} step="1" bind:value={fftAvg}
            on:change={() => setRxDisplay("fft_avg", fftAvg)} />
        </div>
      {/if}
      {#if features.fft_sizes}
        <div class="field narrow">
          <label for="fftSize">FFT</label>
          <select id="fftSize" bind:value={fftSize} on:change={() => setRxDisplay("fft_size", fftSize)}>
            {#each features.fft_sizes as n}<option value={n}>{n}</option>{/each}
          </select>
        </div>
      {/if}
      <label class="check auto-level"><input type="checkbox" bind:checked={autoLevel} /> Auto-Pegel</label>
    </div>
  </section>

  <section class="panel tx-panel" class:keyed>
    <div class="panel-title">Senden (TX)</div>

    <div class="row">
      <select bind:value={txDeviceType} disabled={txConnected}>
        {#each txDeviceTypes as [v, l]}<option value={v}>{l}</option>{/each}
      </select>
      <button on:click={scanTx} disabled={txConnected}>Scan</button>
      <select bind:value={txConnection} disabled={txConnected}>
        <option value="">(auto)</option>
        {#each txScanned as [v, l]}<option value={v}>{l}</option>{/each}
      </select>
      {#if !txConnected}
        <button class="primary" on:click={connectTx}>Verbinden</button>
      {:else}
        <button on:click={disconnectTx}>Trennen</button>
      {/if}
    </div>

    <div class="row">
      <FreqInput value={txFreqHz} onCommit={tuneTx} size="large" disabled={keyed || (txMode === "meshcore" && txConnected)} />
      <button on:click={() => tuneTx(rxFreqHz)} disabled={keyed || (txMode === "meshcore" && txConnected)} title="RX-Frequenz übernehmen">= RX</button>
      <div class="field narrow">
        <label for="txPpm" title="Oszillator-Korrektur des Senders (positiv = Gerät liegt zu hoch)">Korr. ppm</label>
        <input id="txPpm" class="ppm" type="number" step="0.1" bind:value={txPpm} disabled={keyed}
          on:change={() => client.request("set_gain", { direction: "tx", name: "freq_correction_ppm", value: Number(txPpm) })} />
      </div>
    </div>

    <div class="row">
      <select id="txModeSel" bind:value={txMode} on:change={selectTxMode} disabled={!txConnected || keyed || !!ft8Armed || !!js8Armed}>
        {#each txModes as [v, l]}<option value={v}>{l}</option>{/each}
      </select>
      {#if txMode === "fm"}
        <div class="field">
          <label for="fmDeviation">Hub</label>
          <select id="fmDeviation" bind:value={fmDeviationHz} on:change={selectTxMode}>
            {#each fmOptions?.deviation_choices_hz ?? [] as d}
              <option value={d}>&plusmn;{(d / 1000).toFixed(1)} kHz {d <= 2500 ? "(schmal)" : "(breit)"}</option>
            {/each}
          </select>
        </div>
        <div class="field">
          <label for="ctcssHz">CTCSS</label>
          <select id="ctcssHz" bind:value={ctcssHz} on:change={selectTxMode}>
            <option value="">aus</option>
            {#each fmOptions?.ctcss_tones_hz ?? [] as t}
              <option value={t}>{t.toFixed(1)} Hz</option>
            {/each}
          </select>
        </div>
        <label class="check">
          <input type="checkbox" bind:checked={fmPreemphasis} on:change={selectTxMode} />
          Pre-Emphasis 750 &micro;s
        </label>
      {:else if txMode === "m17"}
        <div class="field">
          <label for="srcCallsign">Quell-Rufzeichen</label>
          <input id="srcCallsign" type="text" bind:value={srcCallsign} on:change={selectTxMode} />
        </div>
        <div class="field">
          <label for="dstCallsign">Ziel</label>
          <input id="dstCallsign" type="text" bind:value={dstCallsign} on:change={selectTxMode} />
        </div>
      {:else if txMode === "pocsag"}
        <div class="field">
          <label for="ric">RIC</label>
          <input id="ric" type="number" bind:value={ric} on:change={selectTxMode} />
        </div>
        <div class="field grow">
          <label for="pocsagText">Text</label>
          <input id="pocsagText" type="text" bind:value={pocsagText} on:change={selectTxMode} />
        </div>
      {:else if txMode === "meshcore"}
        <div class="field narrow">
          <label for="mcPreset">Preset</label>
          <select id="mcPreset" bind:value={meshcoreTx.preset} on:change={selectTxMode}>
            {#each meshcorePresets as p, i}<option value={i}>{p.name}</option>{/each}
          </select>
        </div>
        <div class="field narrow">
          <label for="mcKind">Senden</label>
          <select id="mcKind" bind:value={meshcoreTx.kind} on:change={selectTxMode}>
            <option value="advert">Advert</option>
            <option value="group">Kanal-Text</option>
            <option value="direct">Direktnachricht</option>
          </select>
        </div>
        <div class="field narrow">
          <label for="mcRoute">Route</label>
          <select id="mcRoute" bind:value={meshcoreTx.route} on:change={selectTxMode} title="Flood löst fremde Repeater aus; Direct bleibt ohne Weiterleitung beim direkten Empfänger.">
            <option value="direct">Direct (ohne Weiterleitung)</option>
            <option value="flood">Flood (über Repeater)</option>
          </select>
        </div>
        <div class="field narrow">
          <label for="mcName">Name</label>
          <input id="mcName" type="text" maxlength="32" placeholder={stationCall} bind:value={meshcoreTx.name} on:change={selectTxMode} />
        </div>
        {#if meshcoreTx.kind === "advert"}
          <div class="field narrow">
            <label for="mcRole">Rolle</label>
            <select id="mcRole" bind:value={meshcoreTx.role} on:change={selectTxMode}>
              <option value={1}>Chat</option><option value={2}>Repeater</option><option value={3}>Room Server</option><option value={4}>Sensor</option>
            </select>
          </div>
          <label class="check" title="Sendet die Mitte des Locators aus den Stationsdaten mit."><input type="checkbox" bind:checked={meshcoreTx.with_position} on:change={selectTxMode} /> Position</label>
        {:else}
          {#if meshcoreTx.kind === "group"}
            <div class="field narrow">
              <label for="mcChannel">Kanal</label>
              <select id="mcChannel" bind:value={meshcoreTx.channel} on:change={selectTxMode}>
                <option value="Public">Public</option>
                {#each meshcoreChannels as c (c.name)}<option value={c.name}>{c.name}</option>{/each}
              </select>
            </div>
          {:else}
            <div class="field narrow">
              <label for="mcNode">Gehörte Node</label>
              <select id="mcNode" value="" on:change={(e) => { meshcoreTx.recipient = e.currentTarget.value; selectTxMode(); }}>
                <option value="">wählen…</option>
                {#each meshcoreList as n (n.label)}<option value={n.icao}>{n.callsign || n.icao?.slice(0, 12)}</option>{/each}
              </select>
            </div>
            <div class="field grow">
              <label for="mcRecipient">Öffentlicher Schlüssel</label>
              <input id="mcRecipient" class="mono" type="text" maxlength="64" bind:value={meshcoreTx.recipient} on:change={selectTxMode} />
            </div>
          {/if}
          <div class="field grow">
            <label for="mcText">Text</label>
            <input id="mcText" type="text" maxlength="180" bind:value={meshcoreTx.text} on:change={selectTxMode} />
          </div>
        {/if}
        <span class="dim">
          Sendet auf der Preset-Frequenz, nicht im Amateurfunkband; Text ist immer verschlüsselt. Duty-Cycle höchstens 10 %.
          {meshcoreSendInfo}
        </span>
      {:else if txMode === "aprs"}
        <div class="field narrow">
          <label for="aprsKind">Senden</label>
          <select id="aprsKind" bind:value={aprsTx.kind} on:change={selectTxMode}>
            <option value="beacon">Positionsbake</option>
            <option value="message">Nachricht</option>
          </select>
        </div>
        <div class="field narrow">
          <label for="aprsPath">Pfad</label>
          <select id="aprsPath" bind:value={aprsTx.path} on:change={selectTxMode}>
            <option value="WIDE1-1,WIDE2-1">WIDE1-1,WIDE2-1</option>
            <option value="WIDE2-1">WIDE2-1</option>
            <option value="none">keiner</option>
          </select>
        </div>
        {#if aprsTx.kind === "beacon"}
          <div class="field narrow">
            <label for="aprsSymbol">Symbol</label>
            <input id="aprsSymbol" type="text" maxlength="2" bind:value={aprsTx.symbol} on:change={selectTxMode} />
          </div>
          <div class="field grow">
            <label for="aprsComment">Kommentar</label>
            <input id="aprsComment" type="text" maxlength="43" bind:value={aprsTx.comment} on:change={selectTxMode} />
          </div>
        {:else}
          <div class="field narrow">
            <label for="aprsTo">An</label>
            <input id="aprsTo" type="text" maxlength="9" bind:value={aprsTx.to} on:change={selectTxMode} />
          </div>
          <div class="field grow">
            <label for="aprsText">Text</label>
            <input id="aprsText" type="text" maxlength="67" bind:value={aprsTx.text} on:change={selectTxMode} />
          </div>
        {/if}
        <button class="small" title="Stellt nur die Frequenz ein; gesendet wird erst per Klick auf Aussenden." on:click={() => tuneTx(144_800_000)}>144,800 MHz</button>
        <span class="dim">
          {stationSaved.call || "kein Rufzeichen"}
          {aprsTx.kind === "beacon" ? `· Position: Mitte von ${stationSaved.locator || "(kein Locator)"}` : ""}
          · Kanal wird geteilt: möglichst nur eine Sendung je 30 s
        </span>
      {:else if txMode === "rade"}
        <label class="check" title="End-of-Over-Kennung nach dem Loslassen (in pluto-tx noch nicht auf Hardware verifiziert)">
          <input type="checkbox" bind:checked={radeEoo} on:change={selectTxMode} /> End-of-Over senden
        </label>
      {/if}
    </div>
    {#if txMode === "jtty" && jttyOptions}
      <div class="row">
        <div class="field grow">
          <label for="jttyText">Text ({jttyTx.text.length}/{jttyOptions.max_text_len})</label>
          <input id="jttyText" type="text" maxlength={jttyOptions.max_text_len} placeholder="CQ {stationCall || 'DA2JH'} CQ" bind:value={jttyTx.text}
            on:input={jttyAskPreview} on:change={selectTxMode} />
        </div>
        <div class="field narrow">
          <label for="jttyTone">Audio Hz</label>
          <input id="jttyTone" type="number" min={jttyOptions.tone_range_hz[0]} max={jttyOptions.tone_range_hz[1]} step="10" bind:value={jttyTx.tone_hz} on:change={selectTxMode} />
        </div>
        <div class="field">
          <label for="txJttyDial">Treffpunkt</label>
          <select id="txJttyDial" value="" on:change={(e) => { if (e.currentTarget.value) tuneTx(Number(e.currentTarget.value)); e.currentTarget.value = ""; }}>
            <option value="">wählen …</option>
            {#each jttyOptions.dial_freqs_hz as hz}<option value={hz}>{(hz / 1e6).toFixed(3)} MHz</option>{/each}
          </select>
        </div>
        <label class="check" title="Gleicht die Drift des Pluto-Oszillators während der Sendung aus, vor allem auf 23 cm wichtig."><input type="checkbox" bind:checked={jttyTx.drift_comp} on:change={selectTxMode} /> Driftausgleich</label>
      </div>
      {#if jttyPreview && jttyPreview.text === jttyTx.text}
        {#if jttyPreview.problem}
          <div class="mic-error">{jttyPreview.problem}</div>
        {:else}
          <div class="dim">Gesendet wird: {jttyPreview.canonical} · {jttyPreview.frames} Rahmen · {jttyPreview.duration_s} s
            {#if jttyPreview.substituted}· Zeichen, die JTTY nicht kennt, gehen als # hinaus{/if}</div>
        {/if}
      {/if}
    {/if}
    {#if txMode === "rtty" && rttyOptions}
      <div class="row">
        <div class="field grow">
          <label for="rttyText">Text ({rttyTxText.length}/{rttyOptions.max_text_len})</label>
          <input id="rttyText" type="text" maxlength={rttyOptions.max_text_len} bind:value={rttyTxText} on:change={selectTxMode} />
        </div>
      </div>
      <div class="row">
        <div class="field">
          <label for="txRttyMark">Mark Hz</label>
          <input id="txRttyMark" type="number" min={rttyOptions.mark_hz_range[0]} max={rttyOptions.mark_hz_range[1]}
            step="5" bind:value={txRtty.mark_hz} on:change={selectTxMode} />
        </div>
        <div class="field">
          <label for="txRttyShift">Shift</label>
          <select id="txRttyShift" bind:value={txRtty.shift_hz} on:change={selectTxMode}>
            {#each rttyOptions.shift_hz_choices as v}<option value={v}>{v} Hz</option>{/each}
          </select>
        </div>
        <div class="field">
          <label for="txRttyBaud">Baud</label>
          <select id="txRttyBaud" bind:value={txRtty.baud} on:change={selectTxMode}>
            {#each rttyOptions.baud_choices as v}<option value={v}>{v}</option>{/each}
          </select>
        </div>
        <label class="check"><input type="checkbox" bind:checked={txRtty.reverse} on:change={selectTxMode} /> Reverse</label>
      </div>
    {:else if txMode === "digitext" && digitextOptions}
      <div class="row">
        <div class="field grow">
          <label for="dtText">Text ({digitext.text.length}/{digitextOptions.max_text_len})</label>
          <input id="dtText" type="text" maxlength={digitextOptions.max_text_len} bind:value={digitext.text} on:change={selectTxMode} />
        </div>
      </div>
      <div class="row">
        <div class="field">
          <label for="dtLayout">Anordnung</label>
          <select id="dtLayout" bind:value={digitext.layout} on:change={selectTxMode}>
            <option value="horizontal">horizontal</option>
            <option value="vertical">vertikal</option>
          </select>
        </div>
        <div class="field">
          <label for="dtZoom">Schriftgröße ×{digitext.zoom}</label>
          <input id="dtZoom" type="range" min={digitextOptions.zoom_range[0]} max={digitextOptions.zoom_range[1]} step="1"
            bind:value={digitext.zoom} on:change={selectTxMode} />
        </div>
        <div class="field">
          <label for="dtMinFreq">Abstand zum Träger {digitext.min_freq_hz} Hz</label>
          <input id="dtMinFreq" type="range" min={digitextOptions.min_freq_hz_range[0]} max={digitextOptions.min_freq_hz_range[1]}
            step="100" bind:value={digitext.min_freq_hz} on:change={selectTxMode} />
        </div>
      </div>
      <div class="dim">Erscheint im Wasserfall oberhalb der Sendefrequenz (USB + Abstand) — zum Mitlesen reinzoomen.</div>
    {:else if txMode === "ft8" && ft8Options}
      <fieldset class="ft8-tx" disabled={!!ft8Armed}>
        <div class="row">
          <div class="field">
            <label for="ft8Kind">Nachricht</label>
            <select id="ft8Kind" bind:value={ft8Tx.kind} on:change={selectTxMode}>
              {#each ft8Options.message_kinds as k}<option value={k}>{FT8_KIND_LABELS[k] ?? k}</option>{/each}
            </select>
          </div>
          {#if ft8Tx.kind === "free"}
            <div class="field grow">
              <label for="ft8Free">Freitext ({ft8Tx.free_text.length}/{ft8Options.free_text_max})</label>
              <input id="ft8Free" type="text" maxlength={ft8Options.free_text_max} bind:value={ft8Tx.free_text}
                on:change={selectTxMode} />
            </div>
          {:else if ft8Tx.kind !== "cq"}
            <div class="field">
              <label for="ft8Dx">DX-Rufzeichen</label>
              <input id="ft8Dx" type="text" class="callsign" bind:value={ft8Tx.dx_call} on:change={selectTxMode}
                placeholder="Klick auf Decode" />
            </div>
            {#if ft8Tx.kind === "report" || ft8Tx.kind === "r_report"}
              <div class="field narrow">
                <label for="ft8Report">Rapport dB</label>
                <input id="ft8Report" type="number" min={ft8Options.report_range_db[0]} max={ft8Options.report_range_db[1]}
                  step="1" bind:value={ft8Tx.report_db} on:change={selectTxMode} />
              </div>
            {/if}
          {/if}
        </div>
        <div class="row">
          <div class="field narrow">
            <label for="ft8Offset">Offset Hz</label>
            <input id="ft8Offset" type="number" min={ft8Options.tone_range_hz[0]} max={ft8Options.tone_range_hz[1]}
              step="10" bind:value={ft8Tx.offset_hz} on:change={selectTxMode} />
          </div>
          <div class="field">
            <label for="ft8Slot">Slot</label>
            <select id="ft8Slot" bind:value={ft8Tx.slot} on:change={selectTxMode}>
              {#each ft8Options.slots as s}<option value={s}>{FT8_SLOT_LABELS[s] ?? s}</option>{/each}
            </select>
          </div>
          <div class="field narrow">
            <label for="ft8Repeat">Aussendungen</label>
            <input id="ft8Repeat" type="number" min="1" max={ft8Options.max_repeats} step="1"
              bind:value={ft8Tx.repeat_count} on:change={selectTxMode} />
          </div>
          <label class="check" title="Gleicht die gemessene Oszillatordrift des Pluto während der Aussendung aus">
            <input type="checkbox" bind:checked={ft8Tx.drift_comp} on:change={selectTxMode} /> Driftkompensation
          </label>
        </div>
      </fieldset>
      <div class="ft8-preview" class:empty={!ft8TxText}>
        {ft8TxText || (stationCall ? "— DX-Rufzeichen fehlt —" : "— eigenes Rufzeichen fehlt (Station) —")}
      </div>
      {#if !clockSynced}<div class="mic-error">Server-Uhr nicht per NTP synchronisiert — FT8-Zeitlage unsicher.</div>{/if}
    {:else if txMode === "js8" && js8Options}
      <fieldset class="ft8-tx" disabled={!!js8Armed}>
        <div class="row">
          <div class="field">
            <label for="js8Kind">Nachricht</label>
            <select id="js8Kind" bind:value={js8Tx.kind} on:change={selectTxMode}>
              {#each js8Options.message_kinds as k}<option value={k}>{JS8_KIND_LABELS[k] ?? k}</option>{/each}
            </select>
          </div>
          {#if ["directed", "snr_query", "snr_reply", "ack"].includes(js8Tx.kind)}
            <div class="field">
              <label for="js8To">An</label>
              <input id="js8To" type="text" class="callsign" bind:value={js8Tx.to} on:change={selectTxMode}
                placeholder="Klick auf Station" />
            </div>
          {/if}
          {#if js8Tx.kind === "snr_reply"}
            <div class="field narrow">
              <label for="js8Snr">Rapport dB</label>
              <input id="js8Snr" type="number" min={js8Options.report_range_db[0]} max={js8Options.report_range_db[1]}
                step="1" bind:value={js8Tx.report_db} on:change={selectTxMode} />
            </div>
          {/if}
        </div>
        {#if ["allcall", "directed", "free"].includes(js8Tx.kind)}
          <div class="row">
            <div class="field grow">
              <label for="js8Text">Text</label>
              <input id="js8Text" type="text" maxlength={js8Options.text_max} bind:value={js8Tx.text}
                on:change={selectTxMode} />
            </div>
          </div>
        {/if}
        <div class="row">
          <div class="field narrow">
            <label for="js8Speed">Speed</label>
            <select id="js8Speed" bind:value={js8Tx.submode} on:change={selectTxMode}>
              {#each js8Options.submodes as sm}<option value={sm}>{JS8_SPEED_LABELS[sm] ?? sm}</option>{/each}
            </select>
          </div>
          <div class="field narrow">
            <label for="js8Offset">Offset Hz</label>
            <input id="js8Offset" type="number" min={js8Options.tone_range_hz[0]}
              max={js8Options.tone_range_hz[1] - (js8Options.bandwidth_hz[js8Tx.submode] ?? 50)}
              step="10" bind:value={js8Tx.offset_hz} on:change={selectTxMode} />
          </div>
          <label class="check" title="Gleicht die gemessene Oszillatordrift des Pluto während jedes Rahmens aus">
            <input type="checkbox" bind:checked={js8Tx.drift_comp} on:change={selectTxMode} /> Driftkompensation
          </label>
        </div>
      </fieldset>
      <div class="ft8-preview" class:empty={!js8TxText}>
        {#if js8TxText}
          {js8TxText}
          <span class="dim">· {js8TxFrames} Rahmen ≈ {Math.round(js8TxDurationS)} s</span>
        {:else}
          — {js8TxProblem || "Nachricht unvollständig"} —
        {/if}
      </div>
      {#if !features.js8?.jsc && js8Tx.submode !== "normal" && ["allcall", "directed", "free"].includes(js8Tx.kind)}
        <div class="dim">Freitext in Fast/Turbo/Slow braucht das JSC-Wörterbuch (./install.sh js8) — sonst Normal wählen.</div>
      {/if}
      {#if !clockSynced}<div class="mic-error">Server-Uhr nicht per NTP synchronisiert — JS8-Zeitlage unsicher.</div>{/if}
    {/if}

    {#if txPower}
      <div class="field">
        <label for="txPower">{txPower.label}: {txPower.value.toFixed(2)} {txPower.unit}
          <span class="dim">(bis {txPower.ceiling} {txPower.unit})</span></label>
        <input id="txPower" type="range" min={txPower.min} max={txPower.ceiling} step="0.25"
          value={txPower.value} on:change={(e) => setTxPower(Number(e.currentTarget.value))} />
        {#each txPower.secondary ?? [] as st (st.name)}
          {#if st.kind === "bool"}
            <label class="check secondary-stage" class:on={!!st.value}>
              <input type="checkbox" checked={!!st.value}
                on:change={(e) => client.request("set_gain", { direction: "tx", name: `stage:${st.name}`, value: e.currentTarget.checked ? 1 : 0 })} />
              {st.name === "AMP" ? "RF-Verstärker (+14 dB)" : st.label}
              <span class="dim">— aus bei jedem neuen Verbinden</span>
            </label>
          {/if}
        {/each}
      </div>
    {/if}

    {#if isAudioMode(txMode)}
      <TxAudioSource bind:kind={srcKind} devices={srcDevices} bind:deviceId={srcDeviceId}
        bind:processing={srcProcessing} bind:gainDb={srcGainDb} bind:loop={srcLoop} fileName={srcFileName}
        fileDurationS={srcFile?.duration ?? 0} fileError={srcFileError} levelDb={micLevelDb} monitor={micMonitor}
        locked={pttHeld} onGrant={grantInputs} onFile={chooseFile}
        onChange={onSourceChange} onDeviceChange={onDeviceSelect}
        onToggleMonitor={toggleMicMonitor} />
    {/if}

    {#if txSettings && isVoiceMode(txMode)}
      <div class="subpanel">
        <div class="subpanel-title">Audio-Aufbereitung ({txMode === "fm" ? "FM" : "SSB"})</div>
        <div class="settings-grid">
          <div class="field">
            <label for="nfGain">NF-Pegel {Math.round(txSettings.nf_gain * 100)} %</label>
            <input id="nfGain" type="range" min="0" max="3" step="0.05" value={txSettings.nf_gain}
              on:change={(e) => setTxSetting("nf_gain", Number(e.currentTarget.value))} />
          </div>
          <div class="field">
            <label class="check"><input type="checkbox" checked={txSettings.gate_enabled}
              on:change={(e) => setTxSetting("gate_enabled", e.currentTarget.checked)} /> Rauschsperre (Gate) {txSettings.gate_threshold_db} dB</label>
            <input type="range" min="-80" max="-20" step="1" value={txSettings.gate_threshold_db} disabled={!txSettings.gate_enabled}
              on:change={(e) => setTxSetting("gate_threshold_db", Number(e.currentTarget.value))} />
          </div>
          <div class="field">
            <label class="check"><input type="checkbox" checked={txSettings.compressor_enabled}
              on:change={(e) => setTxSetting("compressor_enabled", e.currentTarget.checked)} /> Kompressor-Schwelle {txSettings.compressor_threshold_db} dB</label>
            <input type="range" min="-40" max="0" step="1" value={txSettings.compressor_threshold_db} disabled={!txSettings.compressor_enabled}
              on:change={(e) => setTxSetting("compressor_threshold_db", Number(e.currentTarget.value))} />
          </div>
          <div class="field">
            <label for="compRatio">Kompressor-Verhältnis {txSettings.compressor_ratio}:1
              {#if compressorGrDb !== null && keyed}· Reduktion {compressorGrDb} dB{/if}</label>
            <input id="compRatio" type="range" min="1" max="10" step="1" value={txSettings.compressor_ratio} disabled={!txSettings.compressor_enabled}
              on:change={(e) => setTxSetting("compressor_ratio", Number(e.currentTarget.value))} />
          </div>
          <label class="check"><input type="checkbox" checked={txSettings.limiter_enabled}
            on:change={(e) => setTxSetting("limiter_enabled", e.currentTarget.checked)} /> Limiter</label>
          {#if txMode === "fm"}
            <div class="field">
              <label for="subtoneLevel">Subton-Pegel {txSettings.subtone_level_pct} %</label>
              <input id="subtoneLevel" type="range" min="5" max="25" step="1" value={txSettings.subtone_level_pct}
                on:change={(e) => setTxSetting("subtone_level_pct", Number(e.currentTarget.value))} />
            </div>
          {/if}
        </div>
      </div>
    {/if}

    {#if txNeedsRearm}
      <div class="row">
        <button class="primary grow" on:click={selectTxMode}>Sender nach NOTAUS wieder aktivieren</button>
      </div>
    {/if}

    <div class="row ptt-row">
      {#if isAudioMode(txMode)}
        <button
          class="ptt"
          class:active={keyed}
          disabled={!txConnected || txNeedsRearm || !wsConnected}
          on:pointerdown|preventDefault={startAudioTx}
          on:pointerup={stopAudioTx}
          on:pointercancel={stopAudioTx}
          on:pointerleave={stopAudioTx}
          on:contextmenu|preventDefault
        >
          {keyed ? "\u{1F534} SENDET — halten" : pttHeld ? "tastet auf…" : "PTT (halten / Leertaste)"}
        </button>
      {:else if txMode === "ft8"}
        <button class="ptt" class:active={keyed} class:armed={!!ft8Armed && !keyed}
          disabled={!txConnected || txNeedsRearm || !wsConnected || (!ft8Armed && !ft8TxText)} on:click={ft8Ptt}>
          {#if keyed}
            {"\u{1F534}"} SENDET {ft8Armed?.of ? `(${ft8Armed.repetition}/${ft8Armed.of})` : ""} — Abbrechen
          {:else if ft8Armed}
            Scharf · Slot {ft8Armed.slot_utc} in {ft8CountdownS} s
            {ft8Armed.of > 1 ? `(${ft8Armed.repetition}/${ft8Armed.of})` : ""} — Abbrechen
          {:else}
            Scharf schalten
          {/if}
        </button>
      {:else if txMode === "js8"}
        <button class="ptt" class:active={keyed} class:armed={!!js8Armed && !keyed}
          disabled={!txConnected || txNeedsRearm || !wsConnected || (!js8Armed && !js8TxText)} on:click={js8Ptt}>
          {#if keyed}
            {"\u{1F534}"} SENDET Rahmen {Math.min(js8FramesSent + 1, js8Armed?.frames ?? 1)}/{js8Armed?.frames ?? "?"} — Abbrechen
          {:else if js8Armed}
            Scharf · Rahmen {js8FramesSent + 1}/{js8Armed.frames} in {js8CountdownS} s — Abbrechen
          {:else}
            Nachricht senden
          {/if}
        </button>
      {:else}
        <button class="ptt" class:active={keyed} disabled={!txConnected || keyed || txNeedsRearm || !wsConnected} on:click={pocsagPtt}>
          {keyed ? "\u{1F534} SENDET" : "Aussenden"}
        </button>
      {/if}
    </div>
    {#if micError}<div class="mic-error">{micError}</div>{/if}
    {#if txError}<div class="mic-error">Sender: {txError}</div>{/if}
    {#if isAudioMode(txMode) && (keyLatencyMs !== null || txAudioStats)}
      <div class="dim stats">
        {#if keyLatencyMs !== null}<span>Aufgetastet nach {keyLatencyMs} ms</span>{/if}
        {#if txAudioStats}
          <span>
            {txAudioStats.final ? "Letzter Durchgang:" : "Puffer " + txAudioStats.buffer_ms + " ms ·"}
            Mikro {txAudioStats.audio_s} s in {txAudioStats.wall_s} s · max. Lücke {txAudioStats.max_gap_ms} ms ·
            Aussetzer {txAudioStats.underruns} · verworfen {txAudioStats.dropped_ms} ms
          </span>
        {/if}
      </div>
    {/if}
  </section>
</div>

<!-- svelte-ignore a11y-no-static-element-interactions -->
<div class="splitter" title="Ziehen: Höhe von Wasserfall und unterem Bereich ändern · Doppelklick: zurücksetzen"
  on:pointerdown|preventDefault={startResize} on:dblclick={resetBottomHeight}>
  <span></span>
</div>

<section class="panel bottom-panel" style="height: {shownBottomHeight}px">
  <div class="tabs" role="tablist">
    <button role="tab" class:active={bottomTab === "rx"} aria-selected={bottomTab === "rx"}
      on:click={() => (bottomTab = "rx")}>Empfang — {MODE_LABELS[rxMode] ?? rxMode}</button>
    <button role="tab" class:active={bottomTab === "txlog"} aria-selected={bottomTab === "txlog"}
      on:click={() => (bottomTab = "txlog")}>TX-Verlauf</button>
    <button role="tab" class:active={bottomTab === "events"} aria-selected={bottomTab === "events"}
      on:click={() => (bottomTab = "events")}>Events</button>
  </div>

  <div class="tab-body" class:hidden={bottomTab !== "rx"}>
    {#if rxMode === "adsl"}
      <TrafficPanel view={ADSL_VIEW} aircraft={adslList} headline={adslHeadline} station={adslStation} connected={rxConnected}
        tileSetting={features.map_tile_url ?? ""} onClear={clearAdsl} />
    {:else if rxMode === "adsb"}
      <TrafficPanel view={ADSB_VIEW} aircraft={adsbList} headline={adsbHeadline} station={adslStation} connected={rxConnected}
        tileSetting={features.map_tile_url ?? ""} onClear={clearAdsb} />
    {:else if rxMode === "meshcore"}
      <TrafficPanel view={MESHCORE_VIEW} aircraft={meshcoreList} headline={meshcoreHeadline} station={adslStation} connected={rxConnected}
        tileSetting={features.map_tile_url ?? ""} onClear={clearMeshcore}>
        <MeshcoreMessages messages={meshcoreMessages} channels={meshcoreChannels} decryptDm={meshcoreDecryptDm} showUnverified={meshcoreShowUnverified}
          publicKey={meshcorePublicKey}
          onSaveChannel={(name, secret) => client.request("meshcore_channel_set", { name, secret })}
          onDeleteChannel={(name) => client.request("meshcore_channel_delete", { name })}
          onOptions={(options) => client.request("meshcore_options", options)} />
      </TrafficPanel>
    {:else if rxMode === "aprs"}
      <TrafficPanel view={APRS_VIEW} aircraft={aprsList} headline={aprsHeadline} station={adslStation} connected={rxConnected}
        tileSetting={features.map_tile_url ?? ""} onClear={clearAprs}>
        <AprsMessages messages={aprsMessages} myCall={stationCall} notice={aprsNotice} autoAck={aprsAutoAck} canAutoAck={!!stationCall}
          onAutoAck={(enabled) => client.request("aprs_auto_ack", { enabled })} />
      </TrafficPanel>
    {:else if rxMode === "jtty"}
      <JttyPanel messages={jttyList} connected={rxConnected} droppedS={jttyDroppedS} error={jttyError} onClear={() => client.request("jtty_clear", {})} />
    {:else if rxMode === "js8" && rxConnected}
      <Js8Panel messages={js8Messages} periods={js8Periods} status={js8Status} myCall={stationCall}
        onPick={features.js8?.tx ? pickJs8 : null}
        auto={features.js8?.tx ? js8Auto : null} autoEvents={js8AutoEvents} inbox={js8Inbox}
        txReady={txConnected && txMode === "js8"} onAuto={js8AutoRequest} onUseText={useJs8Text} />
    {:else}
      <RxDecoder mode={rxMode} connected={rxConnected} rttyText={rttyRxText} {pocsagCalls} {m17Caller} {radeStatus}
        {ft8Slots} {ft8Status} myCall={stationCall}
        onPickDecode={features.ft8?.tx ? pickFt8Decode : null}
        onClearRtty={() => (rttyRxText = "")} />
    {/if}
  </div>

  <div class="tab-body" class:hidden={bottomTab !== "txlog"}>
    <ul class="tx-log">
      {#each txLog as entry (entry.id)}
        <li>
          <span class="mode-tag">{entry.mode.toUpperCase()}</span>
          <span>{fmtFreq(entry.freq_hz)}</span>
          <span class="dim">{fmtTime(entry.started_at)}</span>
          <span class="dim">{fmtDuration(entry.started_at, entry.ended_at)}</span>
          {#if Object.keys(entry.params).length}
            <span class="dim">{JSON.stringify(entry.params)}</span>
          {/if}
        </li>
      {:else}
        <li class="dim">Noch keine Aussendungen.</li>
      {/each}
    </ul>
  </div>

  <div class="tab-body" class:hidden={bottomTab !== "events"}>
    <ul class="events">
      {#each events as e}
        <li>{e}</li>
      {/each}
    </ul>
  </div>
</section>
</div>
{/if}

<style>
  /* The app fills the browser window exactly: header, the RX/TX row
     (takes all free height), and fixed-height logs at the bottom. Only
     the TX column and the logs scroll internally. */
  .app {
    height: 100vh;
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding: 12px 16px;
  }

  .topbar {
    display: flex;
    align-items: center;
    gap: 12px;
    flex: none;
  }
  .spacer {
    flex: 1;
  }
  .station {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .station input {
    text-transform: uppercase;
    font-family: var(--mono);
  }
  .st-call {
    width: 8em;
  }
  .st-loc {
    width: 6em;
  }
  .status-pill {
    font-size: 0.72rem;
    padding: 3px 10px;
    border-radius: 999px;
    background: var(--danger-dim);
    color: var(--text);
    letter-spacing: 0.03em;
  }
  .status-pill.ok {
    background: #14382a;
    color: var(--ok);
  }

  .layout {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
    gap: 12px;
  }
  /* Grid items default to a min-width of their content's min-content size,
     which lets an unwrapped row of controls blow out the 340px TX column
     past the viewport -- min-width: 0 lets the track's own width win, and
     .row wraps so controls reflow instead of overflowing it. */
  .rx-panel,
  .tx-panel {
    min-width: 0;
    min-height: 0;
  }
  .rx-panel {
    display: flex;
    flex-direction: column;
  }
  .wf-area {
    flex: 1;
    min-height: 220px;
  }
  .tx-panel {
    overflow-y: auto;
  }
  .wf-controls {
    margin: 8px 0 0;
    align-items: flex-end;
  }
  .secondary-stage {
    margin-top: 6px;
  }
  .secondary-stage.on {
    color: #f5c211;
  }
  .volume input[type="range"] {
    width: 120px;
  }
  .rx-gain {
    align-items: flex-end;
  }
  /* RX frequency row: every box on one line -- bottoms aligned, one control height, and each
     control under a label line, so the large frequency display spans label + control exactly. */
  .rx-freq-row {
    align-items: flex-end;
    --ctl-h: 34px;
  }
  .rx-freq-row .field select,
  .rx-freq-row .field button,
  .rx-freq-row .field input[type="number"],
  .rx-freq-row .field .check {
    height: var(--ctl-h);
    box-sizing: border-box;
  }
  .rx-freq-row .field .check {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .rx-freq-row .field input[type="range"] {
    margin: calc((var(--ctl-h) - 4px) / 2) 0;  /* the 4px track, centred in the control height */
  }
  .rx-freq-row .field label.check {
    text-transform: none;
    letter-spacing: normal;
    font-size: 0.85rem;
    color: var(--text);
  }
  .rx-freq-row .field-spacer {
    font-size: 0.7rem;
  }
  .rx-freq-row > .dim {
    line-height: var(--ctl-h);
  }
  .ft8-row {
    align-items: flex-end;
  }
  .slot-clock {
    flex: 1;
    min-width: 200px;
  }
  .slot-label {
    font-family: var(--mono);
    font-size: 0.8rem;
    margin-bottom: 3px;
  }
  .slot-bar {
    height: 6px;
    background: var(--bg-2);
    border-radius: 3px;
    overflow: hidden;
  }
  .slot-fill {
    height: 100%;
    background: var(--accent);
  }
  .slot-fill.odd {
    background: #f5c211;
  }
  .squelch {
    min-width: 220px;
    flex: 1;
  }
  .sq-dot {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--border-light);
    margin-right: 4px;
  }
  .sq-dot.open {
    background: var(--ok);
  }
  .level {
    position: relative;
    height: 6px;
    background: var(--bg-2);
    border-radius: 3px;
    overflow: hidden;
  }
  .level-fill {
    height: 100%;
    background: var(--text-dim);
    transition: width 150ms linear;
  }
  .level-fill.open {
    background: var(--ok);
  }
  .level-mark {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 2px;
    background: var(--danger);
  }
  .rx-gain .field.grow {
    min-width: 160px;
  }
  input.ppm {
    width: 5.5em;
  }
  .wf-controls .field.narrow {
    flex: none;
    min-width: 0;
  }
  .wf-controls .auto-level {
    margin-left: auto;
    flex: none;
    padding-bottom: 2px;
  }
  /* Narrow screens: stacked, and the page scrolls normally instead. */
  /* NOTAUS stays reachable: above the fullscreen map (z-index 2000, which leaves room for it), and in the
     narrow layout, where the page scrolls, fixed in the corner instead of scrolling away. */
  .topbar .danger {
    position: relative;
    z-index: 2100;
  }
  @media (max-width: 1100px) {
    .topbar {
      flex-wrap: wrap;
      padding-right: 104px;
    }
    .topbar .danger {
      position: fixed;
      top: 12px;
      right: 16px;
    }
    .spacer {
      display: none;
    }
    .app {
      height: auto;
      min-height: 100vh;
    }
    .layout {
      grid-template-columns: 1fr;
    }
    .wf-area {
      flex: none;
      height: 420px;
    }
    .tx-panel {
      overflow-y: visible;
    }
  }

  .row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 10px;
    flex-wrap: wrap;
  }
  .row.sliders {
    align-items: stretch;
    gap: 16px;
  }
  .row.sliders .field {
    flex: 1;
    min-width: 90px;
  }

  select,
  input[type="text"],
  input[type="number"] {
    min-width: 0;
  }

  .ptt-row {
    margin-top: 4px;
  }
  button.ptt {
    flex: 1;
    padding: 10px;
    font-weight: 700;
    letter-spacing: 0.03em;
    background: var(--bg-2);
    border: 1px solid var(--border-light);
  }
  button.ptt.active {
    background: var(--danger);
    border-color: var(--danger);
    color: #fff;
    box-shadow: 0 0 14px rgba(255, 77, 77, 0.6);
  }
  /* FT8 series armed: waiting for its slot */
  button.ptt.armed {
    background: #5c3d0f;
    border-color: #f5c211;
    color: #f5c211;
  }
  fieldset.ft8-tx {
    border: none;
    margin: 0;
    padding: 0;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: inherit;
  }
  .ft8-tx input.callsign {
    text-transform: uppercase;
    width: 9em;
  }
  .ft8-preview {
    font-family: var(--mono);
    font-size: 0.95rem;
    padding: 4px 8px;
    background: var(--bg-0);
    border: 1px solid var(--border);
    border-radius: var(--radius);
  }
  .ft8-preview.empty {
    color: var(--text-dim);
    font-size: 0.8rem;
  }

  .tx-panel.keyed {
    border-color: var(--danger);
    box-shadow: 0 0 0 1px var(--danger-dim);
  }
  .tx-panel > .field,
  .subpanel {
    margin-bottom: 12px;
  }
  .subpanel {
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 10px 12px;
    background: var(--bg-0);
  }
  .subpanel-title {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-dim);
    margin-bottom: 8px;
  }
  .settings-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
    gap: 10px 18px;
    align-items: end;
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .field.grow,
  .grow {
    flex: 1;
  }
  .field input[type="range"] {
    width: 100%;
  }
  button.small {
    font-size: 0.72rem;
    padding: 2px 8px;
  }
  .meter {
    height: 10px;
    background: var(--bg-2);
    border-radius: 5px;
    overflow: hidden;
    margin-bottom: 4px;
  }
  .meter-fill {
    height: 100%;
    background: linear-gradient(90deg, #1f8a4c, #33d17a 70%, #f5c211);
    transition: width 60ms linear;
  }
  .meter-fill.hot {
    background: var(--danger);
  }
  .hint {
    margin-top: 6px;
  }
  .stats {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  button.ptt {
    min-height: 64px;
    font-size: 1.05rem;
  }

  .notices {
    flex: none;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .notice {
    text-align: left;
    padding: 8px 12px;
    border-radius: var(--radius);
    border: 1px solid var(--danger);
    background: var(--danger-dim);
    color: var(--text);
    font-size: 0.85rem;
  }
  .notice.info {
    border-color: var(--ok);
    background: #14382a;
  }

  .mic-error {
    color: var(--danger);
    font-size: 0.75rem;
    margin-top: 4px;
  }

  .events {
    overflow-y: auto;
    font-family: var(--mono);
    font-size: 0.72rem;
    list-style: none;
    padding: 0;
    margin: 0;
    color: var(--text-dim);
  }
  .events li {
    padding: 2px 0;
    border-bottom: 1px solid var(--border);
  }

  .loading {
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 100vh;
    color: var(--text-dim);
  }

  /* Divider between the RX/TX row and the bottom panel: dragging it moves
     height between the waterfall (flex: 1) and the tabs. It sits in the
     .app gap, pulled up/down by negative margins so it adds no space. */
  .splitter {
    flex: none;
    height: 12px;
    margin: -12px 0;
    cursor: row-resize;
    display: flex;
    align-items: center;
    justify-content: center;
    touch-action: none;
    z-index: 1;
  }
  .splitter span {
    width: 48px;
    height: 4px;
    border-radius: 2px;
    background: var(--border-light);
  }
  .splitter:hover span {
    background: var(--accent);
  }
  .freq-locked {
    font-size: 0.72rem;
    line-height: 1.25;
    color: var(--text-dim);
    align-self: center;
  }
  .bottom-panel {
    flex: none;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    padding-top: 8px;
  }
  .tabs {
    display: flex;
    gap: 4px;
    border-bottom: 1px solid var(--border);
    margin-bottom: 8px;
    flex: none;
  }
  .tabs button {
    background: none;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0;
    padding: 4px 12px 6px;
    color: var(--text-dim);
    font-size: 0.78rem;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    font-weight: 600;
  }
  .tabs button:hover {
    color: var(--text);
  }
  .tabs button.active {
    color: var(--text);
    border-bottom-color: var(--accent);
  }
  .tab-body {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .tab-body.hidden {
    display: none;
  }
  .tab-body ul {
    flex: 1;
    min-height: 0;
  }

  .tx-log {
    overflow-y: auto;
    font-size: 0.78rem;
    list-style: none;
    padding: 0;
    margin: 0;
  }
  .tx-log li {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    padding: 4px 0;
    border-bottom: 1px solid var(--border);
  }
  .mode-tag {
    font-family: var(--mono);
    font-weight: 700;
    color: var(--accent);
    min-width: 4.5em;
  }
  .dim {
    color: var(--text-dim);
    font-size: 0.75rem;
  }
</style>
