# ESP32-S3 und AIOC in Web-TRX: Plan

Stand 2027-01-02. Umgesetzt sind die gemeinsame Vorarbeit und AIOC 2.1 bis 2.3, **noch ohne einen angeschlossenen
AIOC** (siehe „Stand“ am Ende). Alles zum ESP32-S3 und Stufe 2.4 fehlt. Angaben zum heutigen Verhalten stammen aus dem
Code, soweit nicht „erprobt“ dabeisteht.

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

**Offen, braucht den AIOC** (vorher Dummy-Last, TOT im Funkgerät):

1. Tastet beim Verbinden, Trennen oder Starten des Servers nichts?
2. Versteht eine Gegenstelle die Sprache aus dem Browser; welcher NF-Pegel passt?
3. Ist der Empfang hörbar, Pegel brauchbar, stumm beim Senden?
4. PTT fällt ab bei: NOTAUS, Browser zu, Serverprozess `kill -9`, USB-Kabel ziehen (während der Aussendung)?
5. Wird ein abgezogener und wieder gesteckter AIOC erneut verbunden?
