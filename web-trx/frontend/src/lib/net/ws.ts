/**
 * The WebSocket to the server: requests and events as JSON, waterfall and fallback audio as binary frames
 * (protocol.ts). Reconnects on its own and answers the server's heartbeat.
 */
import { decodeFrame, encodeTxAudio, type AudioChunk, type SpectrumRow } from "./protocol";

export interface ServerEvent {
  event: string;
  [key: string]: any; // eslint-disable-line @typescript-eslint/no-explicit-any
}

// Reconnect delays after a lost connection; the last one repeats.
const RECONNECT_DELAYS_MS = [500, 1000, 2000, 5000];

export class WebTrxClient {
  private ws: WebSocket | null = null;
  private url = "";
  private wanted = false; // false after close(): no more reconnects
  private attempt = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  /** Bytes received on this page (for the data rate in the settings). */
  bytesIn = 0;

  onEvent: (e: ServerEvent) => void = () => {};
  onSpectrum: (s: SpectrumRow) => void = () => {};
  onAudio: (a: AudioChunk) => void = () => {};
  onOpen: () => void = () => {};
  /** wasOpen: false if the attempt never got through (server down, or the handshake was refused because the
   * session is no longer valid). code: the close code (4000: the server closed us as unresponsive). */
  onClose: (wasOpen: boolean, code: number) => void = () => {};

  connect(url: string): void {
    this.url = url;
    this.wanted = true;
    this.attempt = 0;
    this.open();
  }

  private open(): void {
    const ws = new WebSocket(this.url);
    let wasOpen = false;
    ws.binaryType = "arraybuffer";
    ws.onopen = () => {
      wasOpen = true;
      this.attempt = 0;
      this.onOpen();
    };
    ws.onclose = (ev: CloseEvent) => {
      if (this.ws === ws) this.ws = null;
      this.onClose(wasOpen, ev.code);
      if (!this.wanted) return;
      const delay = RECONNECT_DELAYS_MS[Math.min(this.attempt++, RECONNECT_DELAYS_MS.length - 1)];
      this.timer = setTimeout(() => this.open(), delay);
    };
    ws.onmessage = (ev: MessageEvent) => {
      if (typeof ev.data === "string") {
        this.bytesIn += ev.data.length;
        const e = JSON.parse(ev.data) as ServerEvent;
        if (e.event === "hb") {
          // Answered right here from the event loop: the proof that this page is alive. No answer for 5 s ends
          // any transmission on the server.
          if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ request: "hb_ack", seq: e.seq }));
          return;
        }
        this.onEvent(e);
        return;
      }
      const data = ev.data as ArrayBuffer;
      this.bytesIn += data.byteLength;
      const frame = decodeFrame(data);
      if (frame?.kind === "spectrum") this.onSpectrum(frame);
      else if (frame?.kind === "audio") this.onAudio(frame);
    };
    this.ws = ws;
  }

  get isOpen(): boolean {
    return this.ws?.readyState === WebSocket.OPEN;
  }

  request(name: string, params: Record<string, unknown> = {}): void {
    if (!this.isOpen) return;
    this.ws?.send(JSON.stringify({ request: name, ...params }));
  }

  sendTxAudio(sampleRateHz: number, pcm16: Int16Array): void {
    if (this.isOpen) this.ws?.send(encodeTxAudio(sampleRateHz, pcm16) as Uint8Array<ArrayBuffer>);
  }

  /** Bytes queued for sending: the upload is congested when this grows. */
  get backlog(): number {
    return this.ws?.bufferedAmount ?? 0;
  }

  close(): void {
    this.wanted = false;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.ws?.close();
    this.ws = null;
  }
}
