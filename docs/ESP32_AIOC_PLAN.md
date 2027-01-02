# ESP32-S3 und AIOC in Web-TRX: Plan

Stand 2027-01-02. Umgesetzt sind die gemeinsame Vorarbeit, AIOC 2.1 bis 2.3 und ESP32 1.0 bis 1.2; die Prüfung an
echter Hardware steht unter „Stand“ am Ende. Stufe 2.4 fehlt. Die Abschnitte davor beschreiben den Plan.

Festgelegt vom Betreiber am 2027-01-02:

- **Ein** ESP32-Board soll empfangen und senden, abwechselnd; eine Pause für den Firmwarewechsel ist in Ordnung.
- Beim AIOC zählt **FM-Sprache** am meisten. Digitale Sprache ist über ein Quansheng kaum zu erwarten und wird nicht
  angeboten.

## Ausgangslage

| | Qt-Apps / CLI | Web-TRX |
|---|---|---|
| ESP32-S3 empfangen | `espdr-rx` ist ein `rtl_tcp`-Server (Empfang über `rtl_tcp` erprobt) | kein eigenes Gerät |
| ESP32-S3 senden | Gerät `espdr`, 2320–2450 MHz: FM, M17, POCSAG, SSB, LSB, RTTY, PSK31, FreeDV, RADE | fehlt |
| AIOC senden | Gerät `aioc`: FM, RADE, PSK31, RTTY, Waterfall Writer, POCSAG | FM (nicht erprobt) |
| AIOC empfangen | nur als allgemeiner Audioeingang der Empfänger-App (nicht erprobt) | FM (nicht erprobt) |

Eigenheiten, die den Plan bestimmen:

- **Ein ESP32-Board kann nur eines zur Zeit.** Empfang und Senden sind zwei Firmwares (`rx.bin`, `tx.bin`), die über
  den UART-Anschluss ins RAM geladen werden, jeweils rund 8 s. Es müssen beide USB-Anschlüsse stecken.
- **Der Empfänger ist schmal:** 250 kS/s (±100 kHz nutzbar) oder 333 kS/s (±133 kHz). `rtl_tcp` rechnet das auf die
  verlangte Rate hoch, ab 1 MS/s.
- **Frequenz:** Der ESP32-S3 stimmt von 1,84 bis 2,79 GHz ab. Das Gerät „RTL-SDR“ ist in der Qt-App auf
  24–1764 MHz begrenzt. Das Web-TRX-Backend prüft den Bereich nicht.
- **Senden ohne Leistungsdeckel** ist am ESP32 deine Vorgabe und bleibt so.
- **Nicht über den ESP32:** FT8, JS8, JTTY, APRS, Waterfall Writer, Dateiübertragung (dein Entscheid).
- **Der AIOC hat keine Hochfrequenz:** keine Frequenz, keine Leistung, kein Wasserfall um eine Mittenfrequenz. Das
  Funkgerät moduliert und demoduliert selbst.

## Gemeinsame Vorarbeit

Web-TRX kennt Geräte heute als feste Listen (`RX_DEVICE_TYPES`, `TX_DEVICE_TYPES`) und geht davon aus, dass jedes
Gerät abstimmt und eine Leistung hat. Das Backend soll stattdessen je Gerät melden, was es kann: Frequenzbereich
(oder keiner), Leistungssteller ja/nein, Betriebsarten, Abtastraten. Die Oberfläche blendet danach ein und aus.
Das brauchen beide Teile.

## Teil 1: ESP32-S3

**Ziel:** ein Gerät „ESP32-S3 (13 cm)“ unter „Geräte“, für Empfang und Senden. Den `rtl_tcp`-Server und den
Firmwarewechsel erledigt Web-TRX selbst.

| Stufe | Inhalt | Fertig, wenn |
|---|---|---|
| 1.0 | **Ohne Code prüfen:** `espdr-rx` von Hand starten, in Web-TRX „RTL-SDR“ mit `127.0.0.1:1234`, auf 2320 MHz und höher abstimmen; dabei messen, wie lange ein Firmwarewechsel hin und zurück dauert | bekannt ist, ob Wasserfall und Ton stimmen, dazu Verzögerung, Prozessorlast und Umschaltzeit |
| 1.1 | **Empfang als eigenes Gerät:** Backend startet den Server (`espdr.rtltcp.Bridge`) auf einem freien lokalen Port und beendet ihn beim Trennen; feste Rate 1,024 MS/s; Wasserfall zeigt nur den nutzbaren Ausschnitt; Regler für Verstärkung und ppm | Verbinden mit einem Klick, nach Trennen läuft nichts weiter |
| 1.2 | **Senden und Umschalten** mit demselben Board (Vorbild `half_duplex.py` beim HackRF): `espdr` in die Sendegeräte; nur die oben genannten Betriebsarten; Leistungsregler; NOTAUS und Zeitlimit wie bei den anderen Geräten | Senden und Empfangen wechseln ohne Neuverbinden; je Betriebsart einmal über Funk von einem zweiten Empfänger gehört |

**Umschalten.** Die Sende-Firmware wird nicht bei jedem Druck auf die PTT geladen, sondern mit einem Knopf „Senden
vorbereiten“: Empfang anhalten, `tx.bin` laden, dann beliebig oft senden, bis „zurück zum Empfang“ wieder `rx.bin`
lädt. So fällt die Pause nur beim Wechsel an, nicht bei jedem Durchgang. Während des Ladens zeigt die Oberfläche das
an und sperrt die PTT. Scheitert das Laden, bleibt der Sender gesperrt und die Meldung nennt den Grund (meist der
fehlende UART-Anschluss). Eine gemeinsame Firmware für beide Richtungen ist nicht nötig.

**Tests:** ohne Hardware gegen den simulierten Chip (`espdr-rx --selftest`, `espdr/sim.py`). Über Funk hören HackRF
oder Pluto als unabhängige Empfänger im 13-cm-Band mit.

## Teil 2: AIOC

**Ziel:** ein Gerät „AIOC (Funkgerät)“ für Senden und Empfang.

| Stufe | Inhalt | Fertig, wenn |
|---|---|---|
| 2.1 | **FM-Sprache senden:** `aioc` in die Sendegeräte, Mikrofon aus dem Browser. Keine Abstimmung und kein Leistungsregler, stattdessen ein Feld „Frequenz am Funkgerät“ für Log und Bandplan | eine Gegenstelle versteht die Sprache aus dem Browser |
| 2.2 | **Sendersicherheit:** NOTAUS, Zeitlimit und Herzschlag lassen die PTT los. Prüfen, ob die PTT auch dann abfällt, wenn der Serverprozess abstürzt oder das USB-Kabel gezogen wird | an einer Dummy-Last nachgewiesen |
| 2.3 | **FM-Sprache empfangen:** Audio des AIOC als Quelle und eine neue Betriebsart, die den fertigen Ton des Funkgeräts durchreicht (eine solche Durchreiche habe ich im Empfänger nicht gefunden); während der PTT stumm | Sprache des Funkgeräts im Browser hörbar, keine Rückkopplung |
| 2.4 | **Später, Tonverfahren:** PSK31, RTTY und FT8 senden und empfangen, mit Audiospektrum 0–24 kHz. POCSAG nicht anbieten (beim Test nicht dekodierbar) | je Betriebsart mit dem Funkgerät gesendet und dekodiert |

Nicht angeboten: digitale Sprache (M17, DMR, D-STAR, C4FM, RADE, FreeDV).

**Tests:** ohne Hardware mit nachgebildeter serieller Schnittstelle und ALSA-Loopback; über Funk mit dem Quansheng oder Baofeng auf
2 m oder 70 cm, HackRF oder Pluto als Gegenstelle.

## Reihenfolge

1. Stufe 1.0 (nur prüfen, klärt das größte Fragezeichen beim ESP32)
2. Gemeinsame Vorarbeit
3. AIOC mit FM-Sprache: senden mit Sendersicherheit, dann empfangen (2.1 bis 2.3)
4. ESP32 empfangen, dann senden und umschalten (1.1, 1.2)
5. AIOC Tonverfahren (2.4)

## Offene Frage

Soll die Qt-Empfänger-App beim RTL-SDR über `rtl_tcp` auch das 13-cm-Band zulassen?

## Stand: Vorarbeit und AIOC 2.1–2.3

Gebaut und ohne Hardware getestet (nachgebildete serielle Schnittstelle und Soundkarte, echte Flowgraphs; Oberfläche mit
dem Simulator im Browser). ALSA-Loopback stand nicht zur Verfügung.

- **Vorarbeit:** `features` meldet je Gerät `rx_device_caps`/`tx_device_caps` (Frequenzbereich oder `null`, Leistung
  ja/nein), dazu wie bisher Betriebsarten, Abtastraten und Verstärkung. Danach blendet die Oberfläche aus.
- **2.1:** Gerät „AIOC (Funkgerät)“, nur FM; Frequenz am Funkgerät als Notiz, getrennt von der eines SDR.
- **2.2:** NOTAUS gibt die PTT sofort frei; Zeitlimit, Herzschlag, Mikrofon-Wächter wie bei den anderen Geräten; dazu
  ein eigenes Zeitlimit im Adapter-Zugriff, Freigabe beim Abziehen, HUPCL für den Prozessabsturz. Nebenbei behoben: das
  Öffnen der seriellen Schnittstelle hat das Funkgerät kurz getastet (auch in den Qt-Apps).
- **2.3:** eigener kleiner Flowgraph (`pluto_advanced_rx/audio_passthrough.py`) statt einer neuen Betriebsart: in Web-TRX
  heißt er „FM“, weil für den Bediener das Funkgerät FM macht. Während der eigenen PTT stumm (plus 0,3 s).

### AIOC an echter Hardware (2027-01-02, Quansheng UV-K5, 433,500 MHz, Web-TRX, RTL-SDR als Mithörer)

| Prüfung | Ergebnis |
|---|---|
| Verbinden, Trennen, Serverstart und -neustart | kein Träger |
| Durchgang | Träger 0,06 s nach der PTT, ab etwa 0,4 s nach dem Loslassen; Morsekennung verstanden, Hub 1,6 kHz bei −6 dBFS |
| NOTAUS / Browser zu / Zeitlimit 8 s | Träger aus nach 0,24 s / 0,44 s / bei 8,7 s |
| Mikrofon-Audio reißt ab / Browser antwortet nicht | aus nach 2,0 s / 5,2 s |
| `kill -9` auf Funkprozess / auf Server und Funkprozess | aus nach 0,27 s / 0,26 s |
| Wieder verbinden ohne Trennen | ging zuerst nicht (Soundkarte belegt), behoben |
| Empfang | hörbar, aber leise: −63 dBFS gegen −79 dBFS Rauschen |

Zum Empfang: Bei geschlossener Rauschsperre liefert der Adapter eine Gleichspannung nahe am Anschlag (ein Hochpass bei
60 Hz nimmt sie weg). Öffnet oder schließt die Rauschsperre, springt der Pegel an den Anschlag und erholt sich über
Sekunden; in dieser Zeit (etwa die ersten 1,5 s eines Durchgangs) geht Ton verloren. Der Nutzpegel war sehr klein:
Lautstärke am Funkgerät höher stellen und erneut prüfen.

**Offen:** USB-Kabel während der Aussendung ziehen; TOT im Funkgerät; Empfang mit höherer Lautstärke; Sprache aus dem
Browser von einem Menschen beurteilt (geprüft wurde mit eingespielten Tönen).

## Stand: ESP32 1.0 bis 1.2

- **1.0 (ohne Code):** `espdr-rx` plus „RTL-SDR“ mit `127.0.0.1:1234` stimmt auf 13 cm ab, Wasserfall und Ton kommen an.
  Der Ton hat dabei aber regelmäßig Lücken von 0,3 s: der Puffer gegen Netzschwankungen des `rtl_tcp`-Clients setzt
  einen Abnehmer im Echtzeittakt voraus (Soundkarte), den Web-TRX nicht hat. Das betrifft auch einen entfernten
  RTL-SDR über `rtl_tcp` in Web-TRX und ist dort **offen**. Firmware laden: Empfang 7,3 s, Senden 7,7 s.
- **1.1:** Gerät „ESP32-S3 (13 cm)“; der Server läuft als eigener Prozess (`pluto_advanced_rx/espdr_server.py`) auf
  einem freien lokalen Port, 1 MS/s, ohne den genannten Puffer. Als Faden im Funkprozess verlor der Chip Proben, mit
  Puffer hatte der Ton Lücken bis 1,5 s; danach 16 016 Proben/s, größte Lücke 0,14 s, 25 Zeilen/s Wasserfall.
  Funkprozess etwa ein halber (SSB) bis ein ganzer Rechnerkern (FM).
- **1.2:** „Senden vorbereiten“ (`tx_prepare`, `web_trx/esp32.py`); Vorbereiten 8,1 s, zurück 8,4 s. Anders als im
  Plan gedacht dient `half_duplex.py` nur als Vorbild: der Wechsel hängt nicht an der PTT.
- **Ohne Board getestet** (`tests/test_esp32_web.py`): Umschalten, Sperren der PTT, Fehler beim Laden, fehlende
  Bestätigung, NOTAUS auch während des Ladens, Trennen, Prozessende, gleichmäßiger Ton.

## ESP32 auf Sendung (2027-01-02, 2321,000 MHz, HackRF als Mithörer)

Gesendet über Web-TRX (FM, USB, LSB, M17, RADE V2, RTTY, PSK31, POCSAG); Empfang aus der Aufzeichnung.

- **Vollständig dekodiert:** FM, USB und LSB (Morse „DA2JH“), POCSAG (ganzer Text), M17 (Rufzeichen im Kopf).
- **RTTY und PSK31:** der Inhalt ist richtig (mit einem Dekoder, der dem Träger folgt: ganzer Text), der Träger
  wandert aber in einer Aussendung um etwa ±150 Hz. Der Empfang in Web-TRX hat davon nichts dekodiert.
- **RADE V2:** aus der Aufzeichnung nur teilweise (2 s von 5,7 s), mit herausgerechneter Drift 4 s. Ob die Sprache
  gut klingt, ist nicht beurteilt. RADE V2 überträgt kein Rufzeichen; es muss gesprochen werden.
- **Behoben:** das Mikrofon-Audio lief dem Chip ohne Vorlauf ständig leer (255 Unterläufe in 5 s). Danach bei einer
  von sieben Sprachaussendungen noch 72 Unterläufe, sonst keine.

## Frequenzgrenzen des ESP32-S3 (2027-01-02, ein Board, Raumtemperatur, Firmware 4047d3f)

- **Synthesizer:** rastet von etwa 1837,3 bis 2784,5 MHz ein (1 MHz-Schritte, Ränder in 50/100 kHz). Die Firmware
  erlaubt 1841,667 bis 2790 MHz; von 2784,6 MHz an rastet dieses Board nicht mehr ein und die Firmware meldet den
  Fehler. Unter 1841,667 MHz nur mit einer Testfirmware ohne diese Grenze probiert.
- **Auf der Sollfrequenz:** von 1840 bis 2760 MHz an den Oberwellen des 40 MHz-Quarzes geprüft (alle 40 MHz, auf etwa
  200 Hz); bei 2770 bis 2784 MHz lagen andere interne Linien an der erwarteten Stelle, deren Quelle nicht bestimmt ist.
  Der Quarz selbst liegt gegen den HackRF etwa 1 bis 2,5 ppm hoch. Unter 1840 MHz nur die Lock-Meldung.
- **Empfang von außen:** Mobilfunk- und WLAN-Signale zwischen 1860 und 2690 MHz sichtbar; HackRF-Träger mit DA2JH bei
  2320,05, 2385,0 und 2449,95 MHz. Empfindlichkeit außerhalb von 13 cm nicht gemessen.
- **Senden:** die Sende-Firmware nimmt nur 2320,000 bis 2450,000 MHz an; auf Sendung geprüft bei 2320,05, 2385,0 und
  2449,95 MHz. Bei manchen Frequenzen landet der Sender bis 8 kHz daneben (PLL-Wort, 12 % der 1 kHz-Raster mehr als
  1 kHz), pluto-tx meldet das im Log. Außerhalb von 13 cm wurde nichts abgestrahlt.
- Die im Projekt `esp32-sdr-trx` genannte Lücke bei 2210 bis 2219 MHz gab es auf diesem Board nicht.
