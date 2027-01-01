/** Tuning in steps (arrow keys, the tune buttons on touch screens). */

/** The raster one step moves by: the channel spacing where a mode has one, fine steps where one zero-beats. */
export function tuneStepHz(mode: string): number {
  if (mode === "wfm") return 100_000;
  if (mode === "ft8" || mode === "js8") return 500;
  if (["fm", "m17", "dmr", "dstar", "c4fm", "aprs", "pocsag", "meshcore"].includes(mode)) return 12_500;
  return 100; // SSB and what is received in it
}

/** `steps` raster points away from `hz`: off the raster, the first step lands on the next point. */
export function stepped(hz: number, stepHz: number, steps: number): number {
  const position = hz / stepHz;
  const from = steps > 0 ? Math.floor(position + 1e-6) : Math.ceil(position - 1e-6);
  return Math.max(0, (from + steps) * stepHz);
}
