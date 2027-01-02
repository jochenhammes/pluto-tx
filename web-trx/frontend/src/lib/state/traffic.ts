/**
 * The moving-station lists (ADS-L, ADS-B, APRS, MeshCore): the server sends a snapshot in 'hello' and then only
 * what changed, these classes keep the whole picture. Times are converted to this computer's clock.
 */
import type { TrafficAircraft } from "../trafficViews";
import type { MeshcoreChannel, MeshcoreMessage } from "../MeshcoreMessages.svelte";
import type { AprsMessage } from "../AprsMessages.svelte";

type Dict = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
type ToLocalMs = (serverS: number) => number;

const TRAIL_POINTS = 200;
const ADSB_REMOVE_MS = 15 * 60 * 1000; // as the server does, which only ever reports what changed
const MESSAGES = 200;

function appendTrail(trail: [number, number, number][], point: [number, number, number]): void {
  trail.push(point);
  trail.splice(0, trail.length - TRAIL_POINTS);
}

export class AdslTraffic {
  private aircraft = new Map<string, TrafficAircraft>();
  dirty = false;
  constructor(private toLocalMs: ToLocalMs) {}
  load(snapshot: { aircraft?: Dict[] } | undefined): TrafficAircraft[] {
    this.aircraft.clear();
    for (const a of snapshot?.aircraft ?? []) {
      const trail = (a.trail ?? []) as [number, number, number][];
      this.aircraft.set(String(a.label), {
        ...(a as TrafficAircraft),
        heard_ms: this.toLocalMs(Number(a.time)),
        position_ms: trail.length ? this.toLocalMs(trail[trail.length - 1][0]) : null,
      });
    }
    return this.list();
  }
  packet(e: Dict): void {
    const label = String(e.address_label);
    const old = this.aircraft.get(label);
    const hasPosition = e.lat != null && e.lon != null;
    const trail = old?.trail ?? [];
    if (hasPosition) appendTrail(trail, [Number(e.time), Number(e.lat), Number(e.lon)]);
    // Same rule as AdslState: a field marked invalid (null) replaces the old value, an absent one keeps it.
    this.aircraft.set(label, {
      ...old, ...(e as Partial<TrafficAircraft>), label, trail, packets: (old?.packets ?? 0) + 1,
      heard_ms: Date.now(), position_ms: hasPosition ? Date.now() : (old?.position_ms ?? null),
    });
    this.dirty = true;
  }
  list(): TrafficAircraft[] {
    this.dirty = false;
    return [...this.aircraft.values()];
  }
}

export class AdsbTraffic {
  private aircraft = new Map<string, TrafficAircraft>();
  constructor(private toLocalMs: ToLocalMs) {}
  load(snapshot: { aircraft?: Dict[] } | undefined): TrafficAircraft[] {
    this.aircraft.clear();
    for (const a of snapshot?.aircraft ?? []) {
      this.aircraft.set(String(a.icao), {
        ...(a as TrafficAircraft), label: String(a.icao),
        heard_ms: this.toLocalMs(Number(a.time)),
        position_ms: a.position_time ? this.toLocalMs(Number(a.position_time)) : null,
      });
    }
    return [...this.aircraft.values()];
  }
  update(e: Dict): TrafficAircraft[] {
    for (const a of (e.aircraft ?? []) as Dict[]) {
      const label = String(a.icao);
      const old = this.aircraft.get(label);
      const trail = old?.trail ?? [];
      const time = a.position_time == null ? null : Number(a.position_time);
      if (time != null && a.lat != null && a.lon != null && (trail.length === 0 || trail[trail.length - 1][0] !== time)) {
        appendTrail(trail, [time, Number(a.lat), Number(a.lon)]);
      }
      this.aircraft.set(label, {
        ...old, ...(a as TrafficAircraft), label, trail,
        heard_ms: Date.now(), position_ms: time == null ? null : this.toLocalMs(time),
      });
    }
    const now = Date.now();
    for (const [label, a] of this.aircraft) if (now - a.heard_ms > ADSB_REMOVE_MS) this.aircraft.delete(label);
    return [...this.aircraft.values()];
  }
}

export class AprsTraffic {
  private stations = new Map<string, TrafficAircraft>();
  messages: AprsMessage[] = [];
  constructor(private toLocalMs: ToLocalMs) {}
  private station(a: Dict, old: TrafficAircraft | undefined, trail: [number, number, number][]): TrafficAircraft {
    const time = a.position_time ? Number(a.position_time) : null;
    return {
      ...old, ...(a as TrafficAircraft), label: String(a.label), trail,
      track_deg: (a.course_deg as number | null) ?? null,
      heard_ms: this.toLocalMs(Number(a.time)), position_ms: time == null ? null : this.toLocalMs(time),
    };
  }
  private packets(packets: Dict[]): void {
    for (const p of packets) {
      if (p.kind === "message" || p.kind === "bulletin") {
        this.messages = [...this.messages, {
          direction: "rx" as const, time_ms: this.toLocalMs(Number(p.time)), source: String(p.source),
          addressee: String(p.addressee ?? ""), text: String(p.message ?? ""), message_id: String(p.message_id ?? ""),
        }].slice(-MESSAGES);
      }
      if (p.kind === "ack") {
        this.messages = this.messages.map((m) =>
          m.direction === "tx" && m.addressee === p.source && m.message_id === p.message_id ? { ...m, acked: true } : m);
      }
    }
  }
  load(snapshot: { stations?: Dict[]; packets?: Dict[] } | undefined): TrafficAircraft[] {
    this.stations.clear();
    for (const a of snapshot?.stations ?? []) {
      this.stations.set(String(a.label), this.station(a, undefined, (a.trail ?? []) as [number, number, number][]));
    }
    this.messages = this.messages.filter((m) => m.direction === "tx");
    this.packets(snapshot?.packets ?? []);
    return [...this.stations.values()];
  }
  update(e: Dict): TrafficAircraft[] {
    for (const a of (e.stations ?? []) as Dict[]) {
      const label = String(a.label);
      const old = this.stations.get(label);
      const trail = old?.trail ?? [];
      const time = a.position_time == null ? null : Number(a.position_time);
      if (time != null && a.lat != null && a.lon != null && (trail.length === 0 || trail[trail.length - 1][0] !== time)) {
        appendTrail(trail, [time, Number(a.lat), Number(a.lon)]);
      }
      this.stations.set(label, this.station(a, old, trail));
    }
    this.packets((e.packets ?? []) as Dict[]);
    return [...this.stations.values()];
  }
  sent(e: Dict, ackText: string): void {
    if (e.kind !== "message" && e.kind !== "ack") return;
    this.messages = [...this.messages, {
      direction: "tx" as const, time_ms: Date.now(), source: String(e.source), addressee: String(e.addressee ?? ""),
      text: e.kind === "ack" ? `${ackText} ${e.message_id}` : String(e.message ?? ""),
      message_id: e.kind === "ack" ? "" : String(e.message_id ?? ""),
    }].slice(-MESSAGES);
  }
  clear(): void {
    this.stations.clear();
    this.messages = [];
  }
}

export class MeshcoreTraffic {
  private nodes = new Map<string, TrafficAircraft>();
  messages: MeshcoreMessage[] = [];
  channels: MeshcoreChannel[] = [];
  constructor(private toLocalMs: ToLocalMs) {}
  private node(n: Dict, old: TrafficAircraft | undefined): TrafficAircraft {
    const key = String(n.public_key);
    const heard = this.toLocalMs(Number(n.time));
    return {
      label: key, callsign: String(n.name ?? ""), icao: key, kind: String(n.role ?? ""), trail: [],
      lat: n.latitude == null ? null : Number(n.latitude), lon: n.longitude == null ? null : Number(n.longitude),
      heard_ms: heard, position_ms: n.latitude == null ? null : heard,
      heard_via: n.route == null ? null : String(n.route), packets: (old?.packets ?? 0) + 1,
    };
  }
  message(p: Dict, direction: "rx" | "tx", timeMs: number): MeshcoreMessage {
    return {
      direction, time_ms: timeMs, kind: String(p.kind), channel: String(p.channel ?? ""), verified: p.verified === true,
      sender: String(p.sender ?? p.sender_key ?? p.recipient ?? "").slice(0, 32), text: String(p.text ?? p.type ?? ""),
    };
  }
  private packets(packets: Dict[]): void {
    const shown = packets.filter((p) => p.kind !== "advert");
    if (shown.length) {
      this.messages = [...this.messages, ...shown.map((p) => this.message(p, "rx", this.toLocalMs(Number(p.time))))]
        .slice(-MESSAGES);
    }
  }
  load(s: Dict | undefined): TrafficAircraft[] {
    this.nodes.clear();
    for (const n of (s?.nodes ?? []) as Dict[]) this.nodes.set(String(n.public_key), this.node(n, undefined));
    this.messages = this.messages.filter((m) => m.direction === "tx");
    this.packets((s?.packets ?? []) as Dict[]);
    this.channels = (s?.channels ?? []) as MeshcoreChannel[];
    return [...this.nodes.values()];
  }
  update(e: Dict): TrafficAircraft[] {
    for (const n of (e.nodes ?? []) as Dict[]) {
      this.nodes.set(String(n.public_key), this.node(n, this.nodes.get(String(n.public_key))));
    }
    this.packets((e.packets ?? []) as Dict[]);
    return [...this.nodes.values()];
  }
  sent(e: Dict): void {
    if (e.kind !== "advert") this.messages = [...this.messages, this.message(e, "tx", Date.now())].slice(-MESSAGES);
  }
  clear(): void {
    this.nodes.clear();
    this.messages = [];
  }
}
