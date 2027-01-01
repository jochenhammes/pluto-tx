# DMR senden (Direktmodus): Stand, Test und Plan

Stand 2027-01-01. **Senden und Empfang sind im Direktmodus über Funk mit einem Funkgerät (OpenGD77) geprüft**, mit
Pluto und HackRF in beiden Richtungen. Ein Relais ist nicht gebaut.

## Was es gibt

- GUI `pluto-tx`: Modus **DMR (Direct Mode)** mit eigener DMR-ID, Rufzeichen, Ziel (Talkgroup oder Einzelruf) und
  Color Code. ID und Rufzeichen werden gespeichert.
- CLI: `pluto-cli tx dmr --freq 433450000 --src-id <ID> --callsign <Rufzeichen>`
  (Talkgroup 9, Color Code 1; `--dst-id`, `--private`, `--color-code`).
- Aufbau eines Durchgangs: 2 × Voice LC Header, Superframes (360 ms), 1 × Terminator. Im Embedded LC wechseln sich
  Ruf-LC und Talker Alias ab. Die Sprache kommt rund 360 ms verzögert: die Header und 240 ms
  Pufferreserve, ohne die ein Gerät in Echtzeit leerläuft und die Bursts aus dem 60-ms-Takt geraten.
- Wie bei M17 geht das Mikrofon an Noise Gate und Kompressor vorbei; „Audio Gain“ wirkt.
- Code: `scripts/install/dmr_tx.c` (Bits, AMBE+2, Modulation), `pluto_tx/dmr_codec.py` (Ablauf),
  `pluto_tx/dmr.py` (GNU-Radio-Block). Tests: `tests/test_dmr_tx.py`.

## Was geprüft ist

**Empfang über Funk** (2027-01-01): Aufzeichnung einer Aussendung eines OpenGD77, Simplex 433,450 MHz, HackRF.
Ruf, ID, Color Code und 20 s Sprache dekodiert, gut verständlich. Gemessene Ablage −108 Hz, also rund 0,25 ppm:
Dieser HackRF braucht zum Senden keine Korrektur.

**Senden in Software:** Flowgraph mit Ersatzgerät → eigener DMR-Empfänger. ID, Talkgroup, Einzelruf, Color Code, Talker Alias
und Terminator kommen an, die Sprachhüllkurve passt zum Original. 99-%-Bandbreite 7,6 kHz (DMR: 7K60),
Nachbarkanal rund −62 dB, zwischen den Bursts ist das Basisband null.

**Burst-Takt über Funk** (2027-01-01): dreimal Pluto und einmal HackRF als Sender, RTL-SDR als Empfänger, je ein Ruf:
254 von 254 Bursts im Abstand von 60 ms. Vorher kamen am Pluto einzelne Bursts bis 17 ms zu spät; die Pufferreserve
dagegen prüft `tests/test_dmr_tx.py` (`TimingTests`).

**Mit Funkgerät** (2027-01-01, Simplex 433,450 MHz): Aussendungen von Pluto und HackRF wurden am Funkgerät ohne Probleme
gehört, und Pluto und HackRF haben das Funkgerät empfangen. Damit fällt auch das Bedenken weg, Encoder und Decoder aus
derselben Bibliothek könnten einen gemeinsamen Fehler verdecken. Nicht festgehalten ist, ob das Funkgerät ID und
Rufzeichen anzeigt. Nicht geprüft ist das HF-Signal selbst (LO-Rest in den Pausen, Flanken).

## Test mit einem Funkgerät (OpenGD77)

1. `git pull`, dann `./install.sh dmr` (baut die Bibliothek mit der Sendeseite neu).
2. Funkgerät: DMR-Simplexkanal, z. B. 433,450 MHz, Color Code 1. Talkgroup-Filter aus oder TG 9.
3. **Bei Bedarf erst das Gerät abgleichen** (der oben gemessene HackRF und ein Pluto+ wurden ohne Korrektur gehört). DMR erlaubt nur wenige ppm Ablage, ein unkorrigiertes SDR kann weit darüber
   liegen. Am Funkgerät kurz senden (kleine Leistung), mit demselben SDR empfangen:
   `pluto-cli rx dmr --device pluto --freq 433450000 --json`. Das Feld `khz` einer Meldung ist die gemessene
   Frequenz. Korrektur in ppm = −(gemessen − 433450 kHz) × 1000 / 433,45.
   **Gegenprobe:** Mit `--freq-correction-ppm <Wert>` erneut empfangen, die Ablage muss fast 0 sein. Hat sie sich
   verdoppelt, das Vorzeichen drehen. Liegt die Ablage anfangs über etwa 3 kHz, wird nichts dekodiert: dann mit
   dem Wasserfall von `pluto-advanced-rx` grob abstimmen.
4. Senden, Funkgerät in einigen Metern Abstand:
   `pluto-cli tx dmr --freq 433450000 --src-id <ID> --callsign <Rufzeichen> --freq-correction-ppm <Wert> --duration 10`
5. Worauf es ankommt: Öffnet das Funkgerät? Zeigt es ID und Rufzeichen? Ist die Sprache verständlich, ohne
   Aussetzer? Endet der Empfang sauber nach dem Loslassen?

Wenn das Funkgerät stumm bleibt: Frequenzablage prüfen, dann Color Code und Filter, dann mit dem HackRF oder einem
zweiten SDR mitschneiden (`rx dmr` und Wasserfall).

## Offen

- LO-Rest in den Sendepausen messen, ggf. mit LO-Ablage aus dem Kanal schieben.
- Web-TRX kennt DMR noch nicht.

## Relais (Forschung, nicht gebaut)

Nötig sind: Relais aufwecken (CSBK `BS_Dwn_Act`), Downlink empfangen, Zeitschlitz und Takt daraus ableiten
(CACH/TACT), auf der Eingabefrequenz im richtigen Schlitz senden, auf deutlich unter 1 ms genau.

- Dafür braucht es gleichzeitiges Senden und Empfangen mit fester Zeitbeziehung. Der HackRF (halbduplex) reicht allein
  nicht.
- Pluto: Die Serienfirmware kennt keine Zeitstempel. Wege: Firmware mit Zeitstempeln
  ([pgreenland/plutosdr-fw](https://github.com/pgreenland/plutosdr-fw)) oder den konstanten Versatz zwischen Sende- und
  Empfangsstrom am eigenen Signal messen. Über Netzwerk (Pluto+) ist mit Aussetzern zu rechnen.
- Eingabefrequenz zu 439,5625 MHz vor dem ersten Versuch auf repeatermap oder beim Betreiber prüfen.

## Eckwerte und Quellen

- 4800 Symbole/s, 4FSK, Hub ±648 Hz und ±1944 Hz, Wurzel-Kosinus-Filter α = 0,2, Kanal 12,5 kHz. Direktmodus: ein
  Burst von 27,5 ms alle 60 ms, Sync der Mobilstation.
- Frequenzfehler laut [ETSI TS 102 361-1](https://www.etsi.org/deliver/etsi_ts/102300_102399/10236101/02.05.01_60/ts_10236101v020501p.pdf):
  Mobilgerät höchstens ±2 ppm.
- Kanalcodierung und Symbolfilter: [esp32-multiband-sdr](https://github.com/kbeckmann/esp32-multiband-sdr), Sprache:
  [mbelib-neo](https://github.com/arancormonk/mbelib-neo).

## Rechtliches

- Amateurfunk: eigene DMR-ID ([radioid.net](https://radioid.net)) als Absender, unverschlüsselt, Rufzeichen
  mitsenden.
- AMBE+2: Patente von DVSI. `mbelib-neo` führt in
  [`legal/patents.md`](https://github.com/arancormonk/mbelib-neo/blob/main/legal/patents.md) US 8,359,197 als „Active“
  mit voraussichtlichem Ablauf 2028-05-20; keine Rechtsberatung, andere Länder nicht geprüft. Nicht im `.deb`.
- Lizenz: Mit dem Code von kbeckmann ist die Kombination GPL-3.0-only.
