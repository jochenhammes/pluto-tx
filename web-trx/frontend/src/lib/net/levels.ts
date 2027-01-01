/**
 * Automatic data level (UX concept section 11): down quickly, up only after the connection was good for a while.
 */
export type Level = "full" | "eco" | "min";
const ORDER: Level[] = ["full", "eco", "min"];
export const UP_AFTER_MS = 15_000;

export interface LinkSample {
  rttMs: number;
  lossPercent: number;
  /** No answer to the last ping in time. */
  timedOut: boolean;
}

export function levelFor(s: LinkSample): Level {
  if (s.timedOut || s.rttMs > 400 || s.lossPercent > 8) return "min";
  if (s.rttMs > 150 || s.lossPercent > 2) return "eco";
  return "full";
}

export class AutoLevel {
  level: Level = "full";
  private worse = 0;
  private betterSince: number | null = null;

  sample(now: number, s: LinkSample): Level {
    const target = levelFor(s);
    const current = ORDER.indexOf(this.level);
    const wanted = ORDER.indexOf(target);
    if (wanted > current) {
      this.betterSince = null;
      // two bad samples in a row: one slow answer alone changes nothing
      if (++this.worse >= 2 || s.timedOut) {
        this.level = target;
        this.worse = 0;
      }
    } else if (wanted < current) {
      this.worse = 0;
      this.betterSince ??= now;
      if (now - this.betterSince >= UP_AFTER_MS) {
        this.level = ORDER[current - 1];
        this.betterSince = now;
      }
    } else {
      this.worse = 0;
      this.betterSince = null;
    }
    return this.level;
  }
}
