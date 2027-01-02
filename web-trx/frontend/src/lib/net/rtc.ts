/**
 * WebRTC audio (Opus): one incoming track per receiver, one outgoing microphone track. Signalling over the
 * WebSocket ("rtc_offer" / "rtc_answer"), no STUN/TURN -- nothing leaves the LAN or VPN. The order of the media
 * lines is part of the protocol: receiver 1, receiver 2, microphone (backend web_trx/rtc.py).
 */
export type RtcState = "off" | "connecting" | "up" | "failed";

const GATHER_MS = 1000;
const CONNECT_MS = 6000;

export class RtcAudio {
  private pc: RTCPeerConnection | null = null;
  private receivers: RTCRtpTransceiver[] = [];
  private mic: RTCRtpTransceiver | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private lastStats = { lost: 0, received: 0 };
  state: RtcState = "off";

  constructor(
    private send: (request: string, params?: Record<string, unknown>) => void,
    private onState: (state: RtcState) => void,
    private onTrack: (rx: number, stream: MediaStream) => void,
  ) {}

  static get supported(): boolean {
    return typeof RTCPeerConnection !== "undefined";
  }

  private setState(state: RtcState): void {
    if (this.state === state) return;
    this.state = state;
    this.onState(state);
  }

  async start(): Promise<void> {
    this.close();
    const pc = new RTCPeerConnection({ iceServers: [] });
    this.pc = pc;
    this.setState("connecting");
    this.receivers = [1, 2].map(() => pc.addTransceiver("audio", { direction: "recvonly" }));
    this.mic = pc.addTransceiver("audio", { direction: "sendonly" });
    pc.onconnectionstatechange = () => {
      if (this.pc !== pc) return;
      if (pc.connectionState === "connected") {
        if (this.timer) clearTimeout(this.timer);
        this.setState("up");
      } else if (pc.connectionState === "failed") {
        this.fail();
      }
    };
    this.timer = setTimeout(() => this.pc === pc && this.state === "connecting" && this.fail(), CONNECT_MS);
    try {
      const offer = await pc.createOffer();
      await pc.setLocalDescription({ type: "offer", sdp: stereoOpus(offer.sdp!) });
      await gathered(pc);
      if (this.pc === pc) this.send("rtc_offer", { sdp: pc.localDescription!.sdp });
    } catch {
      if (this.pc === pc) this.fail();
    }
  }

  async answer(sdp: string): Promise<void> {
    const pc = this.pc;
    if (!pc) return;
    try {
      await pc.setRemoteDescription({ type: "answer", sdp: stereoOpus(sdp) });
      this.receivers.forEach((t, i) => this.onTrack(i + 1, new MediaStream([t.receiver.track])));
    } catch {
      if (this.pc === pc) this.fail();
    }
  }

  /** The server refused or the network doesn't let it through: audio stays on the WebSocket. */
  fail(): void {
    this.close();
    this.send("rtc_close");
    this.setState("failed");
  }

  /** null: send nothing. */
  async setMic(track: MediaStreamTrack | null): Promise<void> {
    await this.mic?.sender.replaceTrack(track).catch(() => {});
  }

  async setMicBitrate(bps: number): Promise<void> {
    const sender = this.mic?.sender;
    if (!sender) return;
    const params = sender.getParameters();
    if (!params.encodings?.length) params.encodings = [{}];
    params.encodings[0].maxBitrate = bps;
    await sender.setParameters(params).catch(() => {});
  }

  /** Packet loss of the received audio since the last call, in percent; 0 without audio. */
  async lossPercent(): Promise<number> {
    if (!this.pc || this.state !== "up") return 0;
    let lost = 0;
    let received = 0;
    (await this.pc.getStats()).forEach((r) => {
      if (r.type === "inbound-rtp" && r.kind === "audio") {
        lost += r.packetsLost ?? 0;
        received += r.packetsReceived ?? 0;
      }
    });
    const dLost = Math.max(0, lost - this.lastStats.lost);
    const dReceived = Math.max(0, received - this.lastStats.received);
    this.lastStats = { lost, received };
    return dLost + dReceived > 0 ? (100 * dLost) / (dLost + dReceived) : 0;
  }

  close(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    const pc = this.pc;
    this.pc = null;
    this.mic = null;
    this.receivers = [];
    this.lastStats = { lost: 0, received: 0 };
    pc?.close();
    this.setState("off");
  }
}

function gathered(pc: RTCPeerConnection): Promise<void> {
  if (pc.iceGatheringState === "complete") return Promise.resolve();
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      pc.removeEventListener("icegatheringstatechange", check);
      resolve();
    };
    const check = () => pc.iceGatheringState === "complete" && done();
    const timer = setTimeout(done, GATHER_MS);
    pc.addEventListener("icegatheringstatechange", check);
  });
}

/** Lets the Opus decoder keep two channels (WFM stereo). */
export function stereoOpus(sdp: string): string {
  const opus = /a=rtpmap:(\d+) opus\/48000\/2/.exec(sdp)?.[1];
  if (!opus) return sdp;
  return sdp.replace(new RegExp(`a=fmtp:${opus} (?![^\\r\\n]*stereo=1)([^\\r\\n]*)`, "g"), `a=fmtp:${opus} $1;stereo=1;sprop-stereo=1`);
}
