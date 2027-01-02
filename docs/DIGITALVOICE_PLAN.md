# D-STAR und C4FM: Plan für die lokale Session

Stand 2027-01-01. Ziel: **D-STAR und C4FM (Yaesu System Fusion) mit Sprache senden und empfangen**, ein gemeinsamer
Installer für DMR, D-STAR und C4FM, und eine **Erkennung der Betriebsart** in Web-TRX 2.0 und `pluto-advanced-rx`.

Dieses Dokument ist der Auftrag. Es ist so geschrieben, dass die lokale Session ohne Rückfragen durcharbeiten kann.

## Stand (2027-01-01, Branch `dstar-c4fm`)

Auf Wunsch des Nutzers hat eine Cloud-Session die Phasen 1 bis 4 gebaut; die lokale Session übernimmt die Funktests.

**Fertig und ohne Funk geprüft:** gemeinsamer Installer, D-STAR und C4FM DN (Senden und Empfang), Erkennung der
Betriebsart, Flowgraphs, `pluto-cli`, beide Qt-Apps, Web-TRX 2.0 (de/en).

Messwerte:

- D-STAR: Rundlauf mit Rauschen (bis 8 dB), invertiert und mit 20 ppm Taktfehler; die drei Aufnahmen dekodieren
  durchgehend (Rufzeichen, Text, Position). `dsd-neo` dekodiert unsere Aussendung ohne Header- und Sprachfehler.
- C4FM: alle Rahmen der IQ-Aufnahme dekodieren (FICH und Rufzeichen mit gültiger Prüfsumme), die Sprache ohne
  Bitfehler und bis auf höchstens 2 Bit gleich wie bei `dsd-neo`.
- Erkennung: jede der vier Arten aus synthetischen Signalen erkannt, D-STAR und C4FM auch auf den Aufnahmen; nichts
  in 15 Minuten Rauschen und bei FM.

**Polarität D-STAR:** Eine **1 ist die höhere Frequenz** (in diesem Dokument früher offen bzw. anders angenommen). Belegt
durch MMDVM (`TXInvert=1`, mit dem auch DMR und C4FM richtig herauskommen) und die Aufnahmen. Was DSD „nicht
invertiert“ nennt, ist das Gegenteil. Der Empfänger nimmt beide Richtungen.

**D-STAR über Funk** (lokale Session, 2027-01-02, Stand 8569a57, 433,450 MHz, Pluto −30 dB bzw. HackRF VGA 10;
Empfängerton per Hüllkurve mit dem Original verglichen, 1,0 = gleich):

| Test | Ergebnis |
|---|---|
| Pluto → HackRF | ja: Rufzeichen, Text, Sprache 0,93 |
| HackRF → Pluto | ja (0,93–0,94), aber nicht zuverlässig: bei 10 und 30 dB je 3 von 5 Läufen gescheitert (siehe unten) |
| Verstimmung (HackRF-Empfang) | ±1 und ±2 kHz alles; −3 kHz Sprache zerstört, +3 kHz Kopf verpasst; ±4 kHz nichts |
| drei Durchgänge in einer Sitzung | ja |
| DMR-Gegenprobe Pluto → HackRF | ja |
| D-STAR-Funkgerät | nicht möglich, keins vorhanden |

Dabei gefunden und behoben: Der erste Slow-Data-Text war oft um ein Bit falsch (er wird jetzt erst angezeigt, wenn er
zweimal gleich kam), und bei `--json` standen `U`/`O`-Marken von GNU Radio vor Ereigniszeilen.

**C4FM über Funk** (gleicher Stand und Aufbau):

| Test | Ergebnis |
|---|---|
| Pluto → HackRF | ja: Rufzeichen und Ziel, Sprache 0,94 |
| HackRF → Pluto (10 dB) | ja, 0,94 |
| Verstimmung | ±1 und ±2 kHz alles (0,91–0,93); +3 kHz ja; −3 kHz Sprache zerstört, Ziel fehlt; ±4 kHz nichts |
| `--narrow`, Pluto → HackRF | ja, 0,90 |

Die Prozessorlast des Pluto-Empfangs ist bei D-STAR und C4FM dieselbe wie bei FM (rund 230 % eines Kerns).

**Aussetzer beim Pluto-Empfang** (Nachtrag; die frühere Deutung „bei 30 dB übersteuert“ war falsch): Von 12 Läufen
bei 10 dB scheiterten 6, davon 5 mit `O` während der Aussendung; alle gelungenen ohne. Die Pluto-Quelle verliert also
Abtastwerte. Ein Verlust kostete 33 bis 133 von 292 Sprachblöcken, oft kam der Ruf ein zweites Mal. Das lag zum großen
Teil am Empfänger, der das Synchronwort nur am erwarteten Platz suchte. Er findet es jetzt im ganzen Rahmen wieder
(D-STAR und C4FM). Nachgestellt gingen dadurch höchstens 0,3 s zusätzlich verloren; **über Funk waren es mehr:** bis
0,75 s bei einem `O`, bis 3,4 s bei mehreren. Der Ruf erscheint seitdem einmal. Verluste gab es nur, während der HackRF
am selben Rechner sendete, also unter Last. Ungewählte Dekoder bekommen deshalb kein Signal mehr, und die dauernd
laufenden Blöcke arbeiten in größeren Stücken (`config.RF_PIECE_ITEMS`); ob damit auch unter HackRF-Last nichts
verloren geht, ist für den zweiten Punkt noch nicht über Funk geprüft. Offen bleibt ein Fehlschlag ohne `O`.

**Erkennung über Funk** (Stand wie ce5fe89):

| Test | Ergebnis |
|---|---|
| `rx fm`, gesendet D-STAR / C4FM / DMR / M17 | erkannt nach 0,75 / 0,42 / 0,37 / 0,38 s; bei FM nichts |
| `rx c4fm` | 0,76 / 0,42 / 0,43 / 0,28 s; bei FM nichts |
| falsche Art | nie; Rücknahme 1,3–2,1 s nach Ende |
| Rauschen, 2 × 3 min (`rx fm`, `rx dstar`) | nichts |
| Web-TRX ohne Senden | D-STAR und C4FM wählbar, Felder da, Hinweis und „Umschalten“ gehen |
| Web-TRX, HackRF-Empfang | bei 2 von 15 Durchgängen ging der Kopf verloren („D-STAR ?“ mit Text) |

**Offen:** die Aussetzer mit den größeren Stücken über Funk nachprüfen; ob ein echtes D-STAR- oder C4FM-Gerät die Aussendung annimmt; das private
Sicherungs-Repository `dmr-decoder` nachziehen (Phase 5); C4FM VW und V/D Mode 1.

## Auftrag und Freigaben

- **Sendefreigabe ist erteilt** (Nutzer, 2027-01-01), für die Tests dieses Plans, im Rahmen von [Senden](#senden).
- Die Session arbeitet so eigenständig wie möglich. Fragen werden gesammelt und am Ende gestellt. Eine offene Frage
  hält nur den Schritt auf, der ohne sie nicht geht.
- Ohne Rückfrage: öffentliche Quellen holen, bauen, testen, fehlende Pakete installieren (sofern ohne Passwort
  möglich), Web-TRX auf dem Funkrechner neu starten, in kleinen Schritten auf `webtrx2` committen und pushen.
- Nicht ohne den Nutzer: nach `main` mergen, Release, Force-Push, Branches löschen, Systemdienste oder Firewall
  ändern, Firmware flashen.
- Nach jeder Phase eine kurze Meldung: was läuft, was geprüft ist (und wie), was offen ist.
- Das Repository ist öffentlich: keine DMR-ID, keine Rufzeichen Dritter, keine Aufnahmen einchecken.

## Ausgangslage

| Baustein | Stand |
|---|---|
| Sprachcodec | `mbelib-neo` (schon für DMR gepinnt) kodiert und dekodiert AMBE 3600x2400 (D-STAR, auch das 9-Byte-DV-Format), AMBE+2 2450 (C4FM DN) und IMBE 7200x4400 (C4FM VW) |
| Rahmen, Vorlage | [MMDVMHost](https://github.com/g4klx/MMDVMHost) (`DStarHeader`, `DStarSlowData`, `YSFFICH`, `YSFPayload` …), GPL-2.0-or-later |
| Modem, Vorlage | [MMDVM](https://github.com/g4klx/MMDVM) (`DStarRX/TX`, `YSFRX/TX`: Syncworte, Filter, Hübe), GPL-2.0-or-later |
| Referenz D-STAR | [DSD 1.7](https://github.com/szechyjs/dsd) (Wunsch des Nutzers): dekodiert Header und Sprache, Slow Data zeigt es nicht an; kein C4FM, kein Senden. Letzter Commit März 2022. ISC, Header-Dekoder GPL v2. **Nur Testwerkzeug** |
| Referenz C4FM (und D-STAR) | [dsd-neo](https://github.com/arancormonk/dsd-neo), nur Empfang, GPL-3.0-or-later. **Nur Testwerkzeug**, nichts daraus übernehmen |
| Nicht verwenden als Grundlage | `gr-qradiolink` (laut Projekt KI-erzeugt und ungeprüft); höchstens als fremder Testsender |

Alles aus MMDVM/MMDVMHost ist mit GPL-3.0 verträglich: Kopfzeilen behalten, Herkunft und Commit nennen.

**Patente:** wie bei DMR nicht Teil von `--all` und nicht im `.deb`. C4FM DN nutzt AMBE+2 (offene Frage wie bei DMR).
Der D-STAR-Codec gilt nach Amateurfunk-Quellen als patentfrei; im amtlichen Register ist das nicht geprüft.

## Entscheidungen (gelten, solange der Nutzer nichts anderes sagt)

1. **Eine Bibliothek** `libplutodv.so` für DMR, D-STAR, C4FM und die Erkennung. Die Funktionen `pluto_dmr_*` bleiben.
2. **Ein Installer-Feature** `digital` („Digitale Sprache: DMR, D-STAR, C4FM“). `./install.sh dmr` bleibt als Alias.
3. Reihenfolge: **D-STAR zuerst**, dann C4FM DN (V/D Mode 2), dann die Erkennung. VW und V/D Mode 1 später und nur
   Empfang.
4. Fremde Quellen wie bei DMR **beim Installieren** auf gepinntem Commit holen (`packaging/components.lock`), eigene
   Glue-, Modem- und Wrapper-Dateien in `scripts/install/`. Lässt sich ein MMDVM-Teil nicht unverändert übersetzen,
   die nötigen Dateien mit Kopfzeile ins Repository übernehmen.
5. Die Erkennung **schlägt nur vor**, sie schaltet nicht selbst um.
6. D-STAR nur DV (Sprache mit Slow Data), kein DD. Relais-Felder einstellbar, Vorgabe Direktbetrieb. C4FM und D-STAR
   über ein Relais werden nicht getestet.

## Wo DMR heute eingebaut ist (das Muster für beide)

- Bibliothek: `scripts/install/dmr.sh`, `dmr_wrap.c`, `dmr_tx.c`, `dmr_testsignal.c`, `features.sh`, `pluto_tx/paths.py`,
  `pluto_tx/doctor.py`, `packaging/components.lock`
- Empfang: `pluto_advanced_rx/dmr_ctypes.py`, `dmr_decoder.py`, `flowgraph.py` (Zweig hinter `if_filter`, `MODE_DMR`,
  LO-Versatz), `gui.py`, `config.py`
- Senden: `pluto_tx/dmr_codec.py`, `dmr.py`, `flowgraph.py` (Nachlauf beim Loslassen, Not-Aus), `gui.py`, `config.py`
- CLI: `pluto_cli/rx.py`, `tx.py`, `runtime.py`, `README.md`
- Web-TRX: `web-trx/backend/web_trx/` (`radio_backend.py`, `modes.py`, `session.py`, `sim_backend.py`, `rig/`) und
  `frontend/src/lib/` (`state/`, `labels.ts`, `i18n/de|en`, `snap.ts`, `tuning.ts`)
- Tests: `tests/test_dmr.py`, `test_dmr_tx.py`, `test_installer.py`, `test_components_lock.py`

## Phasen

### 0. Werkzeuge

- MMDVM und MMDVMHost holen, Commits festhalten. `DSD 1.7` (mit `mbelib`) und `dsd-neo` außerhalb des Repositorys bauen.
- **Fertig, wenn** beide eine eigene DMR-Aussendung (FM-demoduliertes Basisband als WAV) dekodieren. Damit ist die
  Prüfkette geprüft, bevor sie über D-STAR und C4FM urteilt.

### 1. Gemeinsamer Installer (ohne neue Funktion)

- `libplutodv.so` mit dem heutigen DMR; Feature `digital`, Alias `dmr`, Stempel, `doctor`, `paths.py`.
- Eine alte Installation (`dmr_build/`) wird beim nächsten `./install.sh` als „veraltet“ erkannt und neu gebaut.
- **Fertig, wenn** alle vorhandenen Tests grün sind und die Installation aus leerem Zustand und als Update läuft.

### 2. D-STAR

1. Bibliothek: Header (Faltungscode, Interleaver, Scrambler, CRC), Sprachrahmen, Slow Data (Header-Wiederholung und
   20-Zeichen-Text), Endekennung; GMSK 4800 bit/s, Sender und Empfänger; spätes Einsteigen über die Slow Data.
2. Tests ohne Funk: Rundlauf Sender → Empfänger (auch mit Rauschen und ±500 Hz Ablage), DSD 1.7 und `dsd-neo` dekodieren unsere
   Aussendung (Rufzeichen und verständliche Sprache), der eigene Empfänger dekodiert ein **fremdes** Signal
   (öffentliche Beispielaufnahme, echte Aussendung in der Luft oder fremder Testsender).
3. Flowgraphs, CLI (`tx dstar`, `rx dstar`), beide Qt-Apps, Web-TRX (Moduswahl, Rufliste, Felder MYCALL aus den
   Stationsdaten, URCALL, RPT1/RPT2, Text), de und en.
4. Funk: siehe [Funktests](#funktests).

### 3. C4FM (DN)

Wie Phase 2: FICH, DCH (Rufzeichen), V/D-Mode-2-Sprachrahmen mit eigenem Fehlerschutz um die 49 Codec-Bits, Header und
Terminator; 4FSK 4800 Symbole/s (dem DMR-Modem sehr ähnlich, Hübe und Filter laut `YSFTX`). Rufzeichen aus den
Stationsdaten, Ziel „ALL“, DG-ID einstellbar.

### 4. Erkennung der Betriebsart

- Ein Block `pluto_advanced_rx/dv_detect.py` über `libplutodv.so`: sucht **gleichzeitig** die Syncworte von DMR, D-STAR,
  C4FM und M17 (beide Polaritäten) im FM-demodulierten Kanal (12,5 kHz). Die Syncworte aus den `*Defines.h` von MMDVM
  nehmen, nicht aus dem Gedächtnis.
- Läuft in FM, DMR, D-STAR, C4FM und M17, je Empfänger; in anderen Arten aus. Er darf kaum Rechenzeit kosten.
- Gemeldet wird erst bei **mehreren Treffern im richtigen Abstand** (DMR 30/60 ms, M17 40 ms, C4FM 100 ms, D-STAR
  Daten-Sync alle 420 ms), damit Rauschen nicht auslöst.
- Web-TRX und `pluto-advanced-rx`: Passt das Erkannte nicht zur gewählten Art, erscheint ein Hinweis „Signal sieht nach
  D-STAR aus“ mit dem Knopf **Umschalten**. Er verschwindet, wenn das Signal weg ist oder die Art passt. `pluto-cli rx`
  meldet es als Ereignis.
- `snap.ts` und `tuning.ts` um die neuen Arten ergänzen (Raster 12,5 kHz, Einrasten auf die Signalmitte).
- **Fertig, wenn** jede der vier Arten bei gutem Signal innerhalb von 1,5 s erkannt wird, keine als eine andere, und
  10 Minuten Rauschen sowie FM-Sprache nichts melden.

### 5. Abschluss

- README, `pluto_cli/README.md`, `web-trx/README.md`, `docs/release/next.md`, dieses Dokument (Stand und Messwerte).
- Das private Sicherungs-Repository `dmr-decoder` nachziehen: neue Quellen, `build.sh` und Installationsskript. Sonst
  passt dessen `install-dmr.sh` nicht mehr zu pluto-tx.
- Web-TRX auf dem Funkrechner mit dem neuen Stand neu starten.

## Beispielaufnahmen

Fremde Signale zum Prüfen des Empfängers (Phasen 2 bis 4).

**C4FM als IQ:** `dsd.zip` von [sdrangel.org/iq-files](https://www.sdrangel.org/iq-files/) (Hinweis des Nutzers).
Die Seite liefert automatischen Abrufen nichts: Der Nutzer lädt die Datei von Hand (`~/Downloads/dsd.zip`,
SHA-256 `fdeb3d0831882a4cf6614c6c43567df01a0c94ba4f876bdc9879cf17ebd99797`). In ein eigenes Verzeichnis entpacken,
nicht einchecken. Das ist der bevorzugte C4FM-Test. Fehlt die Datei, mit den Aufnahmen unten weiterarbeiten und am
Ende danach fragen.

Gemessen (2027-01-01):

- `dsd.2021-12-02T16_44_54_046.wav`: IQ als Stereo-WAV, 16 Bit, 74999 S/s, 15,9 s; I links, Q rechts,
  Polarität normal, Träger −180 Hz neben der Mitte.
- Aussendung von 5,0 bis 12,6 s: 76 Rahmen im Abstand von 100 ms.
- FICH mit `YSFFICH` aus MMDVMHost (`c78fb0d`): 76 von 76 dekodiert. 1 Header (FI 0), 74 Sprachrahmen,
  1 Terminator (FI 2), alle DT 2, also **V/D Mode 2 (DN)**.
- Äußerer Hub nur rund **±1,36 kHz**, die Hälfte der üblichen ±2,7 kHz. Der Empfänger muss den Maßstab deshalb aus
  dem Sync bestimmen und darf keinen festen Hub annehmen. Das gilt auch für die Erkennung.
- Noch nicht geprüft: Sprache, Rufzeichen (DCH).

Die folgenden sind **Diskriminator-Audio** (FM-demoduliert), S16LE, mono, 48 kHz:

| Datei | Länge | Inhalt |
|---|---|---|
| [dstar_f1zil_1.dis](https://github.com/f4exb/dsdcc/raw/master/samples/dstar_f1zil_1.dis) | 22 s | D-STAR mit Header, laut Quelle viele Fehler |
| [dstar_f1zil_2.dis](https://github.com/f4exb/dsdcc/raw/master/samples/dstar_f1zil_2.dis) | 18 s | D-STAR ohne Header (spätes Einsteigen) |
| [ysf_f5zoo.dis](https://github.com/f4exb/dsdcc/raw/master/samples/ysf_f5zoo.dis) | 44 s | C4FM |
| [dstar_f1zil_48k.s16](https://github.com/Newspicel/sdrmm/raw/main/fixtures/dstar_f1zil_48k.s16) | 2,5 s | D-STAR, erwartete Header-Felder bekannt |
| [ysf_f5zoo_48k.s16](https://github.com/Newspicel/sdrmm/raw/main/fixtures/ysf_f5zoo_48k.s16) | 2,5 s | C4FM, erwartete Header-Felder bekannt |

- Die erwarteten Felder stehen in der [sdrmm-README](https://github.com/Newspicel/sdrmm/blob/main/fixtures/README.md).
- [dsdcc](https://github.com/f4exb/dsdcc/blob/master/samples/Readme.md) nennt keine Lizenz, sdrmm gibt GPL-3.0 an.
  Die Dateien enthalten echte Rufzeichen Dritter: **nicht einchecken**. Ein Test lädt sie bei Bedarf in ein
  ignoriertes Verzeichnis und wird ohne sie übersprungen.
- Für den normalen Empfangsweg das Audio wieder FM-modulieren (IQ). Der Maßstab ist unbekannt: den Hub so
  einstellen, dass die äußeren Symbole zum Sollwert passen, und beide Polaritäten zulassen.
- Geladen sind die Dateien schon (Größen geprüft), dekodiert hat sie noch niemand. Zuerst mit den Referenzen
  prüfen: D-STAR mit DSD 1.7 und `dsd-neo`, C4FM mit `dsd-neo`.

## Senden

- Frequenz **433,450 MHz** simplex (wie bei den DMR-Tests) oder eine andere Simplexfrequenz für digitale Sprache laut
  Bandplan. **Nie** auf Relais-Ein- oder -Ausgaben.
- Vorher hören; ist die Frequenz belegt, warten.
- Kleine Leistung wie in `webtrx2/STAGE0.md`: Pluto 30 dB Dämpfung, HackRF VGA 10 dB ohne Verstärker.
- Rufzeichen aus den Stationsdaten in jeder Aussendung. Höchstens 30 s am Stück. Jeder Test hat ein hartes Zeitlimit;
  keine Sendeschleife ohne Aufsicht.
- Senden läuft immer über die vorhandenen Sicherungen (PTT, Zeitlimit, NOTAUS).

## Funktests

Die Geräte sind Pluto, HackRF und RTL-SDR. Das vorhandene DMR-Funkgerät kann weder D-STAR noch C4FM.

1. Pluto sendet, HackRF oder RTL-SDR empfängt, und umgekehrt: Rufzeichen, Text, verständliche Sprache, Ende sauber.
2. Dieselbe Aussendung, vom zweiten SDR aufgezeichnet, durch die Referenzen (D-STAR: beide, C4FM: `dsd-neo`).
3. Bandbreite und Nachbarkanal messen wie bei DMR.
4. Erkennung: nacheinander alle Arten senden, der Empfänger steht jeweils auf einer falschen.
5. Echte Signale aus der Luft, falls eines zu hören ist (nur Empfang).

**Offen bleibt ohne D-STAR- bzw. C4FM-Funkgerät:** ob ein echtes Gerät unsere Aussendung annimmt. Das im Abschlussbericht
so sagen und den Testablauf für den Nutzer beschreiben.

## Startauftrag für die lokale Session

> Lies `docs/DIGITALVOICE_PLAN.md` auf `webtrx2` und setze ihn Phase für Phase um. Arbeite so eigenständig wie möglich,
> melde dich nach jeder Phase kurz und sammle Fragen für den Schluss. Die Sendefreigabe gilt im Rahmen des
> Abschnitts „Senden“.
