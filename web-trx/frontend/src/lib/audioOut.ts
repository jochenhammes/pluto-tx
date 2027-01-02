/**
 * What the browser plays: one channel per receiver (volume, left/right), fed either by the WebRTC track or by the
 * PCM chunks from the WebSocket (rx-player.worklet.js). Starts on a user gesture (browsers, iOS in particular,
 * keep audio muted until then).
 */
import rxWorkletUrl from "./worklets/rx-player.worklet.js?url";

export interface PlayerStats {
  bufferedMs: number;
  underruns: number;
  droppedMs: number;
}

interface Channel {
  gain: GainNode;
  pan: StereoPannerNode | null;
  worklet: AudioWorkletNode | null;
  source: MediaStreamAudioSourceNode | null;
  volume: number;
}

export class AudioOut {
  private ctx: AudioContext | null = null;
  private channels = new Map<number, Channel>();
  private streams = new Map<number, MediaStream>();
  private elements = new Map<number, HTMLAudioElement>();
  private ready = false;
  private volumes = new Map<number, number>();
  private pans = new Map<number, number>();

  onStats: (rx: number, s: PlayerStats) => void = () => {};
  /** The context was suspended or resumed (iOS: call, lock screen). */
  onState: (running: boolean) => void = () => {};

  get running(): boolean {
    return this.ctx?.state === "running";
  }
  get started(): boolean {
    return this.ctx !== null;
  }

  /** Call from a click or tap. */
  async start(): Promise<void> {
    if (!this.ctx) {
      const ctx = new AudioContext({ latencyHint: "interactive" });
      this.ctx = ctx;
      ctx.onstatechange = () => this.ctx === ctx && this.onState(ctx.state === "running");
      await ctx.resume().catch(() => {});
      await ctx.audioWorklet.addModule(rxWorkletUrl);
      if (this.ctx !== ctx) return; // stopped meanwhile
      this.ready = true;
      for (const [rx, stream] of this.streams) this.attach(rx, stream);
    }
    await this.ctx.resume().catch(() => {});
    this.onState(this.running);
  }

  private channel(rx: number): Channel | null {
    const ctx = this.ctx;
    if (!ctx || !this.ready) return null;
    let c = this.channels.get(rx);
    if (!c) {
      const gain = ctx.createGain();
      const pan = typeof ctx.createStereoPanner === "function" ? ctx.createStereoPanner() : null;
      gain.gain.value = this.volumes.get(rx) ?? 1;
      if (pan) {
        pan.pan.value = this.pans.get(rx) ?? 0;
        gain.connect(pan).connect(ctx.destination);
      } else {
        gain.connect(ctx.destination);
      }
      c = { gain, pan, worklet: null, source: null, volume: gain.gain.value };
      this.channels.set(rx, c);
    }
    return c;
  }

  /** `channels` 2: interleaved left/right (WFM). */
  push(rx: number, pcm16: Int16Array, sampleRateHz: number, channels: number): void {
    const c = this.channel(rx);
    if (!c) return;
    if (!c.worklet) {
      c.worklet = new AudioWorkletNode(this.ctx!, "rx-player", { outputChannelCount: [2] });
      c.worklet.port.onmessage = (e) => this.onStats(rx, e.data as PlayerStats);
      c.worklet.connect(c.gain);
    }
    c.worklet.port.postMessage({ pcm16, rate: sampleRateHz, channels }, [pcm16.buffer]);
  }

  /** The WebRTC track of a receiver. */
  setStream(rx: number, stream: MediaStream): void {
    this.streams.set(rx, stream);
    this.hold(rx, stream);
    if (this.ready) this.attach(rx, stream);
  }

  /**
   * A muted media element that takes the stream from the moment it arrives, also before the audio is started (muted
   * playback needs no click): the browser otherwise collects seconds of audio and then stays that far behind.
   * Chrome also plays a WebRTC stream into Web Audio only while a media element holds it.
   */
  private hold(rx: number, stream: MediaStream): void {
    const element = this.elements.get(rx) ?? new Audio();
    element.muted = true;
    element.srcObject = stream;
    void element.play().catch(() => {});
    this.elements.set(rx, element);
  }

  private attach(rx: number, stream: MediaStream): void {
    const c = this.channel(rx);
    if (!c) return;
    c.source?.disconnect();
    if (this.elements.get(rx)?.paused) this.hold(rx, stream); // refused without a click, allowed now
    c.source = this.ctx!.createMediaStreamSource(stream);
    c.source.connect(c.gain);
  }

  clearStreams(): void {
    this.streams.clear();
    for (const element of this.elements.values()) element.srcObject = null;
    this.elements.clear();
    for (const c of this.channels.values()) {
      c.source?.disconnect();
      c.source = null;
    }
  }

  setVolume(rx: number, volume: number): void {
    this.volumes.set(rx, volume);
    const c = this.channels.get(rx);
    if (c && this.ctx) c.gain.gain.setTargetAtTime(volume, this.ctx.currentTime, 0.02);
  }

  /** -1 left, 0 both, 1 right. */
  setPan(rx: number, pan: number): void {
    this.pans.set(rx, pan);
    const c = this.channels.get(rx);
    if (c?.pan && this.ctx) c.pan.pan.setTargetAtTime(pan, this.ctx.currentTime, 0.02);
  }

  /** Stops playing; the WebRTC tracks are kept for the next start(). */
  stop(): void {
    for (const c of this.channels.values()) {
      c.source?.disconnect();
      c.worklet?.disconnect();
      c.gain.disconnect();
    }
    this.channels.clear();
    this.ready = false;
    const ctx = this.ctx;
    this.ctx = null;
    void ctx?.close();
    this.onState(false);
  }
}
