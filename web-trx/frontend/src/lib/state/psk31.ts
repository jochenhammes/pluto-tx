/** Received PSK31 characters onto the running text. Stations end lines with CR (sometimes CR LF) and correct
 * typos with backspace; other control characters are noise (pluto_advanced_rx/psk31_state.py does the same). */
export function appendPsk31(text: string, chunk: string): string {
  for (const ch of chunk) {
    if (ch === "\r" || ch === "\n") text += "\n";
    else if (ch === "\b") {
      if (text && !text.endsWith("\n")) text = text.slice(0, -1); // never back into a finished line
    } else if (ch >= " " && ch !== "\x7f") text += ch;
  }
  return text.slice(-20000);
}
