/**
 * The TX audio source of this browser (microphone, line input or file) and the "Mein Audio" settings of it.
 * Sends only between press() and release(): as a WebRTC track if that connection is up, else as PCM over the
 * WebSocket.
 */
import { TxAudioInput, decodeAudioFile, grantAudioInputs, listAudioInputs, type TxSource } from "../audio";
import { decimate } from "../net/protocol";
import type { RtcAudio } from "../net/rtc";
import type { Level } from "../net/levels";
import type { WebTrxClient } from "../net/ws";
import { prefs } from "./prefs.svelte";

// WebRTC: audio captured just before the release is still in the encoder.
const RELEASE_FLUSH_MS = 120;
const MIC_BITRATE: Record<Level, number> = { full: 32_000, eco: 24_000, min: 16_000 };
// PCM fallback: 48 kHz mono reduced by this factor.
const MIC_DECIMATE: Record<Level, number> = { full: 1, eco: 3, min: 6 };

export class Mic {
  private input = new TxAudioInput();
  private source: TxSource | null = null;
  private file: AudioBuffer | null = null;
  private pressed = false;
  private startCtxTime = 0;
  private flushTimer: ReturnType<typeof setTimeout> | null = null;
  private viaRtc = false;

  devices = $state.raw<{ deviceId: string; label: string }[]>([]);
  levelDb = $state(-90);
  monitoring = $state(false);
  fileName = $state("");
  fileDurationS = $state(0);
  fileError = $state("");
  /** Why the input doesn't work (permission, device gone). */
  error = $state("");

  level: Level = "full";

  /** The source stopped while PTT was pressed (file ended, device unplugged): the caller releases PTT. */
  onEnded: (why: "file_end" | "device_gone") => void = () => {};

  constructor(private client: WebTrxClient, private rtc: () => RtcAudio | null) {
    this.input.onChunk = (pcm16, rate, captureTime) => {
      let peak = 0;
      for (let i = 0; i < pcm16.length; i++) peak = Math.max(peak, Math.abs(pcm16[i]));
      this.levelDb = peak > 0 ? 20 * Math.log10(peak / 32768) : -90;
      if (!this.pressed || this.viaRtc || captureTime < this.startCtxTime) return;
      const factor = MIC_DECIMATE[this.level];
      this.client.sendTxAudio(rate / factor, decimate(pcm16, factor));
    };
    this.input.onSourceEnded = (why) => {
      if (why === "device_gone") this.close();
      this.onEnded(why);
    };
    this.input.setGainDb(prefs.source.gainDb);
  }

  get processing(): boolean {
    return prefs.source.processingById[prefs.source.deviceId] ?? true;
  }

  private current(): TxSource | null {
    const s = prefs.source;
    if (s.kind === "file") {
      if (!this.file) return null;
      if (this.source?.kind !== "file" || this.source.buffer !== this.file || this.source.loop !== s.loop)
        this.source = { kind: "file", buffer: this.file, loop: s.loop };
    } else if (this.source?.kind !== "device" || this.source.deviceId !== s.deviceId || this.source.processing !== this.processing) {
      this.source = { kind: "device", deviceId: s.deviceId, processing: this.processing };
    }
    return this.source;
  }

  async refreshDevices(): Promise<void> {
    try {
      this.devices = await listAudioInputs();
    } catch {
      this.devices = [];
    }
    // the chosen input went away while it is in use: never keep transmitting on another input
    const s = prefs.source;
    if (s.kind === "device" && s.deviceId && this.input.isActive && !this.devices.some((d) => d.deviceId === s.deviceId)) {
      this.close();
      this.onEnded("device_gone");
    }
  }

  async grant(): Promise<void> {
    try {
      await grantAudioInputs();
      this.error = "";
    } catch (err) {
      this.error = (err as Error).message;
    }
    await this.refreshDevices();
  }

  async chooseFile(file: File): Promise<void> {
    this.fileError = "";
    try {
      this.file = await decodeAudioFile(file);
      this.fileName = file.name;
      this.fileDurationS = this.file.duration;
    } catch (err) {
      this.file = null;
      this.fileName = "";
      this.fileDurationS = 0;
      this.fileError = (err as Error).message;
    }
    this.changed();
  }

  /** Source, processing, gain or loop changed in prefs. */
  changed(): void {
    this.input.setGainDb(prefs.source.gainDb);
    const before = this.source;
    if (this.current() !== before && this.input.isActive && !this.pressed) {
      const monitored = this.monitoring;
      this.close(); // reopened with the new source on the next PTT or level view
      if (monitored && prefs.source.kind === "device") void this.toggleMonitor();
    }
  }

  async toggleMonitor(): Promise<void> {
    if (this.monitoring) {
      this.monitoring = false;
      if (!this.pressed) this.close();
      return;
    }
    const src = this.current();
    if (!src || src.kind !== "device") return;
    try {
      await this.input.start(src);
      this.monitoring = true;
      this.error = "";
      void this.refreshDevices(); // names appear once recording was allowed
    } catch (err) {
      this.error = (err as Error).message;
    }
  }

  /** PTT pressed: false if there is no usable source. The key request may already be on its way. */
  async press(): Promise<boolean> {
    const src = this.current();
    if (!src) {
      this.error = "no_file";
      return false;
    }
    if (this.flushTimer) clearTimeout(this.flushTimer);
    this.pressed = true;
    this.startCtxTime = this.input.isActive ? this.input.currentTime - 0.05 : 0;
    const rtc = this.rtc();
    this.viaRtc = rtc?.state === "up";
    try {
      // The input stays open after the first PTT (permission prompt, device start-up); audio is only sent
      // while pressed.
      await this.input.start(src);
      this.error = "";
      if (!this.pressed) return true; // released meanwhile
      if (this.viaRtc) {
        void rtc!.setMicBitrate(MIC_BITRATE[this.level]);
        await rtc!.setMic(this.input.track);
        if (!this.pressed) await rtc!.setMic(null);
      }
      if (src.kind === "file" && this.pressed) {
        this.startCtxTime = this.input.currentTime - 0.05; // a file plays from its start, from now on
        this.input.playFromStart();
      }
      return true;
    } catch (err) {
      this.pressed = false;
      this.error = (err as Error).message;
      return false;
    }
  }

  release(): void {
    this.input.stopPlayback();
    if (!this.pressed) return;
    this.pressed = false;
    if (this.viaRtc) {
      this.flushTimer = setTimeout(() => {
        if (!this.pressed) void this.rtc()?.setMic(null);
      }, RELEASE_FLUSH_MS);
    }
  }

  close(): void {
    this.release();
    this.input.stop();
    this.monitoring = false;
    this.levelDb = -90;
    this.source = null;
  }
}
