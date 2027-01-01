# UX-Konzept: eine Oberfläche für Senden und Empfangen (Entwurf)

Stand 2027-01-01. Grundlage: Funktionsumfang des Branches `research-dmr`.
Noch nichts entschieden; die Mockups liegen außerhalb des Repositorys.

## Ziel

Eine Oberfläche statt `pluto-tx`, `pluto-advanced-rx` und Web-TRX mit je eigener Bedienlogik.
Alle heutigen Funktionen bleiben, neue Betriebsarten kommen als Module dazu. `pluto-cli` bleibt.

## Gemeinsame Leitideen

1. Ein Kanal: Frequenz, Betriebsart, Empfänger, Sender. TX folgt RX; Ablage/Split (neu). Zwei Geräte bleiben möglich.
2. Fünf Ansichtstypen: Sprache, Text, Zeitschlitz, Karte, Datei.
3. Vier Sendezustände: SICHER, BEREIT, SCHARF, SENDET. NOTAUS immer oben rechts und auf Esc.
4. Sende-Check vor dem Tasten: was, wo, Breite, Leistung, Dauer, Einwände.
5. Neu: Geister-Vorschau des eigenen Signals, ppm-Selbstkontrolle, Befehlszeile (Strg+K), ein Funklog.

## Varianten

| | A Cockpit | B Aktivitäten | C Funkjournal |
|---|---|---|---|
| Kern | Wasserfall füllt das Fenster, Module links, Panel rechts | Startseite mit Kacheln, je Aufgabe eigenes Layout | Kanäle wie Chats, Zeitleiste, Composer |
| Stark | alles sichtbar | ruhig, touch-tauglich, gut erweiterbar | nichts geht verloren |
| Schwach | dicht, schlecht auf kleinen Schirmen | wenig Bandüberblick | ungewohnt; parallele Kanäle brauchen neue Empfangstechnik |

## Modulvertrag (Skizze)

Ein Modul nennt: Name und Typ, Geräteanforderungen, Parameter (daraus entsteht das Formular),
Wasserfall-Breite/-Markierung, Ansichtsbaustein, Sendeauslöser (PTT, Klick, Slot, Automatik), Frequenz-Rezepte.

## Funktionen, die die Oberfläche abdecken muss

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

## Offene Fragen

- Welche Variante, oder welche Mischung?
- Welche Bildschirme: Desktop, Tablet, Handy?
- Web-Oberfläche als einzige Oberfläche (Vorschlag) oder native Desktop-App?
- Was wird am häufigsten benutzt?
- Audio-Aufnahme des Empfangs erwünscht?
- Müssen mehrere Decoder gleichzeitig laufen?
