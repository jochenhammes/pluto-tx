/** What the server sends in 'hello' and its events (backend web_trx/session.py, modes.py, radio_backend.py). */

export type GainStage = {
  name: string; label: string; kind: "continuous_db" | "bool"; min: number; max: number;
  step: number; unit: string; default: number | boolean; controls_agc: boolean;
};
export type RxGainInfo = { agc_modes: string[]; default_gain_mode: string | null; stages: GainStage[] };

export interface Features {
  fft_zoom_max?: number;
  fft_avg_max?: number;
  fft_sizes?: number[];
  map_tile_url?: string;
  rx_modes?: string[];
  tx_modes?: string[];
  rx_device_modes?: Record<string, string[]>;
  tx_device_modes?: Record<string, string[]>;
  rx_sample_rates?: Record<string, number[]>;
  rx_gain?: Record<string, RxGainInfo>;
  rx_direct_sampling?: string[];
  /** What a device can do at all. frequency_range_hz null: the program cannot tune it (a radio tuned by hand). */
  rx_device_caps?: Record<string, { frequency_range_hz: [number, number] | null }>;
  tx_device_caps?: Record<string, { frequency_range_hz: [number, number] | null; power: boolean; prepare?: boolean }>;
  rx_bands?: Record<string, [number, number]>;
  tx_timeout_s?: number;
  meshcore?: { presets: { name: string; frequency_hz: number; phy_verified: boolean }[] };
  ft8?: { tx: boolean; rx_backends: string[]; clock_synced: boolean };
  js8?: { tx: boolean; rx_backends: string[]; submodes: string[]; jsc: boolean; clock_synced: boolean };
}

export interface ModeOptions {
  fm: { deviation_choices_hz: number[]; deviation_default_hz: number; preemphasis_default: boolean;
    deemphasis_default: boolean; ctcss_tones_hz: number[];
    dcs_codes?: string[] };
  psk31?: { tone_default_hz: number; tone_range_hz: [number, number]; max_text_len: number };
  wfm?: { deemphasis_choices_us: number[]; deemphasis_default_us: number };
  rtty?: { mark_hz_default: number; mark_hz_range: [number, number]; shift_hz_default: number;
    shift_hz_choices: number[]; baud_default: number; baud_choices: number[]; max_text_len: number };
  digitext?: { layouts: string[]; zoom_range: [number, number]; min_freq_hz_range: [number, number];
    min_freq_hz_default: number; max_text_len: number };
  ft8?: { message_kinds: string[]; free_text_max: number; report_range_db: [number, number];
    tone_range_hz: [number, number]; tone_default_hz: number; slots: string[]; max_repeats: number };
  jtty?: { max_text_len: number; tone_range_hz: [number, number]; tone_default_hz: number; rx_freq_default_hz: number;
    tolerance_default_hz: number; tolerance_range_hz: [number, number]; dial_freqs_hz: number[] };
  js8?: { submodes: string[]; rx_submodes: string[]; submode_default: string; period_s: Record<string, number>;
    bandwidth_hz: Record<string, number>; decoders: string[]; band_hz: [number, number]; message_kinds: string[];
    text_max: number; report_range_db: [number, number]; tone_range_hz: [number, number]; tone_default_hz: number;
    max_frames: number };
}

export type TxPower = {
  label: string; unit: string; min: number; ceiling: number; value: number; max?: number; default_ceiling?: number;
  /** Further switchable stages, e.g. the HackRF's RF amp (+14 dB); off on every new connect. */
  secondary?: Array<{ name: string; label: string; kind: string; min: number; max: number; unit: string;
    value: number | boolean }>;
};

export type TxSettings = {
  nf_gain: number; gate_enabled: boolean; gate_threshold_db: number;
  compressor_enabled: boolean; compressor_threshold_db: number; compressor_ratio: number;
  limiter_enabled: boolean; subtone_level_pct: number;
};

/** ESP32-S3 as transmitter: it has to be prepared, which takes a few seconds and stops the receiver on it. */
export type Prepare = { prepared: boolean; switching: "rx" | "tx" | null };

export type DirSnapshot = {
  device_type: string | null; connection: string | null; mode: string | null; freq_hz: number;
  mode_params: Record<string, unknown>; power?: TxPower | null; settings?: TxSettings | null;
  gains?: Record<string, number | string | boolean>; ft8_armed?: boolean; js8_armed?: boolean; keyed?: boolean;
  rate_locked?: number | null;
  paused?: boolean;
  /** ESP32-S3: its firmware is being loaded. */
  loading?: boolean;
  prepare?: Prepare | null;
  view_center_hz?: number | null;
};

export type Memory = {
  id?: string; name: string; freq_hz: number; mode: string; offset_hz: number; params: Record<string, unknown>;
  rx_device?: string; tx_device?: string;
};

export type Coupling = { configured: boolean; coupled: boolean; rx: number; offset_hz: number };
export type RecordMode = "off" | "manual" | "squelch";
export type Clip = {
  file: string; rx?: number; start: number; duration_s?: number; freq_hz?: number; mode?: string; call?: string | null;
  bytes?: number;
};

export type Level = "full" | "eco" | "min";

export type DmrSlot = {
  slot: number; color_code: number; offset_hz: number; repeater: boolean;
  from?: number; to?: number; group?: boolean; encrypted?: boolean;
};
/** The call on a D-STAR or C4FM channel. */
export type DvCall = {
  mode: "dstar" | "c4fm"; offset_hz: number; from?: string; to?: string; text?: string; rpt1?: string; rpt2?: string;
  via?: string; kind?: string; dgid?: number;
};
export type DmrEntry = { utc: number; at?: string; khz?: number; info: string; text: string; crc_ok?: boolean; lat?: number; lon?: number };

// -- decoder results --------------------------------------------------------------------------------------------
export type PocsagCall = { time: string; ric: number; func: number; text: string; baud: number };
export type RadeStatus = { synced: boolean; snr_db: number; freq_offset_hz: number };
export type Ft8Decode = { snr_db: number; dt_s: number; freq_hz: number; text: string; sender: string | null };
export type Ft8Slot = { slot_start: number; utc: string; decodes: Ft8Decode[] };
export type Ft8Status = { decoder: string | null; slots_decoded: number; last_error: string; clock_synced?: boolean };
