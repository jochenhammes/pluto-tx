# UX-Konzept „Cockpit“: eine App für Senden und Empfangen

Stand 2027-01-01. Funktionsgrundlage: Branch `research-dmr` (Commit `92bad11`).
Dies ist ein Konzept. An der Anwendung ist noch nichts gebaut; die Bildschirme im
Design-Canvas „pluto-tx: UX-Konzept TX+RX“ (Seite „Runde 2“) sind Zeichnungen.

## Ziel

Eine App ersetzt die drei heutigen Oberflächen `pluto-tx`, `pluto-advanced-rx` und Web-TRX.
Sie ist der Nachfolger von Web-TRX: Server und Funklogik werden weiterentwickelt, die Oberfläche ist neu.
Web-TRX und die Qt-Anwendungen bleiben nutzbar, bis die neue App alles kann, auch den Fernbetrieb.
`pluto-cli` bleibt.

## 1. Entschieden

- Variante A „Cockpit“: Der Wasserfall ist die Hauptfläche.
- Nur Desktop.
- Web-Oberfläche ist in Ordnung, **wenn sie sich ohne zusätzliche spürbare Verzögerung bedienen lässt**.
- Wichtigster Anwendungsfall: Sprache senden und hören.
- Ein zweiter Empfänger (anderes Gerät, andere Frequenz, andere Betriebsart) soll möglich sein.
- Lokalisierbar, zum Start Deutsch und Englisch.
- FT8-Ansicht wie entworfen, dazu eine kleine Karte mit der Herkunft der Signale.

## 2. Aufbau

| Bereich | Inhalt |
|---|---|
| Kopfzeile | RX- und TX-Frequenz, ihre Kopplung, verbundene Geräte, Rufzeichen und Locator, NOTAUS |
| Linke Leiste | Sprache, Text, Zeitschlitz, Karte, Datei; unten Log und Geräte |
| Mitte | Empfänger-Reiter, Frequenzspeicher, Bandplan, Spektrum und Wasserfall mit Markierungen |
| Rechtes Panel | Einstellungen der Betriebsart und des Audios |
| Sendeleiste unten | Sendezustand, PTT oder Eingabefeld, Leistung mit Rücklesewert der Hardware |

Regeln, die überall gelten:

- Vier Sendezustände: SICHER, BEREIT, SCHARF, SENDET, immer an derselben Stelle.
- NOTAUS oben rechts und auf Esc. PTT wird bei Fokusverlust losgelassen.
- Angezeigt wird, was die Hardware meldet. Ein angefordertes, noch nicht bestätigtes Tasten ist als solches erkennbar.
- Der Watchdog darf nur den Sender abschalten. Zuhören läuft weiter, auch wenn das Fenster im Hintergrund liegt.

## 3. Alltag: Sprache

1. App starten: Die zuletzt benutzten Geräte, Frequenz und Betriebsart sind wieder da.
2. Frequenz wählen: Klick in den Wasserfall, Speicherplatz oder Eingabe.
3. Hören: Squelch, Lautstärke und Pegel sind ohne Untermenü erreichbar.
4. Sprechen: Leertaste oder PTT-Taste halten (oder Umschalten). Die Leiste zeigt SENDET, die Sendedauer und das Zeitlimit.

FM, SSB, M17, DMR, FreeDV, RADE, WFM und Baseband sind Knöpfe im rechten Panel;
darunter erscheinen nur die Einstellungen der gewählten Betriebsart.

## 4. Zweiter Empfänger

- Ein Empfänger besteht aus Gerät, Frequenz, Betriebsart, Wasserfall, Decoder und Lautstärke.
- Reiter „RX 1“ und „RX 2“; wahlweise beide übereinander. Ohne zweiten Empfänger gibt es nur „+ Empfänger“.
- Der Reiter im Hintergrund zeigt Pegel, Signal und Neues vom Decoder.
- **Der Sender gehört zu genau einem Empfänger. Ein Reiterwechsel ändert daran nichts.**
  Umlegen geht nur ausdrücklich („TX hierher“) und nicht während des Sendens.
- Audio: Lautstärke je Empfänger, wahlweise RX 1 links und RX 2 rechts, beim Senden standardmäßig beide stumm.
- Jeder Empfänger braucht sein eigenes Gerät. Liegen beide Frequenzen innerhalb der Abtastbreite
  eines Geräts, könnte später auch ein Gerät beide versorgen.

Technische Folgen:

- Web-TRX kennt heute genau einen Empfänger, und Audio- und Wasserfallpakete tragen keine Empfängerkennung.
  Beides muss sich ändern.
- Risiko Rechenlast: Laut `web-trx/README.md` kostete die Audiokette des Senders den Pluto-Empfänger
  im selben Prozess rund 5–15 % der Samples. Vorschlag: **jeder Empfänger in einem eigenen Prozess**.
- Hängen RX und TX am selben Pluto, ist die Empfangsrate an die des Senders gebunden.

## 5. FT8/JS8 mit Karte

Rechtes Panel von oben nach unten: Slot-Uhr, Dekodierliste, QSO-Knöpfe, Sendeeinstellungen, Karte.
Im Wasserfall stehen die dekodierten Nachrichten an ihrer Audiofrequenz, dazu die Vorschau des eigenen Signals.

Karte:

- Position aus dem Locator der Nachricht. Fehlt er, gilt der zuletzt bekannte Locator dieses Rufzeichens
  aus dem Log, sonst nur das Land aus dem Rufzeichen-Präfix (gestrichelter Kreis). Ist auch das
  unbekannt, steht die Station nur in der Liste.
- Linie vom eigenen Standort zur Station; Stationen, die dich rufen, sind hervorgehoben.
- Liste und Karte sind gekoppelt: Auswahl in der einen markiert in der anderen. Dazu Entfernung und Richtung.
- Der Ausschnitt passt sich den hörbaren Stationen an, „Groß“ öffnet die Karte über der Mitte.
- Kartendaten liegen lokal (Natural Earth, gemeinfrei). Kein Kartendienst, kein Internet nötig.

Dieselbe Karte dient JS8 und APRS.

## 6. Zwei Sprachen

- Alle Texte stehen in Katalogdateien (`de`, `en`) und werden über Schlüssel eingebunden.
- Der Server schickt Fehler und Meldungen als Kennung mit Werten, nicht als fertigen Satz.
  Heute sind die Texte in Web-TRX fest im Code und teils deutsch, teils englisch.
- Zahlenformat folgt der Sprache (439,150 / 439.150). Zeiten sind in beiden Sprachen UTC.
- Funkbegriffe wie PTT, CTCSS oder Squelch bleiben. Gesendete Inhalte werden nie übersetzt.
- Umschalten ohne Neustart. Fehlt eine Übersetzung, erscheint Englisch; ein Test prüft,
  dass beide Kataloge dieselben Schlüssel haben.

## 7. Reaktionszeit

### Wo heute Zeit verloren geht (Web-TRX)

| Strecke | Puffer laut Code |
|---|---|
| Empfang → Lautsprecher | Audio in Blöcken von 100 ms, dazu 120 ms Puffer im Browser (höchstens 400 ms) |
| Mikrofon → Sender | Blöcke von 20 ms, dazu 80 ms Vorpuffer im Server (höchstens 400 ms) |

Gemessen laut `web-trx/docs/PROJECT_PLAN.md` (Pluto+, FM, Testton): PTT bis aufgetastet 22–32 ms,
Ton im RX-Audio rund 350 ms nach PTT.

### Vorschlag

**Audio läuft nicht durch den Browser.** Der Server auf dem Funkrechner nimmt Mikrofon und
Lautsprecher direkt, wie heute die Qt-Anwendungen. Der Browser zeigt an und steuert nur.
Damit hängt die Audioverzögerung nicht an der Oberfläche.

Audio im Browser bleibt als zweite Möglichkeit für den Fernbetrieb, dann mit kleineren Blöcken
(z. B. 20 ms) und einstellbarem Puffer.

Für die Bedienung:

- Klicks, Regler und PTT reagieren sofort sichtbar; die Bestätigung der Hardware folgt.
- Der Wasserfall wird getrennt vom restlichen Seitenaufbau gezeichnet (Canvas, bei Bedarf WebGL),
  die Daten kommen binär.

### Ziele (noch nicht gemessen)

| Größe | Ziel |
|---|---|
| Sichtbare Reaktion auf Klick oder Taste | unter 50 ms |
| PTT bis aufgetastet | nicht schlechter als in `pluto-tx` |
| Empfangsaudio | nicht schlechter als in `pluto-advanced-rx` |
| Wasserfall | mindestens 25 Zeilen/s je Empfänger, auch mit zwei Empfängern |

## 8. Technik (Vorschlag)

- Web-TRX weiterentwickeln (FastAPI, Svelte) statt neu anzufangen.
- `radio_backend.py` in ein Modul je Betriebsart aufteilen; eine Liste von Empfängern statt eines festen.
- Ein Startbefehl startet den Server und öffnet das Fenster.
- Die neue Oberfläche entsteht neben der heutigen Web-TRX-Oberfläche, nicht durch Umbau an ihr.

## 9. Modulvertrag

Ein Modul nennt: Kennung und Ansichtstyp (Sprache, Text, Zeitschlitz, Karte, Datei),
Geräteanforderungen, Parameter (daraus entsteht das Formular), Breite und Markierungen im Wasserfall,
Ansichtsbaustein, Sendeauslöser (PTT, Klick, Slot, Automatik), Frequenz-Rezepte,
Textschlüssel für beide Sprachen und optional Positionen für die Karte.
Ein Modul läuft je Empfänger.

## 10. Funktionsumfang

- Geräte: PlutoSDR, HackRF, RTL-SDR (auch `rtl_tcp`), Soundkarte, AIOC, ESP32-S3, X6200; Scan, Verbinden.
- Abstimmen: Frequenz, Fine Tune, Audio Tune, ppm, TX = RX.
- RX: Gain/AGC, HackRF LNA/VGA/Amp, Bandbreite, Direct Sampling, Puffer, Squelch, De-Emphasis, Stereo, Audioausgabe.
- Wasserfall: FFT, Zoom, Mittelung, Floor/Ceiling/Auto, Klick-Tune, Filterbreite, TX-Basisband.
- TX: Leistung und Freigabe voller Leistung, HackRF-Verstärker, PTT Halten/Umschalten, NOTAUS, HW-Readout, Wiederholen.
- Audio: Mikrofon, Datei, Baseband; NF-Pegel, Gate, Kompressor, Limiter.
- Sprache: FM (CTCSS, DCS, Hub, Pre-Emphasis), SSB, M17, DMR, FreeDV, RADE (EOO, Auto Fine-Tune), WFM, Baseband.
- Text: PSK31, RTTY, JTTY, POCSAG, Meshtastic, MeshCore, APRS, Waterfall Writer.
- Zeitschlitz: FT8, JS8 mit Automatik, Relay, Inbox.
- Karte: ADS-B, ADS-L, APRS, MeshCore-Knoten.
- Datei-Broadcast senden und empfangen.
- Verlauf: TX-Log, Ereignisse, Transkripte.
- Fernbetrieb: Login, Stationsdaten, Watchdog, Web-TRX Start/Stop/Open.

## 11. Vorgehen in Stufen

| Stufe | Inhalt | Fertig, wenn |
|---|---|---|
| 0 | Schmaler Prototyp: ein Empfänger FM/SSB, PTT, Wasserfall, lokales Audio, Übersetzungsgerüst | die Ziele aus Abschnitt 7 gemessen und erreicht sind, sonst Technik überdenken |
| 1 | Sprache vollständig, auf Wunsch mit Speichern und Relais-Ablage | der Alltagsbetrieb läuft damit |
| 2 | Zweiter Empfänger | zwei Empfänger ohne Sample-Verlust und Aussetzer laufen |
| 3 | FT8/JS8 mit Karte | heutiger Funktionsumfang erreicht |
| 4 | Übrige Betriebsarten als Module | Liste in Abschnitt 10 vollständig |
| 5 | Qt-Oberflächen und heutiges Web-TRX ablösen | Fernbetrieb funktioniert und du sie abgenommen hast |

## 12. Noch nicht entschieden

Vorschläge, die in den Entwürfen auftauchen, aber noch nicht bestätigt sind:
Relais-Ablage/Split, Frequenzspeicher, Vorschau des eigenen Signals, Sende-Check vor dem Tasten,
ppm-Selbstkontrolle, Befehlszeile (Strg+K), gemeinsames Funklog, Tonclips, Aufnahme des Empfangs.

Offene Fragen:

1. Sitzt du am selben Rechner, an dem die SDRs hängen? Wird Fernbetrieb (VPN) weiterhin gebraucht?
2. Welche zwei Geräte würdest du als RX 1 und RX 2 benutzen?
3. Welche der Vorschläge oben sollen bleiben?
