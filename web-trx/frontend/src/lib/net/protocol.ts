/**
 * Binary frames of the Web-TRX WebSocket, mirroring backend/web_trx/protocol.py (little endian).
 * Text frames are JSON events and requests and need no code here.
 */
export const FRAME_RX_AUDIO = 0x02;
export const FRAME_TX_AUDIO = 0x03;
export const FRAME_RX_AUDIO_STEREO = 0x04;
export const FRAME_SPECTRUM_ROW = 0x05;

export interface SpectrumRow {
  rx: number;
  generation: number;
  centerHz: number;
  spanHz: number;
  /** dB, low to high frequency. */
  row: Float32Array;
}

export interface AudioChunk {
  rx: number;
  sampleRateHz: number;
  /** Interleaved left/right when `channels` is 2. */
  pcm16: Int16Array;
  channels: 1 | 2;
}

export type Frame = ({ kind: "spectrum" } & SpectrumRow) | ({ kind: "audio" } & AudioChunk) | null;

// struct "<BBIddff": type, rx, generation, center_hz, span_hz, db_min, db_step; then one byte per bin
const SPECTRUM_HEADER = 30;
// struct "<BBI": type, rx, sample rate; then int16
const AUDIO_HEADER = 6;

export function decodeFrame(buf: ArrayBuffer): Frame {
  if (buf.byteLength < 1) return null;
  const view = new DataView(buf);
  const type = view.getUint8(0);
  if (type === FRAME_SPECTRUM_ROW && buf.byteLength >= SPECTRUM_HEADER) {
    const dbMin = view.getFloat32(22, true);
    const dbStep = view.getFloat32(26, true);
    const bytes = new Uint8Array(buf, SPECTRUM_HEADER);
    const row = new Float32Array(bytes.length);
    for (let i = 0; i < bytes.length; i++) row[i] = dbMin + bytes[i] * dbStep;
    return {
      kind: "spectrum", rx: view.getUint8(1), generation: view.getUint32(2, true),
      centerHz: view.getFloat64(6, true), spanHz: view.getFloat64(14, true), row,
    };
  }
  if ((type === FRAME_RX_AUDIO || type === FRAME_RX_AUDIO_STEREO) && buf.byteLength >= AUDIO_HEADER) {
    return {
      kind: "audio", rx: view.getUint8(1), sampleRateHz: view.getUint32(2, true),
      pcm16: new Int16Array(buf.slice(AUDIO_HEADER)), channels: type === FRAME_RX_AUDIO_STEREO ? 2 : 1,
    };
  }
  return null;
}

/** struct "<BI": type, sample rate; then mono int16. */
export function encodeTxAudio(sampleRateHz: number, pcm16: Int16Array): Uint8Array {
  const frame = new Uint8Array(5 + pcm16.byteLength);
  const header = new DataView(frame.buffer);
  header.setUint8(0, FRAME_TX_AUDIO);
  header.setUint32(1, sampleRateHz, true);
  frame.set(new Uint8Array(pcm16.buffer, pcm16.byteOffset, pcm16.byteLength), 5);
  return frame;
}

/** Integer decimation with averaging, for the microphone on the WebSocket in the low data levels. */
export function decimate(pcm16: Int16Array, factor: number): Int16Array {
  if (factor <= 1) return pcm16;
  const out = new Int16Array(Math.floor(pcm16.length / factor));
  for (let i = 0; i < out.length; i++) {
    let sum = 0;
    for (let j = 0; j < factor; j++) sum += pcm16[i * factor + j];
    out[i] = Math.round(sum / factor);
  }
  return out;
}
