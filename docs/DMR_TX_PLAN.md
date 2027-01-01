# DMR senden mit Software-Encoder: Machbarkeit und Plan

Stand 2027-01-01. Noch nichts davon ist gebaut oder gesendet; nur die Kette in Software ist geprüft.

## Ergebnis

- **Direktmodus (Simplex): machbar, mit wenig neuem Code.** Alle Bausteine gibt es schon.
- **Über ein Relais: deutlich schwerer.** Der Sender muss sich auf das Zeitraster des Relais synchronisieren. Das ist
  mit den vorhandenen Mitteln unerprobt.

## Was geprüft ist

Reine Software, kein Funk: 9,6 s synthetische Sprache → AMBE+2-Encoder (`mbelib-neo` v2.6.16) → Direktmodus-Bursts →
4FSK als I/Q bei 100 kS/s → der DMR-Empfänger dieses Branches. Ergebnis: Rufbeginn und -ende mit IDs und Color Code
dekodiert, Audio mit 0,95 Hüllkurven-Korrelation zum Original. Das Testprogramm liegt nicht im Repo.

Nicht geprüft: ob ein echtes DMR-Funkgerät das Signal und die Sprache annimmt. Encoder und Decoder stammen aus
derselben Bibliothek, ein gemeinsamer Fehler fiele so nicht auf.

## Bausteine

| Baustein | Quelle | Stand |
|---|---|---|
| Sprachencoder AMBE+2 | `mbelib-neo`, `mbe_encodeAmbe2450Parms*`, `mbe_encodeAmbe3600x2450Frame` | wird von `./install.sh dmr` schon mitgebaut |
| FEC, Slot Type, EMB, Embedded LC, BPTC | `dmr_fec.c` von kbeckmann | Encoder vorhanden |
| Burst-Aufbau, Sync-Wörter, RRC-Puls, Hub | `dmr_test.c` von kbeckmann | Vorlage; dort mit Zufalls-Sprachbits |
| Verschachtelung der Sprachframes | Umkehrung von `unpack_frame()` in `voice.c` | im Test nachgebaut |
| 4FSK-Modulator im Flowgraph | wie der M17-Zweig in `pluto_tx/flowgraph.py` | anzupassen |
| PTT, Nachlauf, Leistungsgrenze, E-STOP | `pluto-tx` (M17 hat denselben Nachlauf) | vorhanden |

Andere Encoder ([dmr-vocoder](https://github.com/va3bpf/dmr-vocoder), der in [OP25](https://github.com/boatbod/op25))
werden damit nicht gebraucht. [MMDVMHost](https://github.com/g4klx/MMDVMHost) ist eine gute Referenz für den
Protokollablauf, steht aber unter GPL-2.0 (ohne „or later“) und darf nicht mit dem GPL-3.0-only-Decoder vermischt
werden.

## Eckwerte der Funkschnittstelle

- 4800 Symbole/s, 4FSK, Hub ±648 Hz und ±1944 Hz, Wurzel-Kosinus-Filter α = 0,2, Kanal 12,5 kHz.
- Direktmodus: ein Burst von 27,5 ms alle 60 ms, dazwischen Pause. 3 AMBE-Frames (60 ms Sprache) je Burst,
  Superframe aus 6 Bursts (360 ms).
- Sync der Mobilstation: Daten `D5D7F77FD757`, Sprache das Inverse.
- Frequenzfehler laut [ETSI TS 102 361-1](https://www.etsi.org/deliver/etsi_ts/102300_102399/10236101/02.05.01_60/ts_10236101v020501p.pdf):
  Mobilgerät höchstens ±2 ppm, bei 433 MHz also rund ±870 Hz. **HackRF und Pluto müssen dafür kalibriert sein.**
  Dafür eignet sich die Ablage, die der Empfänger beim Relais auf 439,5625 MHz anzeigt; sie gilt für das Gerät, mit
  dem gemessen wurde.

## Plan

### Phase 1: Encoder ohne Funk

- `scripts/install/dmr_wrap.c` bekommt die Sendeseite: Ruf beginnen (LC-Header), je 960 Samples Sprache (8 kHz) einen
  Burst als Symbole liefern, Ruf beenden (Terminator).
- Embedded LC abwechselnd mit Ruf-LC und **Talker Alias = Rufzeichen**.
- Tests: Schleife in den eigenen Empfänger, auch mit Rauschen und Frequenzablage.

### Phase 2: Direktmodus über Funk

- `MODE_DMR` in `pluto_tx/flowgraph.py`: Mikrofon oder Datei → 8 kHz → Encoder-Block → RRC → FM-Modulator. Pausen
  sind Nullen, Rampen an den Burst-Kanten.
- PTT: Header beim Tasten, Terminator nach dem Loslassen (Nachlauf wie bei M17).
- CLI `pluto-cli tx dmr --src-id --dst-id --color-code --callsign`, dann die GUI.
- Offen: Der LO strahlt in den Pausen weiter. Messen, ggf. mit LO-Ablage aus dem Kanal schieben.
- Testreihenfolge:
  1. I/Q in eine Datei, eigener Empfänger.
  2. Per Kabel mit Dämpfungsglied (mindestens 40 dB): Pluto sendet, HackRF empfängt.
  3. **Ein echtes DMR-Funkgerät** muss es hören. Ohne das bleibt die Kompatibilität offen. Derzeit ist keines da.
  4. Erst dann auf Sendung, kleine Leistung, z. B. DMR-Simplex-Anruffrequenz 433,450 MHz.

### Phase 3: Relais (Forschung)

Nötig sind: Relais aufwecken (CSBK `BS_Dwn_Act`), Downlink empfangen, Zeitschlitz und Takt daraus ableiten (CACH/TACT),
auf der Eingabefrequenz im richtigen Schlitz senden, auf deutlich unter 1 ms genau.

- Dafür braucht es gleichzeitiges Senden und Empfangen mit fester Zeitbeziehung. Der HackRF (halbduplex) reicht allein
  nicht.
- Pluto: Die Serienfirmware kennt keine Zeitstempel. Wege: Firmware mit Zeitstempeln
  ([pgreenland/plutosdr-fw](https://github.com/pgreenland/plutosdr-fw)) oder den konstanten Versatz zwischen Sende- und
  Empfangsstrom am eigenen Signal messen. Über Netzwerk (Pluto+) ist mit Aussetzern zu rechnen.
- Eingabefrequenz zu 439,5625 MHz vor dem ersten Versuch beim Relaisbetreiber bzw. auf repeatermap prüfen.

Vorschlag: Phase 3 erst angehen, wenn Phase 2 mit einem echten Funkgerät funktioniert.

## Rechtliches

- Amateurfunk: eigene DMR-ID ([radioid.net](https://radioid.net)) als Absender, keine Test-ID aus den
  Beispielen; unverschlüsselt; Rufzeichen mitsenden.
- AMBE+2: Patente von DVSI. `mbelib-neo` führt in
  [`legal/patents.md`](https://github.com/arancormonk/mbelib-neo/blob/main/legal/patents.md) US 8,359,197 als „Active“
  mit voraussichtlichem Ablauf 2028-05-20; keine Rechtsberatung, andere Länder nicht geprüft. Wie beim Empfang: nicht
  ins `.deb`.
- Lizenz: Mit kbeckmanns Code ist die Kombination GPL-3.0-only.

## Vor dem Start zu klären

1. Gibt es eine DMR-ID?
2. Kann ein DMR-Funkgerät zum Gegentest beschafft oder geliehen werden?
