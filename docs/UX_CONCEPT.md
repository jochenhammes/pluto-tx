# UX-Konzept „Web-TRX 2.0“

Stand 2027-01-01. Funktionsgrundlage: `main` (Commit `88d41ff`, mit DMR).
Stand des Konzepts: Grundlage für die Umsetzung. Gebaut ist davon noch nichts.
Umsetzungsplan: [`webtrx2/PLAN.md`](webtrx2/PLAN.md). Entwürfe: [`webtrx2/mockups/`](webtrx2/mockups/);
sie zeigen nur das Desktop-Layout, und wo sie abweichen, gilt dieses Dokument.

## 1. Ziel und Abgrenzung

- **Web-TRX 2.0 ersetzt das heutige Web-TRX** und vereint Senden und Empfangen in einer Oberfläche.
- **`pluto-tx`, `pluto-advanced-rx` und `pluto-cli` bleiben erhalten.**
- Neue Funkfunktionen entstehen wie bisher in den gemeinsamen Bibliotheken, die alle vier nutzen.
- Das heutige Web-TRX bleibt nutzbar, bis 2.0 alles kann, was es kann, plus DMR.

## 2. Anforderungen

- Variante A „Cockpit“: Der Wasserfall ist die Hauptfläche.
- Benutzung im Heimnetz und bei Bedarf per VPN von außerhalb.
- Meist am Desktop, manchmal auf dem iPad, vielleicht auch auf dem iPhone.
- Bei schwacher Verbindung muss sich die Datenrate senken lassen.
- Kein zusätzliches gefühltes Nachhängen der Bedienung.
- Wichtigster Anwendungsfall: Sprache senden und hören.
- Zweiter Empfänger (anderes Gerät, andere Frequenz, andere Betriebsart).
- Deutsch und Englisch, weitere Sprachen möglich.
- FT8-Ansicht mit kleiner Karte der Signalherkunft.
- DMR senden und empfangen.
- Relais-Betrieb mit Ablage, auch mit getrennten Geräten für Senden und Empfangen; Frequenzspeicher; Aufnahme des Empfangs.
- Geräte in 2.0: Pluto, HackRF, RTL-SDR (und weiterhin der X6200).
- Auf dem iPhone genügen Sprechen und Mithören.

## 3. Aufbau am Desktop

| Bereich | Inhalt |
|---|---|
| Kopfzeile | RX- und TX-Frequenz und ihre Kopplung, Geräte, Rufzeichen und Locator, Verbindung (Ping, Datenstufe), NOTAUS |
| Linke Leiste | Sprache, Text, Zeitschlitz, Karte, Datei; unten Log und Geräte |
| Mitte | Empfänger-Reiter, Frequenzspeicher, Bandplan, Spektrum und Wasserfall mit Markierungen |
| Rechtes Panel | Einstellungen der Betriebsart und des Audios |
| Sendeleiste unten | Sendezustand, PTT oder Eingabefeld, Leistung mit Rücklesewert der Hardware |

Regeln, die überall gelten:

- Vier Sendezustände: SICHER, BEREIT, SCHARF, SENDET, immer an derselben Stelle.
- NOTAUS immer sichtbar (am Desktop auch Esc). PTT wird losgelassen, wenn die Seite Fokus oder Sichtbarkeit verliert.
- Angezeigt wird, was die Hardware meldet. Ein angefordertes, noch nicht bestätigtes Tasten ist als solches erkennbar.

## 4. iPad und iPhone

| Gerät | Layout | Umfang |
|---|---|---|
| Desktop | Cockpit wie entworfen | alles |
| iPad | quer: Cockpit, rechtes Panel einklappbar; hoch: Panel unter dem Wasserfall | alles, Bedienflächen mindestens 44 px |
| iPhone | eine Spalte, Reiterleiste unten, Einstellungen als ausfahrbare Blätter | Sprechen und Mithören, mit Speichern und Aufnahmen |

```
┌──────────────────────────────┐
│ 439,150 FM     38 ms  NOTAUS │
│ TX 431,550          Sparsam  │
├──────────────────────────────┤
│ Pegel ▓▓▓▓▓░░░      Squelch  │
│ ~~~ Wasserfall, klein ~~~~~~ │
├──────────────────────────────┤
│ [DB0XYZ] [145,500] [SSB 2 m] │
├──────────────────────────────┤
│           (  PTT  )          │
├──────────────────────────────┤
│ Sprache  Speicher  Aufnahmen │
└──────────────────────────────┘
```

Besonderheiten auf iOS:

- Das Mikrofon gibt der Browser nur über HTTPS frei. Das heutige selbstsignierte Zertifikat führt zu
  Warnungen. Vorschlag: eine eigene kleine Zertifizierungsstelle, einmal auf iPad und iPhone installiert.
  Dann lässt sich die App auch auf den Home-Bildschirm legen. Auf den Geräten zu prüfen.
- Ton startet erst nach einem Antippen.
- Bei gesperrtem Bildschirm oder App-Wechsel hält iOS Ton und Mikrofon an (nach Fehlerberichten,
  am eigenen Gerät zu prüfen). Mithören im Hintergrund ist deshalb nicht zugesagt. Die App hält den
  Bildschirm wach, solange sie benutzt wird, und bietet nach einer Unterbrechung „Ton fortsetzen“ an.
- Keine Leertaste: große PTT-Taste, standardmäßig „Halten“.

## 5. Alltag: Sprache

1. Seite öffnen: Die zuletzt benutzten Geräte, Frequenz und Betriebsart sind wieder da.
2. Frequenz wählen: Klick oder Wischen im Wasserfall, Speicherplatz oder Eingabe.
3. Hören: Squelch, Lautstärke und Pegel ohne Untermenü.
4. Sprechen: PTT halten oder umschalten. Die Leiste zeigt SENDET, Dauer und Zeitlimit.

FM, SSB, M17, DMR, FreeDV, RADE, WFM und Baseband sind Knöpfe; darunter erscheinen nur die
Einstellungen der gewählten Betriebsart.

## 6. DMR

Vorhanden in `pluto-tx`, `pluto-advanced-rx` und `pluto-cli`; Web-TRX kennt DMR noch nicht.
Die Betriebsart ist experimentell und wird so gekennzeichnet.

| | In der Oberfläche |
|---|---|
| Empfang (Direktmodus und Repeater, beide Zeitschlitze) | Rufliste: Zeit, Schlitz, von → an (ID oder Talkgroup), Color Code, Talker Alias |
| Sprache (AMBE+2) | hörbar ist jeweils ein Schlitz; verschlüsselte Rufe werden angezeigt, nicht dekodiert |
| Textnachrichten und Positionen | Nachrichtenliste; Positionen auf der Karte |
| Abstimmung | nötig auf etwa 3 kHz; gemessene Ablage anzeigen, auf Knopfdruck als ppm-Korrektur übernehmen (neu) |
| Senden | nur Direktmodus; eigene DMR-ID Pflicht; Talkgroup (Vorgabe 9) oder Einzelruf, Color Code (Vorgabe 1), Rufzeichen als Talker Alias |
| Nachlauf | nach dem Loslassen rund 1 s; die Sendeleiste zeigt das an |
| Relais | Wird ein Repeater gehört, ist PTT mit Begründung gesperrt |

DMR erscheint nur, wenn es auf dem Server installiert ist (`./install.sh dmr`).

## 7. Zweiter Empfänger

- Ein Empfänger besteht aus Gerät, Frequenz, Betriebsart, Wasserfall, Decoder und Lautstärke.
- Reiter „RX 1“ und „RX 2“; am Desktop wahlweise übereinander. Ohne zweiten Empfänger nur „+ Empfänger“.
- **Der Sender gehört zu genau einem Empfänger. Ein Reiterwechsel ändert daran nichts.**
  Umlegen geht nur ausdrücklich („TX hierher“) und nicht während des Sendens.
  Der Sender übernimmt Frequenz, Betriebsart und Ablage dieses Empfängers; das Sendegerät wird getrennt gewählt.
- Audio: Lautstärke je Empfänger, wahlweise links/rechts getrennt, beim Senden standardmäßig beide stumm.
- Über das Netz geht nur, was man sieht oder hört: Ein verdeckter Empfänger schickt Pegel und Decodertexte, keinen Wasserfall.
- Jeder Empfänger braucht sein eigenes Gerät.

Technische Folgen: Web-TRX kennt heute genau einen Empfänger, und Audio- und Wasserfallpakete tragen
keine Empfängerkennung. Das neue Protokoll bekommt sie von Anfang an. Laut `web-trx/README.md` kostete
die Audiokette des Senders den Pluto-Empfänger im selben Prozess rund 5–15 % der Samples; Vorschlag
deshalb: **jeder Empfänger in einem eigenen Prozess**. Hängen RX und TX am selben Pluto, ist die
Empfangsrate an die des Senders gebunden.

## 8. Relais, Speicher, Aufnahme

### Relais-Betrieb

Gemeint ist das Funken über ein Relais. Die App ist selbst kein Relais.

- Ablage mit Vorschlag je Band (2 m −0,6 MHz, 70 cm −7,6 MHz), änderbar; dazu CTCSS/DCS.
- „Eingabe hören“: kurz auf die Eingabefrequenz wechseln, oder einen zweiten Empfänger dauerhaft dorthin stellen.
- Sende- und Empfangsgerät sind frei wählbar:

| Aufbau | Während des Sendens |
|---|---|
| Pluto oder HackRF sendet, RTL-SDR hört | Empfang läuft weiter |
| HackRF sendet, Pluto hört (oder umgekehrt) | Empfang läuft weiter |
| Nur ein Pluto | Senden und Empfangen zugleich möglich; Abtastrate gebunden, eigener Empfänger evtl. übersteuert |
| Nur ein HackRF | nur abwechselnd (halbduplex) |

- Hört ein Empfänger während des Sendens die Ausgabefrequenz, zeigt er, ob das Relais dich aussendet.
  Sein Ton ist dabei standardmäßig stumm, weil die eigene Stimme verzögert stört; mit Kopfhörer zuschaltbar.
- Ob ein Empfänger neben dem Sender übersteuert, ist am Aufbau zu prüfen.
- DMR-Relais bleiben Empfang, weil die Apps nur im Direktmodus senden.

### Frequenzspeicher

Ein Eintrag enthält Name, Frequenz, Betriebsart, Ablage, CTCSS/DCS oder DMR-Angaben und wahlweise die
Geräte für Empfang und Senden. Die Einträge liegen auf dem Server und sind damit auf allen Geräten gleich.

### Aufnahme des Empfangs

- Je Empfänger: Aufnehmen auf Knopfdruck oder dauerhaft, solange der Squelch offen ist.
- Jeder Durchgang wird ein Clip mit UTC-Zeit, Frequenz, Betriebsart und, falls bekannt, Rufzeichen.
- Aufgenommen wird auf dem Server, unabhängig von der Datenstufe. Anhören und Herunterladen im Browser.
- Einstellbare Speichergrenze; die ältesten Clips werden zuerst gelöscht.

## 9. FT8/JS8 mit Karte

Rechtes Panel: Slot-Uhr, Dekodierliste, QSO-Knöpfe, Sendeeinstellungen, Karte. Im Wasserfall stehen die
Nachrichten an ihrer Audiofrequenz, dazu die Vorschau des eigenen Signals.

- Position aus dem Locator der Nachricht, sonst der zuletzt bekannte aus dem Log, sonst nur das Land aus
  dem Rufzeichen-Präfix (gestrichelter Kreis), sonst nur Listeneintrag.
- Linie vom eigenen Standort, Entfernung und Richtung; Stationen, die dich rufen, sind hervorgehoben.
- Liste und Karte sind gekoppelt. „Groß“ öffnet die Karte über der Mitte.
- Kartendaten (Natural Earth, gemeinfrei) werden einmal mit der App geladen, ohne Kartendienst.

Dieselbe Karte dient JS8, APRS und DMR-Positionen.

## 10. Audio und Reaktionszeit

Audio läuft immer durch den Browser des Geräts, das man in der Hand hat. Wer direkt am Funkrechner
arbeitet und das Letzte an Reaktion will, nimmt weiterhin die Qt-Apps.

**Transportweg (Vorschlag):** Audio per WebRTC mit Opus; Steuerung, Texte und Wasserfall per WebSocket.
WebRTC läuft über UDP: Ein verlorenes Paket hält die folgenden nicht auf, und der Browser passt seinen
Puffer selbst an. Ein WebSocket (TCP) stockt in diesem Fall. Stufe 0 misst das gegen Opus über WebSocket
und prüft, ob die Python-Bibliothek dafür (z. B. `aiortc`) taugt.

Damit Anfang und Ende eines Durchgangs nicht abgeschnitten werden, obwohl PTT-Befehl und Ton
getrennte Wege nehmen, muss der Server beide zeitlich zusammenführen.

Für die Bedienung: Klicks, Regler und PTT reagieren sofort sichtbar, die Bestätigung der Hardware folgt.
Der Wasserfall wird getrennt vom übrigen Seitenaufbau gezeichnet.

Heute laut Code: Empfangsaudio in 100-ms-Blöcken plus 120 ms Puffer im Browser; Mikrofon 20-ms-Blöcke
plus 80 ms Vorpuffer im Server. Gemessen laut `web-trx/docs/PROJECT_PLAN.md` (Pluto+, FM, Testton):
PTT bis aufgetastet 22–32 ms, Ton im RX-Audio rund 350 ms nach PTT.

Ziele, noch nicht gemessen:

| Größe | Ziel im Heimnetz |
|---|---|
| Sichtbare Reaktion auf Tippen oder Klick | unter 50 ms |
| PTT bis aufgetastet | unter 100 ms |
| Empfang bis Lautsprecher | unter 250 ms |

Über VPN und Mobilfunk kommt die Laufzeit der Verbindung hinzu. Die App kann das klein halten, nicht
beseitigen; deshalb zeigt sie den Ping an.

## 11. Datenstufen für schwache Verbindungen

Heute, aus dem Code berechnet (nicht auf der Leitung gemessen):

| Strom | Datenrate |
|---|---|
| Empfangsaudio (PCM, 16 kHz) | 0,26 Mbit/s |
| WFM-Stereo (PCM, 48 kHz) | 1,5 Mbit/s |
| Mikrofon (PCM, 48 kHz), Upload | 0,77 Mbit/s |
| Wasserfall (2048 Punkte, 32 Bit, rund 25 Zeilen/s) | 1,6 Mbit/s |

Vorschlag, Nutzdaten je verbundenem Gerät:

| Stufe | Gedacht für | Audio Empfang / Mikrofon | Wasserfall | Empfang zusammen |
|---|---|---|---|---|
| Voll | Heimnetz | 48 / 32 kbit/s | 1024 Punkte, 8 Bit, 25 Zeilen/s | rund 250 kbit/s |
| Sparsam | VPN, gutes Mobilfunknetz | 24 / 24 kbit/s | 512 Punkte, 8 Bit, 8 Zeilen/s | rund 60 kbit/s |
| Minimal | schlechte Verbindung | 12 / 16 kbit/s | aus; nur Pegel und Kanalanzeige | rund 15 kbit/s |

Dazu kommt der Paket-Überhang von WebRTC und VPN: bei 20-ms-Paketen grob 30–45 kbit/s. „Minimal“
benutzt deshalb längere Pakete (60 ms, rund 15 kbit/s Überhang).

- **Automatik** nach Ping, Paketverlust und Stau beim Senden: schnell herunter, erst nach stabiler Zeit
  wieder hoch. Die Stufe lässt sich auch fest wählen und steht immer in der Kopfzeile.
- **Vorrang** bei Engpass: NOTAUS, PTT und Herzschlag, dann Audio, dann Decodertexte, zuletzt Wasserfall.
  Alte Wasserfallzeilen werden verworfen, nie gestaut.
- Decodiert wird auf dem Server; die Stufe ändert am Dekodieren nichts. Sie ändert nur, was man hört,
  und was das Mikrofon liefert. Bei digitaler Sprache (M17, DMR, FreeDV, RADE) folgt auf Opus noch der
  Sprachcodec; wie das klingt, ist zu prüfen.
- WFM wird in „Sparsam“ und „Minimal“ mono.

## 12. Verbindung, Sicherheit, mehrere Geräte

- Zugriff von außen nur über VPN, keine Portfreigabe ins Internet. Login bleibt. Das Zertifikat muss
  auch für die Adresse im VPN gelten.
- Die heutigen Sicherungen bleiben: Senden endet ohne Mikrofonton nach 1,5 s, ohne Antwort des Browsers
  nach 5 s und nach dem Sende-Zeitlimit. Ohne verbundenen Browser werden die Geräte nach 10 s getrennt.
  Bei schwacher Verbindung warnt die App vor dem Senden.
- Mehrere Geräte dürfen zuhören und zusehen. **Nur eines hat den Sender.** Übernehmen geht mit einem
  Knopf und nicht während einer Aussendung. NOTAUS geht von jedem Gerät. Heute darf jeder offene Tab alles.

## 13. Sprachen

- Alle Texte in Katalogdateien (`de`, `en`) mit Schlüsseln; ein Test prüft, dass beide vollständig sind.
- Der Server schickt Meldungen als Kennung mit Werten, nicht als fertigen Satz.
- Zahlenformat folgt der Sprache, Zeiten sind UTC. Funkbegriffe bleiben, Gesendetes wird nie übersetzt.

## 14. Technik und Modulvertrag

- Eigenes Verzeichnis (z. B. `web-trx2/`), Backend aus Web-TRX übernommen (FastAPI) und umgebaut,
  Oberfläche neu (Svelte). Das heutige Web-TRX bleibt bis zur Ablösung unverändert benutzbar.
- Statt eines festen Empfängers eine Liste; ein Modul je Betriebsart.

Ein Modul nennt: Kennung und Ansichtstyp (Sprache, Text, Zeitschlitz, Karte, Datei),
Installationsvoraussetzung, Geräteanforderungen, Parameter (daraus entsteht das Formular), Breite und
Markierungen im Wasserfall, Ansicht für Desktop und schmale Bildschirme, Sendeauslöser
(PTT, Klick, Slot, Automatik), Frequenz-Rezepte, Textschlüssel und optional Positionen für die Karte.

## 15. Funktionsumfang

- Geräte: PlutoSDR, HackRF, RTL-SDR (auch `rtl_tcp`), X6200, AIOC (nur FM-Sprache); Scan, Verbinden.
  Soundkarte und ESP32-S3 bleiben den Qt-Apps und der CLI (ESP32-S3 geplant, `ESP32_AIOC_PLAN.md`).
- Was ein Gerät nicht kann, wird ausgeblendet: beim AIOC statt des Wasserfalls die am Funkgerät eingestellte Frequenz,
  kein Abstimmen, keine Leistung.
- Neu: Relais-Ablage, Frequenzspeicher, Aufnahme des Empfangs.
- Abstimmen: Frequenz, Fine Tune, Audio Tune, ppm, TX = RX.
- RX: Gain/AGC, HackRF LNA/VGA/Amp, Bandbreite, Direct Sampling, Puffer, Squelch, De-Emphasis, Stereo.
- Wasserfall: FFT, Zoom, Mittelung, Floor/Ceiling/Auto, Klick-Tune, Filterbreite, TX-Basisband.
- TX: Leistung und Freigabe voller Leistung, HackRF-Verstärker, PTT Halten/Umschalten, NOTAUS, HW-Readout, Wiederholen.
- Audio: Mikrofon, Datei, Baseband; NF-Pegel, Gate, Kompressor, Limiter.
- Sprache: FM (CTCSS, DCS, Hub, Pre-Emphasis), SSB, M17, DMR, FreeDV, RADE (EOO, Auto Fine-Tune), WFM, Baseband.
- Text: PSK31, RTTY, JTTY, POCSAG, Meshtastic, MeshCore, APRS, Waterfall Writer.
- Zeitschlitz: FT8, JS8 mit Automatik, Relay, Inbox.
- Karte: ADS-B, ADS-L, APRS, MeshCore-Knoten.
- Datei-Broadcast senden und empfangen.
- Verlauf: TX-Log, Ereignisse, Transkripte.
- Betrieb: Login, Stationsdaten, Watchdog, Web-TRX aus den Qt-Apps starten, stoppen und öffnen.

Im heutigen Web-TRX fehlen davon: DMR, FreeDV, DCS, PSK31, Meshtastic, Datei-Broadcast und Baseband.

## 16. Vorgehen in Stufen

| Stufe | Inhalt | Fertig, wenn |
|---|---|---|
| 0 | Schmaler Prototyp: ein Empfänger FM/SSB, PTT, Wasserfall, Datenstufen, Übersetzungsgerüst | Verzögerung und Datenrate auf Desktop, iPad und iPhone, im Heimnetz und per VPN gemessen sind und reichen; sonst Transportweg überdenken |
| 1 | Sprache vollständig mit DMR, Relais-Ablage, Speichern und Aufnahme; Layouts für iPad und iPhone | der Alltagsbetrieb läuft damit |
| 2 | Alles Übrige, was das heutige Web-TRX kann, dazu die FT8-Karte | **2.0 löst Web-TRX ab**, nach deiner Abnahme |
| 3 | Zweiter Empfänger | zwei Empfänger laufen ohne Sample-Verlust und Aussetzer |
| 4 | Funktionen, die nur die Qt-Apps haben | Abschnitt 15 vollständig |

## 17. Nicht im ersten Umfang

Aus den Entwürfen, aber nicht bestellt und deshalb erst auf Wunsch: Vorschau des eigenen Signals,
Sende-Check vor dem Tasten, ppm-Selbstkontrolle, Befehlszeile (Strg+K), gemeinsames Funklog, Tonclips.

Annahme: Der X6200 bleibt in 2.0, weil das heutige Web-TRX ihn bedient.

## Quellen zu iOS

- [WebKit: Features in Safari 26.0](https://webkit.org/blog/17333/webkit-features-in-safari-26-0/)
  (Audio-Kodierung über WebCodecs erst ab iOS 26, relevant für den Weg über WebSocket)
- [WebKit-Fehler 231105](https://bugs.webkit.org/show_bug.cgi?id=231105) (AudioContext wird im Hintergrund angehalten)
