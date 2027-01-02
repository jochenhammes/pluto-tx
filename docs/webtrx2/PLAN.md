# Web-TRX 2.0: Umsetzungsplan

Stand 2027-01-01. Grundlage: [`../UX_CONCEPT.md`](../UX_CONCEPT.md) (verbindlich) und die Entwürfe in
[`mockups/`](mockups/). Die Bilder zeigen Aufbau und Stil am Desktop. Wo sie vom Konzept abweichen
oder etwas fehlt (DMR, Relais, Aufnahme, Verbindungsanzeige, iPad, iPhone), gilt das Konzept.
Frequenzen, Rufzeichen und Stationen in den Bildern sind Beispiele.

## 0. Regeln

### Senden

1. Vor der ersten Aussendung jeder Session Frequenz, Leistung, Antenne oder Dummyload und Rufzeichen
   vom Betreiber bestätigen lassen. Ohne ausdrückliches Ja wird nicht gesendet.
2. Nur Amateurfunkbänder, kleinste sinnvolle Leistung (Pluto mindestens 30 dB Dämpfung, HackRF ohne
   Verstärker), möglichst auf Dummyload, Aussendungen mit Rufzeichen. Die Freigabe voller Leistung bleibt gesperrt.
3. Tests senden nur mit `WEB_TRX_TX_TESTS=1` und nie unbeaufsichtigt. Keine Automatik (JS8, APRS-Bake) auf Sendung.
4. Nach jedem Sendetest Rücklesen: Sender aus, Dämpfung maximal, LO aus.

### Bestand

- `web-trx/`, die Qt-Apps und `pluto-cli` bleiben benutzbar. 2.0 entsteht in `web-trx2/`.
- Änderungen an `pluto_tx/` und `pluto_advanced_rx/` nur, wenn nötig: klein, rückwärtskompatibel,
  getestet und vorher genannt.

### Arbeitsweise

- Eigener Branch `webtrx2`, abgezweigt von `claude/amazing-darwin-kneekr`. Kleine Commits.
  Kein Push auf `main`, kein PR ohne Auftrag.
- Jedes Paket: zuerst gegen einen Simulator testbar, dann an den Geräten. `pytest`, `ruff`,
  `npm run check`, `npm test`, `npm run build` sind grün.
- Vorher lesen: `web-trx/README.md`, `web-trx/docs/DEBUGGING.md` (bekannte Fallen),
  `web-trx/docs/PROJECT_PLAN.md` Abschnitt 9 (Messwerte).
- Nach jeder Stufe anhalten, Ergebnis vorlegen, Abnahme abwarten.

## 1. Zielstruktur

```
web-trx2/
  backend/web_trx2/
    server.py  session.py  protocol.py     Protokoll mit Empfängerkennung, Meldungen als Kennung + Werte
    control.py                             welches Gerät den Sender hat
    profiles.py                            Datenstufen je Verbindung
    audio/                                 Transportweg (aus Stufe 0)
    receiver/                              ein Prozess je Empfänger
    transmitter.py  safety.py
    modes/                                 ein Modul je Betriebsart (Konzept, Modulvertrag)
    store/                                 Speicher, Aufnahmen, TX-Log, Einstellungen
    sim/                                   Simulator ohne Hardware
  backend/tests/
  frontend/src/
    lib/ (net, audio, waterfall, i18n)   views/   layouts/ (desktop, tablet, phone)   locales/ (de, en)
  scripts/ (start, stop, status)          README.md
```

Während des Parallelbetriebs Port 8322; `web-trx` behält 8321. Beide dürfen nicht dasselbe Gerät belegen.

## 2. Stufe 0: Prototyp und Messungen

| Paket | Inhalt | Fertig, wenn |
|---|---|---|
| 0.1 Bestand messen | Umgebung und Geräte erfassen (Pluto-URI, RTL-SDR, HackRF), vorhandene Tests laufen lassen. Am heutigen Web-TRX messen: Datenrate auf der Leitung, PTT bis aufgetastet, PTT bis Ton, Sample-Verluste | Ausgangswerte dokumentiert |
| 0.2 Gerüst | `web-trx2/` mit Backend, Frontend, Simulator, Übersetzung de/en, Login, HTTPS mit eigener Zertifizierungsstelle, `./install.sh web-trx2` | Seite läuft im Heimnetz, Tests grün |
| 0.3 Durchstich | Ein Empfänger FM/SSB, Wasserfall, PTT an echter Hardware, Sicherungen wie heute (Ton fehlt 1,5 s, Browser stumm 5 s, Zeitlimit, NOTAUS) | Empfang und eine Aussendung funktionieren |
| 0.4 Audioweg | WebRTC/Opus (Pflege und Eignung von `aiortc` zuerst prüfen) gegen Opus über WebSocket; PTT und Ton zeitlich zusammenführen; Verlust und Laufzeit mit `tc netem` nachstellen (sudo erfragen) | Entscheidung mit Messwerten |
| 0.5 Datenstufen | Voll, Sparsam, Minimal; Wasserfall verkleinert und 8 Bit; Automatik mit Handwahl | Datenraten gemessen |
| 0.6 Prozesse | Empfänger im eigenen Prozess; zweiter Empfänger (RTL-SDR); Pluto gleichzeitig RX und TX aus getrennten Prozessen (USB gegen `ip:`) | Sample-Verlust und Rechenlast gemessen, Aufbau entschieden |
| 0.7 Mobilgeräte | Mit dem Betreiber an iPad und iPhone, im Heimnetz und per VPN | Mikrofon, Ton, Sperrbildschirm, Unterbrechungen geprüft |

Ziele:

| Größe | Ziel (Heimnetz) |
|---|---|
| Sichtbare Reaktion auf Tippen oder Klick | unter 50 ms |
| PTT bis aufgetastet | unter 100 ms |
| Empfang bis Lautsprecher | unter 250 ms |
| Nutzdaten Empfang Voll / Sparsam / Minimal | rund 250 / 60 / 15 kbit/s |
| Wasserfall in „Voll“ | 25 Zeilen/s je sichtbarem Empfänger |

Messen: Reaktion im Browser mit `performance.now()`; PTT bis aufgetastet aus Zeitstempeln von Browser und
Server; Empfang bis Lautsprecher als Schleife über Funk (ein Gerät sendet einen Ton, ein anderes empfängt,
ein Headless-Browser mit künstlichem Mikrofon nimmt auf); Datenrate mit Bytezählern je Verbindung, einmal
mit `tcpdump` gegengeprüft.

**Ergebnis:** `docs/webtrx2/STAGE0.md` mit Ziel und Messwert je Zeile, Entscheidungen und Risiken. Anhalten.

## 3. Stufe 1: Sprache

| Paket | Inhalt |
|---|---|
| 1.1 Betriebsarten | FM (CTCSS, Pre-/De-Emphasis), SSB, M17, RADE, WFM-Empfang, als Module |
| 1.2 DMR | Empfang mit Rufliste, Textnachrichten, Positionen; Senden im Direktmodus mit Pflicht-ID; PTT bei Relais gesperrt. Vorlagen: `pluto_tx/dmr.py`, `dmr_codec.py`, `pluto_advanced_rx/dmr_decoder.py`, `pluto_cli/runtime.py`, `tests/test_dmr*.py` |
| 1.3 Relais | Ablage je Band, CTCSS, „Eingabe hören“, Sende- und Empfangsgerät getrennt, Stummschaltung beim Senden, HackRF halbduplex |
| 1.4 Speicher | auf dem Server, Felder laut Konzept |
| 1.5 Aufnahme | Clips je Durchgang mit Zeit, Frequenz, Betriebsart, Rufzeichen; Speichergrenze; Anhören und Laden |
| 1.6 Geräte und Sicherheit | Scan, Verbinden, Gain, ppm, Leistung mit Rücklesen, TX-Log, X6200 |
| 1.7 Mehrere Browser | nur einer hat den Sender; Übernehmen; NOTAUS von überall |
| 1.8 Oberfläche | Desktop und iPad vollständig, iPhone: Sprechen, Mithören, Speicher, Aufnahmen; alle Texte de/en |

Fertig, wenn der Betreiber den Alltag am Desktop, iPad und iPhone, auch per VPN, damit erledigt.

## 4. Stufe 2: Gleichstand mit Web-TRX, dann Ablösung

1. Zuerst `docs/webtrx2/PARITY.md`: jede Funktion des heutigen Web-TRX aus README und Frontend als Liste.
2. POCSAG, RTTY, Waterfall Writer, JTTY, APRS, MeshCore, ADS-B, ADS-L, Stationsdaten, Sendequellen.
3. FT8 mit Karte (Natural Earth lokal; Land aus Rufzeichen-Präfix, Lizenz der Datenquelle prüfen), dann JS8
   mit Automatik, Relay, Inbox.
4. Umschalten: Port 8321, Start/Stop/Open in den Qt-Apps (`pluto_tx/webtrx_control.py`), CI, `.deb`-Paket, Doku.
   `web-trx/` erst nach ausdrücklicher Zustimmung entfernen.

Fertig, wenn `PARITY.md` abgehakt und abgenommen ist.

## 5. Stufe 3: Zweiter Empfänger

Reiter RX 1/RX 2 und Übereinander-Ansicht, Zuordnung des Senders („TX hierher“), Audio je Empfänger,
verdeckte Empfänger ohne Wasserfall. Geräte: Pluto, RTL-SDR, HackRF.
Fertig, wenn zwei Empfänger eine Stunde ohne Sample-Verlust und Aussetzer laufen, auch während gesendet wird.

## 6. Stufe 4: Was nur die Qt-Apps haben

FreeDV, Meshtastic, Datei-Broadcast, Baseband.

Gebaut: DCS (nur Senden, wie in den Qt-Apps; einen Empfang mit Tonsperre für CTCSS oder DCS gibt es nirgends) und
PSK31 (Empfang mit mitlaufender AFC und Senden; ohne die Wiederholfunktion der Qt-Apps).

## 7. Risiken

| Risiko | Wann geklärt |
|---|---|
| `aiortc` ungeeignet oder ungepflegt | 0.4; Ausweg Opus über WebSocket |
| iOS hält Ton und Mikrofon im Hintergrund an | 0.7; dann als Grenze dokumentieren |
| Pluto lässt sich nicht aus zwei Prozessen nutzen | 0.6; Ausweg `ip:`-URI oder gemeinsamer Prozess für Pluto |
| Zwei Empfänger überlasten den Rechner | 0.6 |
| Zertifikat auf iOS | 0.2 und 0.7 |
| Eigener Sender übersteuert Empfänger | 1.3 |
