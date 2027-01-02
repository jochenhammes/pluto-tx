# Web-TRX

Einheitliche Weboberfläche für `pluto-tx`/`pluto-advanced-rx`
(Sende-/Empfangs-Software für ADALM-PLUTO, HackRF One und RTL-SDR). Ein
lizenzierter Funkamateur bedient die am Server angeschlossenen SDRs
vollständig über den Browser — Senden und Empfangen, inklusive Wasserfall/
Spektrum, Audio und Digimodes.

Web-TRX ist Teil des pluto-tx-Repositorys (dieser Ordner `web-trx/`) und
steht gleichwertig neben `pluto-tx`, `pluto-advanced-rx` und `pluto-cli`.
Das Backend importiert den Python-Code direkt aus diesem Checkout. Starten
und Stoppen geht per `web-trx start|stop`, mit den Skripten unter
`scripts/` oder mit der Zeile „Web-TRX“ in der TX- und der RX-App.

## Web-TRX 2.0

Für Desktop, iPad und iPhone, deutsch und englisch.

- **Aufbau:** Frequenzen oben, Wasserfall in der Mitte mit Bandplan (IARU Region 1 / DL), rechts das Panel zur
  Betriebsart, unten die Sendeleiste. Am Telefon: Sprechen, Mithören, Speicher, Aufnahmen.
- **Sendeleiste:** zeigt immer einen von vier Zuständen: **SICHER** (kann nicht senden), **BEREIT**, **SCHARF**
  (eine FT8/JS8-Serie oder die Automatik kann von selbst senden), **SENDET**.
- **Bedienung:** Leertaste = PTT, Esc = NOTAUS, Pfeil links/rechts = einen Schritt tiefer/höher (mit Umschalt zehn).
  Klick oder Antippen im Wasserfall stimmt ab; Ziehen zur Seite (Maus oder Finger) verschiebt nur den Ausschnitt,
  die eingestellte Frequenz bleibt und wandert mit. Weiter als das Gerät sie noch empfangen kann (rund 40 % der
  Bandbreite neben der Mitte, dazu der Zoomspielraum) geht es nicht; dafür stimmt Web-TRX das Gerät bei Bedarf
  daneben ab, was kurz im Ton zu hören sein kann. „Zurück zur Frequenz“ oder neues Abstimmen zentriert wieder.
  Auf dem iPad stehen zwei Tasten (‹ ›) neben der Frequenz. Wer in FM, DMR, D-STAR, C4FM, M17, APRS, POCSAG oder WFM neben
  ein Signal tippt, landet auf dessen Mitte (nicht bei SSB und den Arten darauf, und nicht mit der Maus). Schritt: 12,5 kHz bei FM, M17, DMR, D-STAR, C4FM, APRS, POCSAG;
  100 Hz bei SSB und den Arten darauf; 500 Hz bei FT8/JS8; 100 kHz bei WFM.
- **Zwei Empfänger** gleichzeitig (etwa Pluto und RTL-SDR), nacheinander oder untereinander angezeigt.
- **TX folgt RX:** mit der Ablage aus dem Bandplan für Relais; nie in Betriebsarten, die nur empfangen.
- **Ein HackRF** für beides geht abwechselnd: der Empfang pausiert, solange gesendet wird. FT8 und JS8 brauchen
  dann einen zweiten Empfänger.
- **Sprache:** FM (beim Senden mit CTCSS-Ton oder DCS-Code), USB/LSB, M17, **DMR** (Direktmodus, mit Rufliste), **D-STAR** und **C4FM** (mit Rufliste; Rufzeichen aus den
  Stationsdaten), RADE; erkennt der Empfang eine andere digitale Sprache als die gewählte, bietet ein Hinweis das
  Umschalten an. WFM-Rundfunk (Stereo) nur Empfang.
- **Text und Daten:** FT8, JS8, JTTY, RTTY, PSK31, POCSAG, Waterfall Writer, APRS, MeshCore; ADS-B und ADS-L
  (nur Empfang). Stationen erscheinen auf der Karte.
- **Frequenzspeicher** auf dem Server und **Aufnahmen** (von Hand oder je Rauschsperren-Öffnung).
- **Ton** per WebRTC/Opus, sonst als PCM über den WebSocket. **Datenstufen** Voll, Sparsam, Minimal, von Hand
  oder automatisch nach Laufzeit und Verlust.
- **Mehrere Browser:** einer hat den Sender, ein anderer kann ihn übernehmen; NOTAUS geht von überall.
- **AIOC (Funkgerät):** FM-Sprache über ein Handfunkgerät am AIOC-Adapter, senden und empfangen (siehe unten).
- **ESP32-S3 (13 cm):** ein Board als schmalbandiger Empfänger und Sender im 13-cm-Band (siehe unten).
- **Sicherheit:** NOTAUS; Abtasten, wenn das Mikrofon-Audio abreißt; Antwortet der Browser 5 s lang nicht, endet
  jede Aussendung; PTT wird frei, wenn die Seite den Fokus verliert; Zeitbegrenzung und TX-Log.

Wie es entstand: [`../docs/webtrx2/PLAN.md`](../docs/webtrx2/PLAN.md), [Entscheidungen](../docs/webtrx2/DECISIONS.md),
[Messwerte](../docs/webtrx2/STAGE0.md), [Funktionsvergleich mit der alten Oberfläche](../docs/webtrx2/PARITY.md).

Projektplan (Architektur, Betriebsarten, Meilensteine, aktueller Stand):
[`docs/PROJECT_PLAN.md`](docs/PROJECT_PLAN.md).
Debug-/Teststrategie und bekannte Stolpersteine: [`docs/DEBUGGING.md`](docs/DEBUGGING.md).

## Installation

Voraussetzung ist ein eingerichtetes pluto-tx (`./install.sh` im
Repo-Wurzelverzeichnis; optional `./install.sh m17`, `./install.sh rade`,
`./install.sh ft8`). Kurz: `pluto-tx` bzw. `pluto-advanced-rx` starten und
funktionieren. Web-TRX nutzt dieselben Bibliotheken (GNU Radio, libiio,
SoapySDR, gr-m17 in `~/.local`, `rade_c/`, `ft8_lib/`) und verändert an
ihnen nichts.

### 1. Voraussetzungen

```bash
python3 -c "import gnuradio, iio; print('GNU Radio + libiio ok')"
node --version     # >= 18 (für den Frontend-Build)
```

`./install.sh web-trx` prüft alles Weitere selbst (python3-venv, openssl)
und installiert fehlende Systempakete per `apt-get`. Node.js installiert
es bewusst **nicht**: Ist keines oder ein zu altes (< 18) vorhanden, eine
aktuelle LTS-Version z. B. über [nvm](https://github.com/nvm-sh/nvm)
installieren.

### 2. Installieren

Im pluto-tx-Verzeichnis (nicht als root, nicht mit sudo):

```bash
./install.sh web-trx
```

Das Skript
- legt `web-trx/backend/.venv` **mit** `--system-site-packages` an (GNU
  Radio und libiio kommen aus den Systempaketen und lassen sich nicht per
  pip installieren),
- installiert das Backend (`pip install -e "web-trx/backend[dev,rtc]"`; geht `aiortc` nicht, ohne `rtc`),
- baut das Frontend nach `web-trx/frontend/dist/` (`npm ci`, `npm run build`),
- prüft per Import, dass GNU Radio, numpy, libiio und das Backend im venv
  zusammenpassen,
- legt den Starter `~/.local/bin/web-trx` an.

Beliebig oft wiederholbar (z. B. nach einem `git pull`). `web-trx.env`
legt es nicht an.

### 3. Konfiguration (`web-trx/web-trx.env`, optional)

Eine Datei `web-trx/web-trx.env` (wird nicht eingecheckt) kann Einstellungen
setzen, siehe [Konfiguration](#konfiguration):

```bash
cat > web-trx/web-trx.env <<'EOF'
# eigenes Login-Passwort (fehlt es, erzeugt start.sh beim ersten Start
# eines und trägt es hier ein)
WEB_TRX_PASSWORD=bitte-ein-eigenes-passwort
EOF
chmod 600 web-trx/web-trx.env
```

`WEB_TRX_PLUTO_TX_PATH` ist nicht mehr nötig: Standard ist dieses
Repository selbst.

### 4. Starten

```bash
web-trx start        # oder: web-trx/scripts/start.sh
```

oder in `pluto-tx` / `pluto-advanced-rx` in der Zeile „Web-TRX“ auf
**Start** klicken.

### 5. Was beim ersten Start passiert

- Eine eigene kleine Zertifizierungsstelle (CA) und ein davon signiertes Serverzertifikat unter `web-trx/run/tls/`, siehe [HTTPS](#https-und-die-eigene-ca).
- Der Server startet im Hintergrund auf Port 8321 und gibt die Adresse(n) aus, z. B. `https://192.168.178.132:8321`.
- Fehlt das Frontend (`frontend/dist/`), baut `start.sh` es vorher.

Ohne `WEB_TRX_PASSWORD` erzeugt `start.sh` einmalig ein Passwort, gibt es
aus und speichert es in `web-trx/web-trx.env`. Es bleibt dann über Neustarts gleich.

### 6. Im Browser öffnen

1. Die ausgegebene `https://…:8321`-Adresse öffnen. Die Zertifikatswarnung
   einmal bestätigen (oder [die CA installieren](#https-und-die-eigene-ca), dann
   kommt keine). HTTPS ist nötig, weil Browser das Mikrofon nur über HTTPS oder
   auf `localhost` freigeben.
2. Mit dem Passwort anmelden.
3. **Empfang:** Gerät wählen (z. B. PlutoSDR oder RTL-SDR), optional „Scan“,
   dann „Verbinden“. Der Empfänger startet im gewählten Modus, der
   Wasserfall läuft. Mit „RX-Audio an“ kommt das Audio in den Browser.
4. **Senden:** Gerät verbinden, Frequenz und Modus einstellen, Leistung
   prüfen. PTT gedrückt halten (Maus, Touch oder Leertaste). Beim ersten
   Mal fragt der Browser nach dem Mikrofon. Bei M17 vorher das eigene
   Rufzeichen eintragen.

**Tipps für Digimodes:**
- **RTTY und RADE reagieren empfindlich auf Frequenzablagen zwischen
  Sender und Empfänger.** Liegen sie ein paar Dutzend Hz auseinander,
  kommt bei RTTY nur Zeichensalat an. Die RTTY-AFC gleicht Ablagen unter
  60 Hz absichtlich nicht aus. Abhilfe: „Korr. ppm“ am Gerät setzen. Die
  Ablage zeigt der RADE-Empfang direkt an (ppm = Ablage in Hz ÷ Frequenz
  in MHz, z. B. 58 Hz bei 145 MHz ≈ 0,4 ppm).
- **Waterfall Writer:** Empfänger auf SSB (USB), Bandbreite klein
  (RTL-SDR 0,96 MS/s), FFT 1024, Zoom ×32, Mittelung aus. Sender-Schrift ×3,
  Abstand zum Träger ~1000 Hz. Sehr hoher Zoom macht den Wasserfall
  langsam (eine Zeile braucht FFT-Größe × Zoom Samples), die Schrift wird
  dann zu flach.

Frequenzen: Klick ins Frequenzfeld und `145,15` (MHz) oder `145.150.000`
(Hz) eingeben, oder das Mausrad über einer Ziffer drehen. Klick in den
Wasserfall stellt dort den Empfänger ein, „= RX“ übernimmt die
Empfangsfrequenz für TX.

### 7. Prüfen, ob alles erkannt wird

```bash
web-trx status                               # läuft (PID …), Backend GnuRadioBackend
curl -sk https://localhost:8321/health       # {"status":"ok","backend":"GnuRadioBackend","devices":{…}}
web-trx log                                  # Server-Log (web-trx/run/web-trx.log)
```

Optional ein Hardware-Test, der **nur empfängt** (braucht einen erreichbaren
PlutoSDR und muss bei gestopptem Server laufen, weil beide das Gerät
belegen würden):

```bash
web-trx stop
cd web-trx/backend && WEB_TRX_HW_TESTS=1 .venv/bin/python -m pytest tests/test_radio_backend.py; cd -
web-trx start
```

### 8. Aktualisieren

```bash
web-trx stop
git pull                  # im pluto-tx-Verzeichnis
./install.sh web-trx      # Abhängigkeiten + Frontend neu bauen
web-trx start
```

### Fehlersuche

| Symptom | Ursache / Abhilfe |
|---|---|
| `start.sh`: „Backend-venv fehlt“ | `./install.sh web-trx` im pluto-tx-Verzeichnis ausführen. |
| `./install.sh web-trx`: venv ohne `--system-site-packages` | Altes venv beiseitelegen (`mv web-trx/backend/.venv ~/web-trx-venv.alt`), Skript erneut ausführen. |
| `no pluto-tx checkout at …` | `WEB_TRX_PLUTO_TX_PATH` in `web-trx.env` zeigt auf ein falsches Verzeichnis. Zeile entfernen, Standard ist dieses Repo. |
| M17 nicht wählbar („gr-m17 is not importable“) | gr-m17 nicht gebaut (`./install.sh m17`). Den Server immer über `web-trx start` bzw. `scripts/start.sh` starten, das setzt `LD_LIBRARY_PATH` und die Python-Pfade für `~/.local`. |
| Mikrofon-Fehler beim PTT | Seite über `http://` statt `https://` geöffnet, oder Mikrofon im Browser blockiert. |
| „could not connect to PlutoSDR“ | Pluto nicht erreichbar oder `plutoplus.local` löst falsch auf. Die IP direkt als Verbindung eintragen, z. B. `ip:192.168.2.1`. |
| Gerät belegt | Läuft parallel die pluto-tx-GUI oder `pluto-cli` auf demselben Gerät? Die jeweils andere Anwendung beenden. Die TX-/RX-App warnen selbst, wenn Web-TRX das Gerät offen hat. |
| Wasserfall bleibt leer | Empfänger über „Verbinden“ starten. Das Log (`web-trx log`) zeigt Fehler beim Aufbau des Flowgraphs. |
| App zeigt „Web-TRX: not installed“ | `./install.sh web-trx` ausführen; der Tooltip nennt, was fehlt. |

## Betrieb

Manuell, oder als systemd-Dienst ([Headless-Betrieb](#headless-betrieb-autostart-als-systemd-dienst-optional)):

```bash
web-trx start              # = scripts/start.sh: startet im Hintergrund, baut das Frontend falls nötig
web-trx stop               # = scripts/stop.sh: sauberes Ende inkl. Sender-Safe-State (unkey, Pluto: max. Dämpfung, LO aus)
web-trx restart            # stop + start (startet nicht neu, wenn der Stopp erzwungen werden musste)
web-trx status             # = scripts/status.sh [--json]
web-trx open               # Seite im Browser öffnen
web-trx log                # Log verfolgen
scripts/start.sh --build   # Frontend neu bauen (nach Änderungen daran)
```

Exit-Codes: `start.sh` 0 gestartet, 3 lief schon, 4 Prozess läuft, aber
noch unbestätigt, 1 Fehler. `stop.sh` 0 gestoppt, 2 musste per SIGKILL
beendet werden (Safe-State des Senders prüfen). `status.sh` 0 läuft,
3 gestoppt, 4 startet/reagiert nicht, 5 nicht installiert, 6 läuft, aber
nicht aus diesem Checkout gestartet. Start und Stopp sind über
`run/start.lock` gegeneinander verriegelt; eine PID-Datei zählt nur, wenn
der Prozess wirklich der Web-TRX-Server ist.

**Aus den Apps:** `pluto-tx` und `pluto-advanced-rx` zeigen in einer Zeile
„Web-TRX“ den Zustand und haben die Knöpfe **Start**, **Stop** und
**Open**. Der Server läuft weiter, wenn die App geschlossen wird. Web-TRX
und eine App dürfen nie gleichzeitig dasselbe SDR öffnen:
- Hat die App beim Klick auf **Start** ein Gerät offen, fragt sie, ob sie
  es vorher trennen soll, und nennt die Geräte, die Web-TRX beim Start
  wieder öffnet.
- Hat Web-TRX einen Gerätetyp offen, warnt die App vor „Connect“ mit
  demselben Typ und verbindet sich beim App-Start nicht automatisch.
- `/health` meldet dafür lokalen Anfragen (127.0.0.1) zusätzlich, welche
  Geräte der Server offen hat.
- `PLUTO_WEBTRX_CONTROL=off` schaltet die Zeile in den Apps ab.

Ein Prozess liefert API, WebSocket und das gebaute Frontend auf Port 8321
aus.

**Ohne Browser läuft nichts weiter:** Schließt der letzte Browser (oder
reißt die Verbindung ab — der Server merkt es per WebSocket-Ping nach
höchstens ~20 s), endet jede Aussendung sofort, auch eine laufende
POCSAG-/RTTY-/Waterfall-Writer-Sendung. Ist nach 10 s
(`WEB_TRX_NO_OPERATOR_S`) kein Browser zurück, werden Empfänger und Sender
getrennt; ein Neuladen der Seite überbrückt das. Nach einem Serverstart
gilt dasselbe, wenn sich 60 s lang kein Browser verbindet.

Nach einem Neustart (auch nach `scripts/stop.sh`/`start.sh`)
verbindet sich eine offene Browserseite von selbst neu, ohne neue
Anmeldung. Der Server öffnet die vorher verbundenen Empfänger/Sender
wieder im zuletzt gewählten Modus; er tastet dabei nie auf, und nach
einem NOTAUS bleibt der Sender aus. Unter `run/` liegen Log (`web-trx.log`), PID, TX-Log
(`web_trx_tx_log.sqlite3`), die Bedien-Einstellungen (`settings.json`:
Frequenzen, Modi, Leistung, Audio-Aufbereitung, Wasserfall) und das
Zertifikat.

### APRS mit Live-Karte und Nachrichten

Der Modus **APRS** startet auf 144,800 MHz, die Frequenz bleibt änderbar, das Audio bleibt wie bei FM verfügbar. Die Karte zeigt
Stationen mit Position, die Tabelle alle Gehörten, daneben stehen die Nachrichten. Es läuft nur über Funk, ohne APRS-IS.

Beim Senden kommen Rufzeichen und Locator aus den Stationsdaten, die Position ist die Mitte des Locators. „Aussenden“ schickt ein
Paket; liegt die letzte Sendung keine 30 s zurück, erscheint ein Hinweis, gesendet wird trotzdem. Die Sendefrequenz ändert sich nicht von selbst; die Taste „144,800 MHz“ stellt sie nur ein.
**Automatisch bestätigen** sendet ohne Klick. Der Schalter ist aus, wird nicht gespeichert, geht mit dem letzten Browser und dem
NOTAUS aus und antwortet nur, wenn der Sender auf APRS und auf der Empfangsfrequenz steht und die letzte Sendung mindestens 30 s zurückliegt. Was nicht rausging, steht im Panel.

Sendeweg und Empfang sind einzeln über Funk geprüft (`docs/aprs/SPEC.md`). Stehen Rechner, Pluto und RTL-SDR nebeneinander, senkt die
Störstrahlung des Rechners die Empfindlichkeit deutlich: Die eigene Testsendung mit −40 dB wurde dann einzeln nicht dekodiert.

### Xiegu X6200

Als Sender wählbar, die Modusliste zeigt dann nur, was er über USB-Audio senden kann (SSB in USB-D und LSB-D, die Digimodes, RADE). Die Leistung steht in Prozent seiner Höchstleistung, Standardgrenze 10 %. Grenzen und Sicherheit: [`docs/x6200/SPEC.md`](../docs/x6200/SPEC.md). Auch als Empfänger wählbar, bisher nur in USB und im Browser nur mit JTTY geprüft. Der gemeinsame `rigctld` bleibt laufen, bis man ihn beendet.

### AIOC (Funkgerät)

Ein analoges Handfunkgerät (erprobt mit den Apps: Quansheng UV-K5) am [AIOC-Adapter](https://github.com/skuep/AIOC) wird unter
„Geräte“ als **AIOC (Funkgerät)** für Empfänger und Sender gewählt. Anschluss leer lassen: Web-TRX sucht den einen AIOC (seriell
und Soundkarte); bei keinem oder mehreren mit „Suchen“ wählen. Der Benutzer des Servers muss in der Gruppe `dialout` sein
(`./install.sh` erledigt das).

- **Nur FM-Sprache.** Digitale Sprache und Datenarten werden nicht angeboten (PSK31, RTTY, FT8 sind geplant, Stufe 2.4).
- **Abgestimmt wird am Funkgerät.** Das Frequenzfeld („Frequenz am Funkgerät“) ist eine Notiz für TX-Log und Bandplan; ein SDR
  behält daneben seine eigene Frequenz, und „TX folgt RX“ koppelt Funkgerät und SDR nicht. Leistung, Hub, CTCSS/DCS und
  Rauschsperre stellt man am Funkgerät ein.
- **Empfang:** der Ton des Funkgeräts geht unverändert in den Browser, während der eigenen Aussendung stumm. Die
  Rauschsperre im Browser richtet sich nach dem Tonpegel und bleibt normalerweise aus (für Aufnahmen „je Rauschsperren-Öffnung“
  braucht man sie).
- **Sprechen erst bei SENDET:** nach dem Drücken der PTT vergehen 0,3 s Vorlauf, was davor gesprochen wird, fehlt.
- **PTT fällt ab** bei NOTAUS, Zeitbegrenzung, Browser ohne Antwort, fehlendem Mikrofon-Audio, abgezogenem Adapter und wenn der
  Prozess endet. Zusätzlich hat der Adapter-Zugriff ein eigenes Zeitlimit (5 s nach dem allgemeinen). Steht der ganze Rechner,
  hilft das alles nicht: **die Sendezeitbegrenzung (TOT) im Funkgerät einschalten.**
- **Lautstärke am Funkgerät** bestimmt den Empfangspegel und, je nach Funkgerät, auch den Pegel am Adapter; den Sendepegel
  regelt „Mein Audio“ (NF-Pegel).
- Hält ein anderes Programm (z. B. PipeWire) die Soundkarte des AIOC belegt, scheitert das Verbinden mit einer Meldung.

**Noch nicht mit einem AIOC erprobt** (nur mit nachgebildeter serieller Schnittstelle und Soundkarte): Senden, Empfangen,
Pegel und das Abfallen der PTT beim Abziehen oder Abstürzen. Vor dem ersten Betrieb an einer Dummy-Last prüfen.
Zum Entwickeln ohne Adapter: `WEB_TRX_BACKEND=sim WEB_TRX_SIM_AIOC=1`.

### ESP32-S3 (13 cm)

Ein ESP32-S3-Board empfängt und sendet im 13-cm-Band, **immer nur eines zur Zeit**. Es wird unter „Geräte“ als
**ESP32-S3 (13 cm)** für Empfänger und Sender gewählt; Anschluss leer lassen, wenn nur ein Board angesteckt ist, sonst
`NATIVER_PORT,UART_PORT`. Web-TRX lädt die Firmware selbst ins RAM des Chips (das Flash bleibt unberührt).

- **Beide USB-Anschlüsse** des Boards müssen stecken: über den UART-Anschluss wird geladen, über den nativen läuft der
  Betrieb. Der Benutzer des Servers muss in der Gruppe `dialout` sein.
- **Umschalten:** Zum Senden „Senden vorbereiten“ drücken. Der Empfang hält an, die Sende-Firmware wird geladen (etwa
  8 s), dann beliebig oft senden. „Zurück zum Empfang“ lädt wieder die Empfänger-Firmware (etwa 8 s). Bis dahin ist die
  PTT gesperrt. NOTAUS bricht sofort ab und geht zum Empfang zurück.
- **Empfang:** nur ±100 kHz um die Frequenz sind echt, der Wasserfall zeigt diesen Ausschnitt. Verstärkung ohne Einheit
  (die Stufen des Chips sind nicht kalibriert). Betriebsarten: FM, SSB, LSB, M17, DMR, D-STAR, C4FM, RADE, RTTY, PSK31,
  POCSAG, FT8, JS8, JTTY. Kein APRS, WFM, ADS-B, ADS-L, MeshCore.
- **Senden:** FM, SSB, LSB, M17, RADE, RTTY, PSK31, POCSAG, 2320–2450 MHz. Leistung relativ (0 dB = voll).
- **Frequenz:** 13 cm hat eine eigene gemerkte Frequenz (Start: 2320,200 MHz); „TX folgt RX“ greift nur, wenn die
  Frequenz im Bereich des Boards liegt. Die Quarze weichen um etliche kHz ab: Korrektur (ppm) bzw. die Abgleichdaten von
  `espdr` nutzen.
- **Sendehinweis bestätigen:** Vor dem ersten Senden einmal auf dem Server
  `python3 -m espdr.cli_tx -f 2345 --test-tone 1000 --dry-run --accept-licence` ausführen (sendet nichts). Die
  Bestätigung und die Abgleichdaten liegen in `~/.config/espdr/` des Benutzers, unter dem der Server läuft.
- **Sicherheit:** dazu zu den allgemeinen Wegen ein Zeitlimit im Chip (5 s nach dem allgemeinen); bleiben die Daten
  aus, beendet der Chip die Aussendung nach 0,5 s selbst.

Zum Entwickeln ohne Board: `WEB_TRX_BACKEND=sim WEB_TRX_SIM_ESPDR=1`. Stand der Prüfung an echter Hardware:
[`../docs/ESP32_AIOC_PLAN.md`](../docs/ESP32_AIOC_PLAN.md).

### JTTY

Der Modus **JTTY (WSJT-X)** braucht `./install.sh jtty`, sonst fehlt er in der Auswahl. Unten steht je Nachricht eine Zeile, die mitwächst: UTC, Audiofrequenz, SNR, Text. Nicht abgeschlossene Zeilen sind abgeblendet, `...` steht für verlorene Rahmen. Die Felder **Audio Hz** und **± Hz** legen fest, wo der Decoder sucht; er durchsucht nicht das ganze Band. **Treffpunkt** stellt nur die Frequenz ein, gesendet wird nichts.

Senden: Text bis 80 Zeichen, die Zeile darunter zeigt vorab, was hinausgeht, mit Rahmenzahl und Dauer. **Aussenden** sendet genau einmal und enttastet selbst. NOTAUS bricht ab. Außerhalb der Amateurbänder wird abgewiesen. **Driftausgleich** (Standard an) gleicht die Drift des Pluto während der Sendung aus. Ab 1 GHz sucht der Empfänger mindestens ±500 Hz.

Über Funk geprüft sind Pluto+ und HackRF mit `pluto-cli` und dem Flowgraph; Web-TRX selbst lief nur gegen Fake-Geräte und den Simulator.

### MeshCore

Der Modus **MeshCore (LoRa)** setzt die Frequenz aus dem Preset, sie ist in diesem Modus nicht änderbar; beim Verlassen kommt die alte zurück. Das gilt für Empfang und Senden. Die Karte zeigt Nodes mit Position, die Tabelle alle, die sich per Advert gemeldet haben. Daneben stehen die Nachrichten. Nicht prüfbare Pakete sind ausgeblendet und per Schalter sichtbar.

**Senden** geht nur von Hand: Advert, Kanal-Text oder Direktnachricht, ein Paket je Klick. Die Route steht zunächst auf „Direct“, denn „Flood“ löst fremde Repeater aus. Abgewiesen wird vor dem Tasten, zum Beispiel beim Duty-Cycle-Limit von 10 %, und Text im Amateurfunkband, weil er immer verschlüsselt ist. Standardkanal ist 869,618 MHz im SRD-Band, also kein Amateurfunk. Der Name fällt ohne Eingabe auf das Rufzeichen zurück. Die Position wird nur auf Wunsch gesendet, als Mitte des Locators.

**Kanalschlüssel** bleiben auf dem Server in `meshcore_channels.json` neben den Einstellungen, mit Dateirechten 0600. Der Browser sieht danach nur noch den Namen. Einstellungen, Ereignisse und Sendeprotokoll enthalten den Schlüssel nicht.

**Direktnachrichten** entschlüsseln ist ein Schalter, Standard aus. Die Node-Identität liegt in `~/.config/pluto-tx/meshcore_identity.json` und ist dieselbe wie in den Desktop-Apps; Web-TRX legt sie erst an, wenn der Schalter an ist oder ein Paket gesendet wird. Fremde Direktnachrichten lassen sich nicht lesen. Eine eigene lässt sich erst lesen, wenn das Advert des Absenders gehört wurde.

**Geprüft:** Der Empfang über Funk mit RTL-SDR von einem echten Heltec V3 auf 869,618 MHz: Advert Direct und Flood, ein von einem Repeater weitergeleitetes Advert, Public-Text mit Umlauten; Inhalte und Signaturen stimmten. Mit Fake-Geräten und Simulator laufen Advert und privater Kanal durch den echten Sender und Empfänger.

**Gesendet über Funk:** Pluto+ über Web-TRX, −40 dB, Route Direct: 2 Adverts und 1 Public-Text. Der RTL-SDR las alle 3 mit gültiger Signatur beziehungsweise MAC. Am echten Heltec V3 erschienen in der App der Kontakt und der Text.

**Pluto als Sender und Empfänger zugleich:** Die eigene Sendung über denselben Pluto wurde in 5 von 6 Fällen dekodiert (zuvor 0 von 3). Dafür läuft der Sender in Datenmodi (MeshCore, APRS, POCSAG, RTTY, FT8, JS8, JTTY, Waterfall Writer) ohne seine Audio-Kette, die den Empfang im selben Prozess Samples kostete. Ein Wechsel zwischen Daten- und Sprachmodus baut den Sender deshalb neu auf und dauert einen Moment. In Sprachmodi (FM, SSB, M17, RADE) läuft die Audio-Kette weiter; dort sind ohne Sendung rund 5–15 % Sample-Verlust am Pluto-RX gemessen. Solange RX und TX am Pluto hängen, läuft der Empfänger auf der Rate des Senders, 2,5 MS/s.

**HackRF als Empfänger:** Web-TRX startet ihn mit 2 MS/s statt mit den 4 MS/s der Apps, bis eine andere Rate gewählt wird. Bei 4 MS/s verlor ein Pluto-Empfänger daneben 5–8 % der Abtastwerte (8 Kerne), bei 2 MS/s unter 1 %.

**Nicht geprüft:** langer Text, private Kanäle und Direktnachrichten über Funk, Flood-Sendungen, HackRF als Sender, HackRF als Empfänger, das zweite Preset.

### ADS-B mit Live-Karte

Der Modus **ADS-B** empfängt Flugzeuge auf 1090 MHz und zeigt sie wie ADS-L (unten) auf der Karte und in einer Tabelle,
hier mit Rufzeichen, Höhe in Fuß, Knoten, ft/min und Squawk sowie Ringen von 50 bis 400 km. **Nur zur Beobachtung, nicht zur
Navigation oder Kollisionsvermeidung.** Die Sperren sind dieselben: Abstimmung fest auf 1090 MHz, kein Ton, kein
Senden. Er braucht mindestens 2,4 MS/s; ein zu niedriger gespeicherter Wert wird in diesem Modus durch den Standard ersetzt.
Am RTL-SDR gilt dasselbe wie bei ADS-L: Eine unveränderte Verstärkung läuft hier mit 40 dB. Der Server fasst die
Nachrichten zusammen und schickt dem Browser nur einmal pro Sekunde, was sich geändert hat. Details: [`docs/adsb/SPEC.md`](../docs/adsb/SPEC.md).

### ADS-L mit Live-Karte

Der Modus **ADS-L** empfängt die Positionsmeldungen von Luftfahrzeugen auf 868,2 und 868,4 MHz und zeigt sie
im Reiter „Empfang“ auf einer Karte und in einer Tabelle. **Nur zur Beobachtung, nicht zur Navigation oder
Kollisionsvermeidung.** Protokoll und Messwerte: [`docs/adsl/SPEC.md`](../docs/adsl/SPEC.md).

- **Einstellung:** Der Modus stimmt den Empfänger selbst auf 868,85 MHz ab und braucht mindestens 1,8 MS/s; die
  Frequenz ist so lange gesperrt, beim Verlassen kommt die vorige zurück. Ton gibt es hier nicht. Ein RTL-SDR
  mit unveränderter Verstärkung läuft in diesem Modus mit 40 dB statt 20 dB. Der Wasserfall zeigt die beiden
  Kanäle links und rechts seiner Mitte; einzelne Pakete (rund 5 ms) sieht man dort nicht zuverlässig.
- **Karte:** eigene Station und Ringe von 25, 50 und 100 km aus dem Stations-Locator (Locator oben eintragen);
  Pfeil nach Kurs, Spur der letzten Positionen, Notfall rot. Nach 60 s ohne Position wird ein Marker blass, nach
  5 Minuten verschwindet er; in der Tabelle bleibt der Eintrag. Die Höhe gilt über dem WGS-84-Ellipsoid,
  nicht über Meer oder Grund. Luftfahrzeuge ohne Position stehen nur in der Tabelle.
- **Datenfluss:** Die Kartenkacheln lädt der Browser direkt von OpenStreetMap; OSM sieht also die IP des Browsers
  und den Kartenausschnitt. Ohne Internet oder mit `WEB_TRX_MAP_TILE_URL=none` bleiben Marker, Ringe und
  Tabelle voll nutzbar. Die Liste liegt nur im Speicher des Servers, übersteht ein Neuladen der Seite, aber keinen
  Server-Neustart, und wird nirgends gespeichert.
- **Dauerbetrieb:** Ohne offenen Browser trennt der Server den Empfänger wie in jedem Modus nach
  `WEB_TRX_NO_OPERATOR_S`.
- **Stand:** über Funk mit eigenen Testpaketen bis zur Karte geprüft (RTL-SDR, 8 von 8). Echter Flugverkehr ist noch
  nicht empfangen worden, und HackRF ist nur synthetisch getestet.

### HTTPS und die eigene CA

`start.sh` legt beim ersten Start eine eigene CA (`run/tls/ca.pem`) und ein
Serverzertifikat an. Das Serverzertifikat gilt für `localhost`, den
Rechnernamen, `<name>.local` und alle Adressen des Rechners, höchstens 397
Tage lang (iOS lehnt längere ab). Läuft es ab oder kommt eine neue Adresse
dazu (neues Netz, VPN), erneuert es der nächste Start. Die CA bleibt 10 Jahre
dieselbe, Geräte müssen sie also nur einmal installieren.

**iPad und iPhone** (ohne installierte CA meldet Safari eine unsichere
Verbindung):

1. In **Safari** `https://<Adresse>:8321/ca.crt` öffnen, die Warnung für
   diese eine Seite bestätigen und das Laden des Profils erlauben.
2. **Einstellungen → Profil geladen** (oder Allgemein → VPN und
   Geräteverwaltung) → „Web-TRX CA (…)“ → **Installieren**.
3. **Einstellungen → Allgemein → Info → Zertifikatsvertrauenseinstellungen**
   und „Web-TRX CA (…)“ einschalten. Ohne diesen Schritt bleibt die Warnung.
4. Die Seite neu laden.

Wer der CA vertraut, vertraut dem, der `run/tls/ca.key` hat: die Datei bleibt
auf dem Server und gehört in keine Weitergabe. Dem Namen nach kann die CA nur
für diesen Rechner, `.local` und `localhost` bürgen, nicht für Webseiten.
Wurde der Rechner umbenannt, fehlt der neue Name im Zertifikat, bis
`run/tls/ca.pem` und `ca.key` gelöscht sind (danach auf den Geräten neu
installieren). Läuft eine CA aus, erzeugt `start.sh` selbst eine neue.

**Eigenes Zertifikat:** `run/tls/cert.pem` und `run/tls/key.pem` durch die
eigenen Dateien ersetzen. `start.sh` benutzt sie dann unverändert und
erneuert sie nicht. Gehört eine eigene CA dazu, liefert
`WEB_TRX_CA_CERT=/pfad/ca.pem` sie unter `/ca.crt` aus. Im installierten
Paket liegt `run/` unter `~/.local/state/web-trx/`.

**WebRTC-Audio** (Opus, sparsamer bei schwacher Verbindung) braucht das
Python-Paket `aiortc`. `./install.sh web-trx` installiert es mit; im
`.deb` fehlt es, weil Debian und Ubuntu es nicht anbieten. Dann geht das
Audio unkomprimiert über den WebSocket.

### Headless-Betrieb (Autostart als systemd-Dienst, optional)

```bash
web-trx/scripts/install-service.sh     # einrichten (ruft sudo selbst auf, nicht mit sudo starten)
web-trx/scripts/uninstall-service.sh   # wieder entfernen
```

`install-service.sh` richtet `/etc/systemd/system/web-trx.service` ein:
Web-TRX startet bei jedem Systemstart, **ohne dass sich jemand anmeldet**,
und nach einem Absturz neu. Der Dienst läuft als der Benutzer, der das
Skript aufruft (nicht als root), und benutzt `start.sh`/`stop.sh`, also
dieselbe PID-Datei und denselben Safe-State beim Stoppen. `web-trx
status`/`log` und die Web-TRX-Zeile in den Apps funktionieren weiter.
Beliebig oft wiederholbar.

- **Ton ohne Anmeldung:** Der TX-Flowgraph öffnet auch für Pluto/HackRF
  immer die Standard-Soundkarte. Vor der Anmeldung läuft kein PipeWire,
  „Connect“ scheitert dann mit `audio_alsa_sink :error: [default]: Host
  is down`. Der Dienst setzt deshalb GNU Radios ALSA-Standardgerät auf
  `null` (`GR_CONF_AUDIO_ALSA_DEFAULT_OUTPUT_DEVICE`/`_INPUT_DEVICE`).
  Das Mikrofon kommt ohnehin aus dem Browser; ausdrücklich gewählte
  Geräte (AIOC `plughw:…`) sind nicht betroffen.
- **Netzwerk ohne Anmeldung:** Das Skript warnt, wenn das aktive WLAN erst
  nach der Anmeldung verbindet (Profil nur für einen Benutzer oder Passwort
  im Schlüsselbund).
- **Bedienung:** `sudo systemctl stop|start|restart web-trx`. `web-trx stop`
  (oder **Stop** in der App) beendet den Server auch, der Dienst startet ihn
  dann aber erst beim nächsten Boot wieder.

`uninstall-service.sh` stoppt den Server (mit Safe-State), schaltet den
Autostart ab und löscht die Unit. `web-trx.env` und `run/` bleiben
erhalten, `web-trx start` funktioniert danach wie vorher.

### Konfiguration

Per Umgebungsvariable oder als `KEY=value`-Zeile in `web-trx.env`:

| Variable | Default | Bedeutung |
|---|---|---|
| `WEB_TRX_PLUTO_TX_PATH` | dieses Repository (Elternordner von `web-trx/`) | pluto-tx-Code, der importiert wird — nur zum Testen gegen einen anderen Checkout nötig |
| `WEB_TRX_PASSWORD` | beim ersten Start erzeugt und in `web-trx.env` gespeichert | Login-Passwort (ein Betreiber, ein geteiltes Passwort) |
| `WEB_TRX_STATION_CALL` / `WEB_TRX_STATION_LOCATOR` | leer | Startwert der Stationsdaten, solange noch keine gespeichert sind |
| `WEB_TRX_NO_OPERATOR_S` | `10` | Sekunden ohne Browser, bis Empfänger und Sender getrennt werden (Aussendungen enden sofort) |
| `WEB_TRX_MAP_TILE_URL` | leer = OpenStreetMap | Kartenbild der ADS-L-Karte: eigene Kachel-URL (`https://…/{z}/{x}/{y}.png`) oder `none` für gar keins |
| `WEB_TRX_SESSIONS_PATH` | `run/sessions.json` | Anmeldungen überleben Server-Neustarts (nur Token-Hashes) |
| `WEB_TRX_HOST` / `WEB_TRX_PORT` | `0.0.0.0` / `8321` | Listen-Adresse |
| `WEB_TRX_TLS` | `true` | `false` = plain HTTP (Mikrofon dann nur auf `localhost`) |
| `WEB_TRX_CA_CERT` | die eigene CA (`run/tls/ca.pem`) | CA-Zertifikat, das unter `/ca.crt` ausgeliefert wird |
| `WEB_TRX_RUN_DIR` | `run/` | Ordner für PID, Log, TLS, Einstellungen, Kanalspeicher (`state.json`) und Aufnahmen |
| `WEB_TRX_TX_TIMEOUT_S` | `180` | Sende-Zeitbegrenzung für Sprach-Durchgänge |
| `WEB_TRX_SIM_AIOC` | aus | `1`: der Simulator bietet zusätzlich einen nachgebildeten AIOC an (Entwicklung) |
| `WEB_TRX_SIM_ESPDR` | aus | `1`: der Simulator bietet zusätzlich einen nachgebildeten ESP32-S3 an (Entwicklung) |
| `WEB_TRX_RX_LOCAL_AUDIO` | `false` | Demod-Audio zusätzlich auf dem Server-Lautsprecher |
| `WEB_TRX_BACKEND` | `gnuradio` (in `start.sh`) | `sim` = ohne Hardware (Simulator) |
| `WEB_TRX_TX_LOG_PATH` | `run/web_trx_tx_log.sqlite3` | TX-Aktivitätslog |
| `WEB_TRX_SETTINGS_PATH` | `run/settings.json` | gespeicherte Bedien-Einstellungen |

Für den Zugriff von außerhalb des LANs wird ein VPN (z. B. WireGuard)
empfohlen, statt den Port ins Internet freizugeben.

## Aktueller Stand

Läuft auf echter Hardware (verifiziert mit Pluto+ und RTL-SDR, Details und
Messwerte in [`docs/PROJECT_PLAN.md`](docs/PROJECT_PLAN.md) Abschnitt 9).

**Fertig**
- `GnuRadioBackend`: pluto-tx-Flowgraphs für Pluto, HackRF und RTL-SDR (RX)
  bzw. Pluto und HackRF (TX), dazu X6200, AIOC (FM) und ESP32-S3 in beiden Richtungen. Zusätzlich `SimBackend` für die
  Entwicklung ohne Hardware.
- Empfangs-Verstärkung je Gerät: AGC-Modus und Regler, wie pluto-tx sie
  beschreibt (Pluto: AGC langsam/schnell/hybrid oder manuell; RTL-SDR:
  AGC oder Tuner-Gain; HackRF: LNA, VGA, RF-Amp). Lautstärke im Browser
  (0–200 %, pro Browser gespeichert). Squelch mit Pegelanzeige.
- **FT8-Empfang (experimentell):** Decoder `jt9` (WSJT-X) bzw. ft8_lib neben
  USB; Tabelle je 15-s-Slot mit CQ-Filter und Hervorhebung des eigenen
  Rufzeichens, Slot-Uhr nach Server-Zeit, NTP-Warnung. KW mit dem RTL-SDR
  über Direct Sampling (Q-Zweig, bis 28,8 MHz).
- **FT8-Senden:** Nachricht wählen (CQ, Antwort, Rapport, R+Rapport, RRR,
  RR73, 73, Freitext), Vorschau des gesendeten Texts, Offset, Slot
  (nächster / :00/:30 / :15/:45), bis zu 20 Aussendungen. „Scharf schalten“
  wartet auf den UTC-Slot (Zeitlage macht der Server), ein zweiter Klick,
  NOTAUS, Trennen oder „kein Browser mehr da“ bricht jederzeit ab. Klick auf
  einen Decode übernimmt das Rufzeichen und stellt die Gegenparität ein.
  Jede Aussendung steht mit Text im TX-Log. Im Funkbetrieb noch ungetestet
  (Phase F3 in [`docs/FT8_PLAN.md`](docs/FT8_PLAN.md)).
- **JS8 (JS8Call):** Empfang in Normal/Fast/Turbo/Slow (einzeln oder alle),
  Nachrichten aus mehreren Rahmen zusammengesetzt (Chat nach Gegenstation,
  @ALLCALL), Band-Aktivität und gehörte Stationen; Klick übernimmt das
  Rufzeichen. Senden: CQ, Heartbeat, @ALLCALL- und gerichteter Text, SNR?,
  SNR-Rapport, ACK, Freitext -- gebaut wie JS8Call selbst, Vorschau mit
  Rahmenzahl und Dauer; die Rahmen gehen in aufeinanderfolgenden Perioden
  raus, jeder einzeln getastet. Automatik wie in JS8Call (Autoreply, Heartbeat,
  Relay, Inbox), alles standardmäßig aus, mit Bestätigung, Idle-Watchdog und
  Abschaltung, sobald kein Browser mehr verbunden ist. Im Funkbetrieb getestet
  (2 m, J7/J9). Details: [`docs/JS8.md`](docs/JS8.md).
- Stationsdaten (Rufzeichen, Locator) in der Kopfzeile, gespeichert; genutzt
  für FT8, JS8 und als M17-Vorbelegung. Startwert aus `WEB_TRX_STATION_CALL` /
  `WEB_TRX_STATION_LOCATOR` in `web-trx.env`.
- Empfang: FM (mit De-Emphasis), SSB (USB/LSB), M17 mit Anzeige des
  Rufzeichens, WFM-Rundfunk in Stereo (48 kS/s, Stereo-Schalter, De-Emphasis, Pilot-Anzeige; nur Empfang, ab 1 MS/s Abtastrate), RADE (Sync/SNR), RTTY-, PSK31- und POCSAG-Dekodierung im Panel
  „Empfang“; Demod-Audio im Browser.
- Wasserfall und Spektrum im SDR++-Stil:
  - Klick-zum-Tunen, echtes Zoom-FFT ×1…×64, Mittelung, FFT-Größe.
  - Automatischer Pegel, RX/TX-Marker.
- Senden:
  - FM (Hub 2,5/5 kHz, Pre-Emphasis, CTCSS-Standardtöne oder DCS-Codes, N/I), SSB (USB/LSB), M17
    und RADE über das Browser-Mikrofon.
  - Textmodi mit einem Klick: POCSAG, RTTY, PSK31 und Waterfall Writer
    (Schrift im Wasserfall).
  - Audio-Aufbereitung: NF-Pegel, Gate, Kompressor, Limiter, Subton-Pegel (CTCSS/DCS).
  - Leistungsregler über den ganzen Bereich des Geräts (Pluto bis 0 dB
    Dämpfung), die Leistung wird je Gerät gespeichert. HackRF: zuschaltbarer
    RF-Verstärker (+14 dB), bei jedem neuen Verbinden aus. Nach einem Server-Neustart wird eine höhere gespeicherte
    Leistung auf −20 dB zurückgesetzt, eine niedrigere bleibt erhalten.
- Sicherheit: NOTAUS, automatisches Abtasten wenn das Mikrofon-Audio
  abreißt, Sende-Zeitbegrenzung, persistentes TX-Log.
- Login mit geteiltem Passwort, HTTPS, Bedien-Einstellungen bleiben über
  Neustarts erhalten, manueller Betrieb über `web-trx` bzw.
  `scripts/start.sh`/`stop.sh` und aus der TX-/RX-App, optional als
  systemd-Dienst für Headless-Betrieb (`scripts/install-service.sh`).
- Modus-Parameter zentral geprüft in `backend/web_trx/modes.py`.

**Offen**
- iPad und iPhone am echten Gerät (Mikrofon, Sperrbildschirm, Unterbrechungen), Zugriff über VPN.
- DMR, FT8 und JS8 aus dem Browser mit echten Gegenstationen.
- Der Pluto als Empfänger ist rund 0,25 s träger als der HackRF (großer libiio-Puffer, gegen Aussetzer).
- Das erste Rig braucht drei bis vier Rechnerkerne, auch ohne zu senden (Werte in STAGE0.md).
- X6200 mit der neuen Oberfläche an echter Hardware.
- AIOC an echter Hardware ([`../docs/ESP32_AIOC_PLAN.md`](../docs/ESP32_AIOC_PLAN.md)).

## Struktur

```
backend/    FastAPI-Server (Python) -- SessionManager, Rig-Prozesse, SimBackend, GnuRadioBackend, WebRTC, Speicher, Aufnahmen, TX-Log
frontend/   Svelte/TypeScript-SPA -- Cockpit und Telefon-Ansicht, Wasserfall, Sendeleiste, Panels je Betriebsart, i18n de/en
scripts/    start.sh / stop.sh / status.sh (manueller Betrieb, auch von den Apps aufgerufen)
docs/       Projektplan, Debugging-Strategie, FT8-Plan, JS8
run/        Laufzeitdaten (nicht eingecheckt)
```

Außerhalb dieses Ordners gehören dazu: `../scripts/install/web-trx.sh`,
`../pluto_tx/webtrx_control.py` (Start/Stopp/Status für Apps und
Kommandozeile), `../pluto_tx/webtrx_widget.py` (die Zeile in den Apps)
und `../.github/workflows/web-trx.yml` (CI).

## Entwicklung (ohne Hardware)

Tests und Linter für Web-TRX laufen **aus `web-trx/backend`** mit pytest.
Die pluto-tx-Tests laufen dagegen aus der Repo-Wurzel mit
`python3 -m unittest discover tests`. Beide Ordner heißen `tests`, deshalb
nie pytest aus der Repo-Wurzel starten.

```bash
cd web-trx/backend
python3 -m venv --system-site-packages .venv && .venv/bin/pip install -e ".[dev,rtc]"   # macht sonst ./install.sh web-trx
.venv/bin/python -m pytest            # Tabellen-Tests prüfen gegen ../../pluto_tx/config.py
.venv/bin/ruff check web_trx tests
.venv/bin/uvicorn web_trx.server:create_app --factory --reload --port 8321   # SimBackend
```

```bash
cd web-trx/frontend
npm ci
npm run dev      # Vite mit Proxy auf das Backend (127.0.0.1:8321), siehe vite.config.ts
npm run check    # Typecheck
npm run build
```

`WEB_TRX_BACKEND` wählt die `SessionBackend`-Implementierung: `sim`
(Default bei direktem uvicorn-Start, keine Hardware nötig) oder `gnuradio`.

## Herkunft

Web-TRX entstand als eigenes Repository
[jochenhammes/Web-TRX](https://github.com/jochenhammes/Web-TRX) (dort mit
voller Einzelhistorie archiviert) und band pluto-tx als Submodule ein. Seit
der Zusammenführung liegt es hier; der Import-Commit nennt den
übernommenen Stand.

## Lizenz

[GPLv3](../LICENSE) — wie das ganze pluto-tx-Repository.
