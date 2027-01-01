/** Names of modes: radio terms, the same in every language, and short for buttons. */
export const MODE_SHORT: Record<string, string> = {
  fm: "FM", ssb: "USB", lsb: "LSB", m17: "M17", dmr: "DMR", dstar: "D-STAR", c4fm: "C4FM", rade: "RADE", wfm: "WFM", rtty: "RTTY", psk31: "PSK31",
  digitext: "WF-Text", pocsag: "POCSAG", jtty: "JTTY", aprs: "APRS", meshcore: "MeshCore", ft8: "FT8", js8: "JS8",
  adsb: "ADS-B", adsl: "ADS-L",
};
export const modeName = (mode: string): string => MODE_SHORT[mode] ?? mode.toUpperCase();

/** Receive modes in which the server says which digital voice mode it sees on the channel. */
export const DV_DETECT_MODES = ["fm", "m17", "dmr", "dstar", "c4fm"];

/** The views of the rail and the modes each offers. */
export const VIEW_MODES: Record<string, string[]> = {
  voice: ["fm", "ssb", "lsb", "m17", "dmr", "dstar", "c4fm", "rade", "wfm"],
  text: ["rtty", "psk31", "jtty", "pocsag", "aprs", "meshcore", "digitext"],
  slots: ["ft8", "js8"],
  map: ["adsb", "adsl", "aprs", "meshcore"],
};
export function viewOfMode(mode: string): "voice" | "text" | "slots" | "map" {
  if (mode === "adsb" || mode === "adsl") return "map";
  for (const view of ["voice", "text", "slots"] as const) if (VIEW_MODES[view].includes(mode)) return view;
  return "voice";
}
