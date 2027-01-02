/** Which layout the screen gets (UX concept section 4). */
function query(q: string): { matches: boolean } {
  const state = $state({ matches: false });
  const list = globalThis.matchMedia?.(q);
  if (list) {
    state.matches = list.matches;
    list.addEventListener("change", (e) => (state.matches = e.matches));
  }
  return state;
}

export const phone = query("(max-width: 699px), (max-height: 500px) and (pointer: coarse)");
export const touch = query("(pointer: coarse)");
export const portrait = query("(max-width: 1050px) and (orientation: portrait)");
