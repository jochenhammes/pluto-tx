# Paritätsliste: heutiges Web-TRX → Web-TRX 2.0

Jede Funktion des heutigen Web-TRX zum Abhaken. Stand: Branch `webtrx2`, Commit `863b702`; Zeilennummern
gelten für diesen Stand. Pfade ohne Ordner liegen in `web-trx/`: `lib/…` und `App.svelte` unter
`frontend/src/`, `*.py` ohne Ordner unter `backend/web_trx/`.

Nicht enthalten, weil es das heute in Web-TRX nicht gibt: DMR, Speicherkanäle, Relaisablage, RX-Aufnahme,
zweiter Empfänger, Englisch. Das sind neue Funktionen (`docs/UX_CONCEPT.md`).

Die Liste entstand durch Lesen des Codes, nicht durch Bedienen der Oberfläche.

## Stand der Prüfung (2027-01-01)

Jeder Punkt wurde im Code von 2.0 nachverfolgt (Bedienelement → Anfrage → Server → Ereignis → Anzeige). Ein Teil
der nachgebauten Punkte wurde zusätzlich im Browser mit dem Simulator bedient. **Nichts davon ist mit echter
Hardware geprüft.**

- ✓ vorhanden: 152
- ✓ nachgebaut: 20
- ≠ abweichend (Satz in der Zeile): 13
- ✗ fehlt: 0

Die Häkchen gelten für Desktop und iPad. Die iPhone-Ansicht ist nach Konzept auf Sprechen und Mithören beschränkt:
Text- und FT8/JS8-Betriebsarten sowie Karte und Tabelle sind dort nicht wählbar.

Bei RX-07 ist die Schwellenmarke nachgebaut; die Zeile zählt wegen der Offen/Zu-Anzeige als abweichend.

## Anmeldung, Verbindung, Grundgerüst

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **BAS-01** Anmelden mit einem gemeinsamen Passwort; Meldung bei falschem Passwort | ✓ | `lib/Login.svelte:25`, `lib/auth.ts:33`, `server.py:125` |
| **BAS-02** Sitzung per HttpOnly-Cookie, 12 h gültig, übersteht Server-Neustarts (nur Token-Hashes gespeichert) | ✓ | `auth.py:24`, `auth.py:85` |
| **BAS-03** Abmelden | ✓ | `App.svelte:849`, `server.py:136` |
| **BAS-04** Abgelaufene Sitzung führt zurück zur Anmeldung | ✓ | `App.svelte:503` |
| **BAS-05** WebSocket nur mit gültiger Sitzung | ✓ | `server.py:160` |
| **BAS-06** Verbindungsanzeige im Kopf (verbunden + Backend / verbindet / getrennt) | ✓ nachgebaut: Punkt und Ping wie bisher in 2.0, dazu „getrennt“ im Klartext und „verbunden · Backend“ als Tooltip. | `App.svelte:1413` |
| **BAS-07** Automatisches Neuverbinden mit Wartezeiten; Meldungen „verloren“ und „wiederhergestellt“ | ✓ | `lib/ws.ts:61`, `App.svelte:479` |
| **BAS-08** Nach (Neu-)Verbinden wird der ganze Serverzustand übernommen (`hello`): Geräte, Modi, Parameter, Regler, getastet, scharfe FT8/JS8-Serie | ✓ nachgebaut: APRS-Auto-Bestätigung, FFT-Zoom und JS8-Automatik-Status werden beim Verbinden übernommen. | `session.py:373`, `App.svelte:514` |
| **BAS-09** Mehrere Tabs/Browser gleichzeitig: alle sehen dasselbe und dürfen bedienen | ≠ abweichend: alle sehen dasselbe, aber nur ein Browser bedient den Sender („Übernehmen“); das bloße Öffnen einer Seite beansprucht ihn nicht mehr (Fehler behoben). | `session.py:223`, `session.py:567` |
| **BAS-10** Meldungsbanner unter der Kopfzeile (höchstens 3, verschwinden selbst, per Klick schließbar) | ✓ | `App.svelte:466`, `App.svelte:1426` |
| **BAS-11** Fehlermeldungen direkt am Empfänger- bzw. Sender-Bereich | ✓ | `App.svelte:1692`, `App.svelte:2237` |
| **BAS-12** Stationsdaten Rufzeichen + Locator: ändern, serverseitig prüfen und speichern, bei Ablehnung alten Wert zurücksetzen | ✓ | `App.svelte:385`, `station.py:21`, `App.svelte:797` |
| **BAS-13** Startwert der Stationsdaten aus Umgebungsvariablen | ✓ | `station.py:46` |
| **BAS-14** Rufzeichen dient als Vorbelegung für das M17-Quellrufzeichen | ✓ | `App.svelte:383` |
| **BAS-15** Reiter „Events“: Protokoll der letzten 80 Serverereignisse | ≠ abweichend: die letzten 150 Ereignisse im Panel „Log“. | `App.svelte:458`, `App.svelte:2325` |
| **BAS-16** Reiter „TX-Verlauf“: letzte Aussendungen mit Modus, Frequenz, Zeit, Dauer, Parametern; laufende als „läuft…“ | ✓ | `App.svelte:2307`, `App.svelte:839` |
| **BAS-17** TX-Log in SQLite; Abruf über `/tx-log` (nur angemeldet); FT8/JS8 mit gesendetem Text, JS8 je Rahmen | ✓ | `txlog.py:27`, `server.py:146`, `session.py:537` |
| **BAS-18** Trennlinie zwischen Wasserfall und unterem Bereich ziehen (auch Touch), Doppelklick setzt zurück; Höhe je Browser gemerkt, Karten-Modi mit eigener Höhe | ≠ abweichend: keine ziehbare Trennlinie; die Einstellungen stehen rechts in einem einklappbaren Panel, der Wasserfall füllt den Rest. | `App.svelte:193`, `App.svelte:219` |

## Geräte

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **DEV-01** Empfänger: PlutoSDR, HackRF, RTL-SDR, Xiegu X6200 (soweit vorhanden) | ✓ | `radio_backend.py:238` |
| **DEV-02** Sender: PlutoSDR, HackRF, Xiegu X6200 | ✓ | `radio_backend.py:239` |
| **DEV-03** RX und TX unabhängig wählen, scannen, Verbindung aus Liste oder „(auto)“, verbinden, trennen | ✓ | `App.svelte:952`, `App.svelte:1203`, `radio_backend.py:424` |
| **DEV-04** Vor dem Verbinden Gerätetest mit Zeitlimit; verständliche Fehlermeldung | ✓ | `radio_backend.py:434` |
| **DEV-05** Nach dem Verbinden startet sofort der gewählte Modus | ✓ | `App.svelte:627` |
| **DEV-06** Modusliste je Gerät gefiltert (was das Gerät kann und was installiert ist) | ✓ | `radio_backend.py:415`, `radio_backend.py:1940` |
| **DEV-07** Server-Neustart öffnet vorher verbundene RX/TX im letzten Modus wieder, tastet dabei nie | ✓ | `radio_backend.py:794` |
| **DEV-08** Bedien-Einstellungen serverseitig gespeichert: Frequenzen, Modi, Modusparameter, Gerät, Gains, Leistung je Gerät, TX-Aufbereitung, Wasserfall, Station | ✓ | `radio_backend.py:628`, `radio_backend.py:592` |
| **DEV-09** Pluto als RX und TX zugleich: RX-Bandbreite fest auf TX-Rate, Auswahl gesperrt mit Erklärung; eigene Wahl kommt später zurück | ✓ | `radio_backend.py:444`, `App.svelte:712` |
| **DEV-10** X6200: am Gerät verstellte Frequenz läuft in der Oberfläche nach | ✓ | `radio_backend.py:983` |
| **DEV-11** X6200: Funkgerät bricht Sendung selbst ab (SWR) → Meldung und enttasten | ✓ | `radio_backend.py:977` |

## Frequenz

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **FRQ-01** Große Frequenzanzeige für RX und TX mit Tausenderpunkten | ≠ abweichend: Anzeige in MHz mit Hz-Auflösung („439,1500 00“) statt Hz mit Tausenderpunkten. | `lib/FreqInput.svelte:94` |
| **FRQ-02** Mausrad über einer Ziffer ändert genau diese Stelle | ✓ | `lib/FreqInput.svelte:51` |
| **FRQ-03** Klick/Enter: Eingabe als Hz oder MHz (`145,15`, `145.150.000`); Escape verwirft | ✓ | `lib/FreqInput.svelte:31`, `lib/FreqInput.svelte:75` |
| **FRQ-04** Abstimmen auch ohne Verbindung (gilt beim nächsten Verbinden) | ✓ nachgebaut: die Frequenz geht auch ohne Gerät an den Server. | `radio_backend.py:512` |
| **FRQ-05** „= RX“: Empfangsfrequenz für den Sender übernehmen | ≠ abweichend: kein „= RX“-Knopf; der Sender folgt dem Empfänger, und „Simplex“ im Kopplungsmenü setzt TX = RX. | `App.svelte:1751` |
| **FRQ-06** Klick in Spektrum/Wasserfall stimmt den Empfänger ab (auf 100 Hz gerundet; nicht in Modi mit fester Frequenz) | ✓ | `App.svelte:1186` |
| **FRQ-07** TX-Frequenz während des Tastens gesperrt | ✓ | `radio_backend.py:505` |
| **FRQ-08** Oszillator-Korrektur in ppm, getrennt für RX und TX (±200) | ✓ | `App.svelte:1483`, `App.svelte:1754`, `radio_backend.py:216` |
| **FRQ-09** Modi mit fester Frequenz (ADS-L, ADS-B, MeshCore): Feld gesperrt mit Erklärung, beim Verlassen kommt die alte Frequenz zurück | ≠ abweichend: Erklärung als Tooltip an der Frequenz; am iPhone ist das Feld nur gesperrt. | `App.svelte:1457`, `radio_backend.py:847` |

## Empfang: Regler und Audio

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **RX-01** Modi: FM, SSB (USB), LSB, M17, RADE, WFM, POCSAG, RTTY, FT8, JS8, JTTY, ADS-L, ADS-B, APRS, MeshCore | ✓ | `radio_backend.py:95` |
| **RX-02** Empfangsbandbreite (Sample-Rate) je Gerät, „Standard“ möglich; Mindestrate in Datenmodi | ✓ | `App.svelte:1473`, `radio_backend.py:549` |
| **RX-03** Direct Sampling beim RTL-SDR: aus / I / Q (KW) | ✓ | `App.svelte:1462`, `radio_backend.py:210` |
| **RX-04** Verstärkungsart (Manuell/AGC-Varianten) je Gerät | ✓ | `App.svelte:1547` |
| **RX-05** Alle Verstärkungsstufen des Geräts als Regler bzw. Schalter (Pluto, RTL Tuner, HackRF LNA/VGA/AMP), gesperrt solange AGC regelt | ✓ | `App.svelte:1565`, `radio_backend.py:1984` |
| **RX-06** Vom Gerät selbst geänderte Verstärkung wird angezeigt | ✓ | `App.svelte:748` |
| **RX-07** Squelch: Schwelle, Offen/Zu-Punkt, Pegelbalken mit Schwellenmarke, dBFS-Wert; Hysterese und Haltezeit | ≠ abweichend: Schwellenmarke nachgebaut; „offen/zu“ steht als Text im Empfänger-Reiter, der Pegelbalken wird bei offener Sperre grün. | `App.svelte:1562`, `radio_backend.py:1019` |
| **RX-08** RX-Audio an/aus (aus in reinen Datenmodi) | ≠ abweichend: ein Ton-Knopf für beide Empfänger; er bleibt in Datenmodi aktiv (der Server schickt dort keinen Ton). | `App.svelte:1190` |
| **RX-09** Lautstärke 0–200 %, je Browser gemerkt | ✓ | `App.svelte:1507`, `App.svelte:233` |
| **RX-10** Jitter-Puffer mit Anzeige von Füllstand und Aussetzern | ≠ abweichend: Puffer und Aussetzer werden nur beim Ton über WebSocket angezeigt (WebRTC puffert selbst). | `lib/audio.ts:19`, `App.svelte:1510` |
| **RX-11** Stereo-Ton (WFM) | ✓ | `protocol.py:27` |
| **RX-12** Optional Ton zusätzlich am Server-Lautsprecher (`WEB_TRX_RX_LOCAL_AUDIO`) | ✓ | `radio_backend.py:382` |
| **RX-13** FM: De-Emphasis 750 µs schaltbar | ✓ | `App.svelte:1516` |
| **RX-14** WFM: Stereo an/aus und De-Emphasis 50/75/aus, ohne Neuaufbau | ✓ | `App.svelte:1525`, `radio_backend.py:491` |
| **RX-15** WFM: Pilotton-Anzeige (Stereo/Mono, Hub in kHz) | ✓ | `App.svelte:1538`, `radio_backend.py:1049` |
| **RX-16** Empfänger-Hinweis, wenn nicht verbunden | ✓ | `App.svelte:1694` |

## Wasserfall und Spektrum

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **WF-01** Spektrum mit Frequenzskala und Wasserfall, füllt die verfügbare Fläche | ✓ | `lib/Waterfall.svelte:91`, `lib/Waterfall.svelte:146` |
| **WF-02** Gleichmäßiger Lauf: alle Zeilen werden übertragen, der Browser taktet das Zeichnen | ✓ | `radio_backend.py:1003`, `lib/Waterfall.svelte:134` |
| **WF-03** Zoom bis ×128 als echte Zoom-FFT auf dem Server (Ausschnitt-Zoom im Browser beim Simulator) | ✓ | `App.svelte:1708`, `radio_backend.py:221` |
| **WF-04** Floor- und Ceiling-Regler | ✓ | `App.svelte:1700`, `App.svelte:1704` |
| **WF-05** Auto-Pegel (folgt dem Rauschboden, pausiert beim Senden) | ✓ | `lib/Waterfall.svelte:24`, `App.svelte:1726` |
| **WF-06** Mittelung 1–50 Zeilen | ✓ | `App.svelte:1714` |
| **WF-07** FFT-Größe wählbar | ✓ | `App.svelte:1721` |
| **WF-08** Marken RX (Linie) und TX (Linie, beim Senden rot) | ✓ | `App.svelte:1680` |
| **WF-09** Empfangsbandbreite des Modus als Band mit Kanten im Spektrum und Wasserfall | ✓ | `App.svelte:1676`, `lib/Waterfall.svelte:60` |
| **WF-10** FT8/JS8: Decoder-Band markiert; eigenes TX-Signal an Offset und Breite | ✓ nachgebaut: Decoder-Band 200–3000 Hz über der Anruffrequenz. | `App.svelte:1683`, `App.svelte:1687` |

## Senden: gemeinsam

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **TX-01** Modi: FM, SSB (USB), LSB, M17, RADE, POCSAG, RTTY, Waterfall Writer (digitext), FT8, JS8, JTTY, APRS, MeshCore | ✓ nachgebaut: Waterfall Writer war nicht mehr erreichbar; jetzt als Nur-Sende-Knopf unter „Text“. | `radio_backend.py:165` |
| **TX-02** Leistungsregler über den ganzen Gerätebereich mit Einheit; je Gerät gemerkt; sicherer Standard beim ersten Verbinden und nach Neustart | ✓ nachgebaut: Regler am iPhone unter „Optionen“. | `App.svelte:2123`, `radio_backend.py:1503`, `radio_backend.py:1890` |
| **TX-03** HackRF-RF-Verstärker (+14 dB) schaltbar, bei jedem Verbinden wieder aus | ✓ nachgebaut: Hinweis „aus bei jedem neuen Verbinden“. | `App.svelte:2130`, `radio_backend.py:654` |
| **TX-04** Sprachmodi: PTT halten mit Maus/Touch; Loslassen, Verlassen, Abbruch enttasten | ✓ | `App.svelte:2196`, `App.svelte:1290` |
| **TX-05** Leertaste als PTT (nicht beim Tippen in Feldern) | ✓ | `App.svelte:1329` |
| **TX-06** PTT frei bei Fokusverlust, verborgenem Tab oder Verlassen der Seite | ✓ | `App.svelte:1402`, `App.svelte:1403` |
| **TX-07** Offene Feldänderungen werden vor dem Tasten übernommen | ✓ | `App.svelte:1242` |
| **TX-08** Datenmodi: „Aussenden“ sendet genau einmal, der Sender enttastet selbst | ✓ | `App.svelte:1339`, `radio_backend.py:1798` |
| **TX-09** Anzeige der Auftast-Zeit und der TX-Audio-Statistik (Puffer, Dauer, Lücke, Aussetzer, verworfen) | ≠ abweichend: Auftast-Zeit nur in der Sendeleiste ab 1101 px Breite; die Audio-Statistik steht unter „Mein Audio“. | `App.svelte:2240`, `App.svelte:791` |
| **TX-10** TX-Bereich optisch markiert, solange gesendet wird | ✓ | `App.svelte:1730` |
| **TX-11** Ablehnungen vor dem Senden (Band, fehlende Angaben, leerer Text) mit Meldung, ohne RF | ✓ | `radio_backend.py:2150` |
| **TX-12** Moduswechsel während des Sendens oder bei scharfer FT8-Serie gesperrt | ≠ abweichend: die Server-Sperre ist unverändert; der Empfänger darf die Betriebsart wechseln, der Sender behält seine, solange er belegt ist. | `radio_backend.py:1432` |
| **TX-13** Nach NOTAUS: „Sender wieder aktivieren“, vorher keine Aussendung | ✓ nachgebaut: nach NOTAUS bleibt der Sender auch bei Betriebsart- oder Feldänderungen gesperrt, bis man ihn wieder scharf macht. | `App.svelte:2189` |

## Senden: Audioquelle und Aufbereitung

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **AUD-01** Quelle: jeder Audioeingang des Browser-Rechners; „Geräte freigeben“ für die Namen; Liste folgt Ein-/Ausstecken | ✓ | `lib/TxAudioSource.svelte:49`, `App.svelte:936` |
| **AUD-02** Quelle: Audiodatei (höchstens 50 MB / 10 min), spielt ab Anfang bei PTT | ✓ nachgebaut: Fehlermeldungen zur Datei übersetzt. | `lib/TxAudioSource.svelte:57`, `lib/audio.ts:236` |
| **AUD-03** Datei in Schleife oder Aussendung endet am Dateiende | ✓ | `lib/TxAudioSource.svelte:62` |
| **AUD-04** Sprachverarbeitung des Browsers schaltbar, je Gerät gemerkt | ✓ | `lib/TxAudioSource.svelte:52` |
| **AUD-05** Eingangspegel −30 … +20 dB mit Spitzenpegelanzeige (dBFS) | ✓ nachgebaut: Bereich −30 … +20 dB, Spitzenpegel in dBFS, rot ab −3 dBFS. | `lib/TxAudioSource.svelte:66` |
| **AUD-06** „Pegel anzeigen“: Mikrofon offen ohne zu tasten | ✓ | `App.svelte:1258` |
| **AUD-07** Wahl der Quelle je Browser gemerkt; während PTT gesperrt | ✓ | `App.svelte:420`, `lib/TxAudioSource.svelte:39` |
| **AUD-08** Eingang verschwindet während der Aussendung → PTT frei mit Meldung | ✓ | `App.svelte:866` |
| **AUD-09** NF-Pegel | ✓ | `App.svelte:2153` |
| **AUD-10** Rauschsperre (Gate) mit Schwelle | ✓ | `App.svelte:2158` |
| **AUD-11** Kompressor mit Schwelle, Verhältnis und Anzeige der Pegelreduktion | ✓ | `App.svelte:2171` |
| **AUD-12** Limiter | ✓ | `App.svelte:2175` |
| **AUD-13** FM: Subton-Pegel | ✓ | `App.svelte:2179` |

## Modus FM, M17, RADE

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **VOI-01** FM TX: Hub ±2,5 / ±5 kHz | ✓ | `App.svelte:1766` |
| **VOI-02** FM TX: CTCSS-Ton aus oder Liste | ✓ | `App.svelte:1774` |
| **VOI-03** FM TX: Pre-Emphasis 750 µs | ✓ | `App.svelte:1782` |
| **VOI-04** M17 TX: Quell- und Zielrufzeichen | ✓ | `App.svelte:1788`, `App.svelte:1792` |
| **VOI-05** M17 RX: Rufzeichen Absender → Ziel und Zeitpunkt | ✓ | `lib/RxDecoder.svelte:61`, `radio_backend.py:1412` |
| **VOI-06** RADE TX: „End-of-Over senden“ schaltbar | ✓ | `App.svelte:1911` |
| **VOI-07** RADE RX: Synchronisation, SNR, Frequenzablage | ✓ | `lib/RxDecoder.svelte:94` |

## POCSAG, RTTY, Waterfall Writer

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **TXT-01** POCSAG TX: RIC und Text | ✓ | `App.svelte:1797`, `App.svelte:1801` |
| **TXT-02** POCSAG RX: Liste mit Zeit, RIC/Funktion, Baudrate, Text | ✓ | `lib/RxDecoder.svelte:53` |
| **TXT-03** RTTY RX: Mark, Shift, Baud, Reverse, mitlaufende AFC | ≠ abweichend: Mark, Shift, Baud und Reverse gelten für RX und TX gemeinsam. | `App.svelte:1650` |
| **TXT-04** RTTY RX: laufender Text mit Mitscrollen und „Leeren“ | ✓ | `lib/RxDecoder.svelte:52`, `lib/RxDecoder.svelte:39` |
| **TXT-05** RTTY TX: Text (120 Zeichen), Mark, Shift, Baud, Reverse | ≠ abweichend: Mark, Shift, Baud und Reverse wie beim Empfang (gemeinsam). | `App.svelte:1948` |
| **TXT-06** Waterfall Writer TX: Text, horizontal/vertikal, Schriftgröße, Abstand zum Träger | ✓ nachgebaut: wieder erreichbar (siehe TX-01). | `App.svelte:1975`, `App.svelte:1981`, `App.svelte:1993` |

## FT8

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **FT8-01** RX: Decoder wählbar (automatisch / jt9 / ft8lib) | ✓ | `App.svelte:1586` |
| **FT8-02** Slot-Uhr nach Serverzeit mit Balken und 1./2. Slot | ✓ | `App.svelte:1591`, `App.svelte:589` |
| **FT8-03** Warnung, wenn die Server-Uhr nicht per NTP synchron ist | ✓ | `clock.py:31`, `App.svelte:1598` |
| **FT8-04** Decode-Tabelle nach Slots (UTC, dB, DT, Hz, Nachricht), Status mit Slotzahl und Fehler | ✓ nachgebaut: Zwischenzeile je Slot (UTC) und Spalte DT. | `lib/RxDecoder.svelte:68` |
| **FT8-05** Filter „nur CQ“; CQ und an mich gerichtete Zeilen hervorgehoben | ✓ | `lib/RxDecoder.svelte:29`, `lib/RxDecoder.svelte:31` |
| **FT8-06** Klick auf Decode: DX-Rufzeichen und Gegenslot übernehmen | ✓ | `App.svelte:1382` |
| **FT8-07** TX: Nachrichtenart CQ, Antwort, Rapport, R-Rapport, RRR, RR73, 73, Freitext (13) | ✓ | `App.svelte:2003`, `modes.py:69` |
| **FT8-08** TX: DX-Rufzeichen, Rapport, Offset, Slot, Anzahl Aussendungen (bis 20), Driftkompensation | ✓ nachgebaut: Driftkompensation stand nur in der Sendeleiste und fehlte auf schmalen Bildschirmen; jetzt bei den übrigen Sendefeldern. | `App.svelte:2016`, `App.svelte:2022`, `App.svelte:2031`, `App.svelte:2036`, `App.svelte:2042` |
| **FT8-09** Vorschau des Textes, der wirklich gesendet wird | ✓ | `App.svelte:2050`, `session.py:508` |
| **FT8-10** Scharf schalten → Countdown bis Slot → Senden (n/m); zweiter Klick bricht jederzeit ab | ✓ | `App.svelte:1345`, `ft8_series.py:89` |
| **FT8-11** Abbruchgrund wird gemeldet; Eingaben bei scharfer Serie gesperrt | ✓ | `App.svelte:686`, `App.svelte:1999` |
| **FT8-12** RX-Bandbreite am Pluto gesperrt, solange eine Serie scharf ist | ✓ | `radio_backend.py:543` |

## JS8

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **JS8-01** RX: Geschwindigkeit (Normal/Fast/Turbo/Slow/alle) und Decoder (automatisch/JS8Call/eigener) | ✓ nachgebaut: Decoder „eigener“ benannt. | `App.svelte:1625`, `App.svelte:1631` |
| **JS8-02** Perioden-Uhr, NTP-Warnung | ✓ | `App.svelte:1643` |
| **JS8-03** Reiter Chat: Nachrichten, Filter je Rufzeichen/Gruppe, eigene und an mich markiert, offene Nachrichten, Mitscrollen | ✓ | `lib/Js8Panel.svelte:120`, `lib/Js8Panel.svelte:51` |
| **JS8-04** Reiter Band: letzte Rahmen je Audiofrequenz | ✓ | `lib/Js8Panel.svelte:121` |
| **JS8-05** Reiter Stationen: Rufzeichen, Grid, SNR, Hz, Zeit, letzter Text | ✓ | `lib/Js8Panel.svelte:251` |
| **JS8-06** Klick auf Station/Nachricht → Feld „An“ | ✓ | `App.svelte:1374` |
| **JS8-07** TX: Art CQ, Heartbeat, ALLCALL, gerichtet, SNR-Frage, SNR-Antwort, ACK, Freitext | ✓ | `App.svelte:2059`, `modes.py:88` |
| **JS8-08** TX: An, Rapport, Text, Geschwindigkeit, Offset, Driftkompensation | ✓ nachgebaut: Driftkompensation bei den Sendefeldern, Offset-Obergrenze = Bereich minus Signalbreite. | `App.svelte:2066`, `App.svelte:2073`, `App.svelte:2082`, `App.svelte:2090`, `App.svelte:2096` |
| **JS8-09** Vorschau mit Rahmenzahl, Dauer und Problemtext; Hinweis bei fehlendem JSC-Wörterbuch | ✓ | `session.py:515`, `App.svelte:2114` |
| **JS8-10** Senden → scharf mit Countdown, Rahmen n/m; Abbrechen jederzeit; Moduswechsel beendet | ✓ | `App.svelte:1355`, `radio_backend.py:1435` |
| **JS8-11** Automatik: Autoreply, Bestätigen vor dem Senden (90 s), Heartbeat-Modus und -Intervall, HB-ACK, Relay/Speichern, INFO-Text, Idle-Watchdog (1–60 min). Das Backend kennt zusätzlich `status`, die Oberfläche bietet es nicht an | ✓ nachgebaut: der Status wird beim Laden abgefragt, die Automatik erscheint sofort. | `lib/Js8Panel.svelte:178`, `js8_automation.py:30` |
| **JS8-12** Automatik: „Heartbeat jetzt“, Warteschlange anzeigen/leeren, Zähler je Stunde und Obergrenze, nächster Heartbeat | ✓ | `lib/Js8Panel.svelte:200`, `lib/Js8Panel.svelte:202` |
| **JS8-13** Automatik: Rückfragen Ja/Nein, Antwortvorschläge „Ins Sendefeld“, Ereignisprotokoll | ✓ | `lib/Js8Panel.svelte:209`, `App.svelte:1368` |
| **JS8-14** Automatik: Meldungen bei Rückfrage, Watchdog und Nicht-Gesendet | ✓ | `App.svelte:672` |
| **JS8-15** Automatik: immer aus nach Start; aus ohne Browser, bei NOTAUS/unreaktivem Browser und nach Idle-Zeit | ✓ | `js8_automation.py:138`, `js8_automation.py:132` |
| **JS8-16** Inbox: Liste (an mich / gespeichert / abgeholt), Ungelesen-Zähler, Löschen; auf Platte gespeichert | ✓ | `lib/Js8Panel.svelte:126`, `js8_automation.py:46` |

## JTTY

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **JTY-01** Nur wählbar, wenn installiert | ✓ | `radio_backend.py:413` |
| **JTY-02** RX: Audiofrequenz und Toleranz; Treffpunkt-Frequenzen als Auswahl | ✓ | `App.svelte:1612`, `App.svelte:1605` |
| **JTY-03** RX: mitwachsende Zeilen mit UTC, Hz, SNR, Status; Warnung bei Audioverlust/Fehler; „Leeren“; Liste bleibt beim Neuladen | ✓ | `lib/JttyPanel.svelte:39`, `session.py:381` |
| **JTY-04** TX: Text (80), Audio-Hz, Treffpunkt, Driftausgleich | ✓ | `App.svelte:1919`, `App.svelte:1924` |
| **JTY-05** TX: Vorschau (normalisierter Text, Rahmen, Dauer, Ersatzzeichen, Problem) | ✓ | `App.svelte:1073`, `session.py:136` |
| **JTY-06** Gesendete Nachricht erscheint in der Liste | ✓ | `radio_backend.py:1581` |

## APRS

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **APR-01** RX: Start auf 144,800 MHz (änderbar), Ton wie FM; nur Funk, kein APRS-IS | ✓ | `README.md:245`, `lib/trafficViews.ts:59` |
| **APR-02** Stationstabelle (Rufzeichen, Symbol, Art, Höhe, kt, Kurs, km, Peilung, Via, Kommentar/Wetter, Alter, Pakete) | ✓ | `lib/trafficViews.ts:56` |
| **APR-03** Nachrichtenliste mit eigenen markiert und Bestätigungsstatus | ✓ | `lib/AprsMessages.svelte:28` |
| **APR-04** TX: Positionsbake (Symbol, Kommentar) oder Nachricht (An, Text); Pfad wählbar | ✓ | `App.svelte:1871`, `App.svelte:1878` |
| **APR-05** Taste „144,800 MHz“ | ✓ | `App.svelte:1903` |
| **APR-06** Hinweis, wenn die letzte Sendung keine 30 s zurückliegt (gesendet wird trotzdem) | ✓ | `radio_backend.py:1590` |
| **APR-07** Automatisch bestätigen: nur auf Wunsch, nie gespeichert, aus ohne Browser und bei NOTAUS, nur auf der Empfangsfrequenz, mit 30-s-Abstand, Ergebnis angezeigt | ✓ nachgebaut: der Schalter zeigt nach dem Neuladen den Stand des Servers; beim zweiten Empfänger ist er gesperrt. | `lib/AprsMessages.svelte:24`, `radio_backend.py:1251` |
| **APR-08** „Leeren“; Liste bleibt beim Neuladen | ✓ | `App.svelte:1136`, `session.py:380` |

## Verkehrskarte und Tabelle (ADS-L, ADS-B, APRS, MeshCore)

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **MAP-01** Leaflet-Karte mit OpenStreetMap-Kacheln; eigene Kachel-URL oder `none` (`WEB_TRX_MAP_TILE_URL`) | ✓ | `lib/TrafficMap.svelte:22`, `radio_backend.py:403` |
| **MAP-02** Eigene Station und Entfernungsringe aus dem Locator | ✓ | `lib/TrafficMap.svelte:100` |
| **MAP-03** Marker mit Richtungspfeil, Beschriftung, Spur; Notfall rot; blass nach 60 s, weg nach 5 min | ✓ | `lib/TrafficMap.svelte:47`, `lib/TrafficMap.svelte:24` |
| **MAP-04** Auswahl zwischen Karte und Tabelle gekoppelt; Einträge ohne Position nur in der Tabelle | ✓ | `lib/TrafficPanel.svelte:72` |
| **MAP-05** „Alle zeigen“ (Karte springt nie von selbst nach dem ersten Mal) | ✓ | `lib/TrafficMap.svelte:125` |
| **MAP-06** Vollbild an/aus (Escape beendet es) | ✓ nachgebaut: Escape im Vollbild löst keinen NOTAUS mehr aus, solange nichts sendet oder scharf ist. | `lib/TrafficPanel.svelte:29`, `lib/TrafficPanel.svelte:34` |
| **MAP-07** „Leeren“, Kopfzeile mit Zählern und Hinweis „nicht zur Navigation“ | ✓ nachgebaut: Frequenz und Zähler wieder in der Kopfzeile. | `lib/TrafficPanel.svelte:56`, `lib/TrafficPanel.svelte:52` |

## ADS-L und ADS-B

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **AIR-01** ADS-L: 868,2/868,4 MHz, stimmt selbst auf 868,85 MHz ab, kein Ton, kein Senden | ✓ | `README.md:297` |
| **AIR-02** ADS-L-Tabelle (Adresse, Kategorie, Höhe m Ellipsoid, km/h, m/s, Kurs, km, Peilung, Alter, Pakete) | ✓ | `lib/trafficViews.ts:34` |
| **AIR-03** ADS-B: 1090 MHz, Tabelle (ICAO, Rufzeichen, Höhe ft, kt, ft/min, Kurs, km, Peilung, Status/Squawk, Alter, Nachrichten) | ✓ | `lib/trafficViews.ts:94` |
| **AIR-04** ADS-B-Zähler: Nachrichten, korrigiert, CRC-Fehler; Updates gebündelt einmal je Sekunde | ✓ nachgebaut: Zähler in der Kopfzeile der Karte. | `App.svelte:1180`, `README.md:295` |
| **AIR-05** RTL-SDR mit unveränderter Verstärkung läuft in diesen Modi mit 40 dB | ✓ | `radio_backend.py:119` |
| **AIR-06** Listen überstehen das Neuladen der Seite; „Leeren“ | ✓ | `session.py:378`, `session.py:379` |

## MeshCore

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **MSH-01** RX/TX-Preset wählbar, Frequenz folgt dem Preset | ✓ | `App.svelte:1495`, `App.svelte:1806` |
| **MSH-02** Node-Tabelle (Name, Rolle, Schlüssel, km, Peilung, Via, Alter, Pakete) und Karte | ✓ | `lib/trafficViews.ts:77` |
| **MSH-03** Nachrichtenliste; nicht prüfbare Pakete ausgeblendet, per Schalter sichtbar | ✓ | `lib/MeshcoreMessages.svelte:41` |
| **MSH-04** Kanäle anlegen/löschen; Schlüssel bleibt auf dem Server (Datei 0600), nie zurück an den Browser | ✓ | `lib/MeshcoreMessages.svelte:50`, `radio_backend.py:1138` |
| **MSH-05** Direktnachrichten entschlüsseln (Schalter, Standard aus); eigener öffentlicher Schlüssel angezeigt | ✓ | `lib/MeshcoreMessages.svelte:38`, `lib/MeshcoreMessages.svelte:58` |
| **MSH-06** TX: Advert (Rolle, Position optional), Kanaltext, Direktnachricht (gehörte Node oder Schlüssel); Route Direct/Flood; Name | ✓ | `App.svelte:1812`, `App.svelte:1820`, `App.svelte:1849` |
| **MSH-07** Duty-Cycle 10 % geprüft und angezeigt; Text im Amateurband abgewiesen | ✓ | `App.svelte:136`, `radio_backend.py:1552`, `radio_backend.py:1573` |
| **MSH-08** „Leeren“; Liste bleibt beim Neuladen | ✓ | `App.svelte:1062`, `session.py:382` |

## Sicherheit

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **SEC-01** NOTAUS: sofort, wartet auf nichts, Sender in sicheren Zustand, bricht Serien und Automatiken ab | ✓ | `App.svelte:1423`, `radio_backend.py:700` |
| **SEC-02** Herzschlag: 5 s ohne Antwort vom Browser beenden jede Aussendung (auch Serien), Verbindung wird geschlossen, Meldung | ✓ | `session.py:291`, `lib/ws.ts:80`, `App.svelte:666` |
| **SEC-03** Audio-Watchdog: 1,5 s ohne Mikrofon-Daten enttastet | ✓ | `radio_backend.py:227` |
| **SEC-04** Sendezeitbegrenzung 180 s (`WEB_TRX_TX_TIMEOUT_S`) | ✓ | `radio_backend.py:228` |
| **SEC-05** Letzter Browser weg: Aussendung sofort beendet, nach 10 s Geräte getrennt (`WEB_TRX_NO_OPERATOR_S`); nach Serverstart 60 s Frist | ✓ | `session.py:332`, `session.py:36` |
| **SEC-06** Beim Server-Ende Sender in sicheren Zustand | ✓ | `radio_backend.py:755`, `scripts/stop.sh` |
| **SEC-07** `/health` nennt offene Geräte nur lokalen Anfragen (Schutz gegen Doppelbelegung durch die Apps) | ✓ | `server.py:122` |

## Betrieb, Installation, Integration

| Funktion | in 2.0 erledigt | Fundstelle |
|---|---|---|
| **OPS-01** Ein Prozess liefert API, WebSocket und gebautes Frontend auf Port 8321; `WEB_TRX_HOST`/`PORT` | ✓ | `server.py:168`, `scripts/start.sh:11` |
| **OPS-02** HTTPS mit selbst erzeugtem Zertifikat; `WEB_TRX_TLS=false` | ✓ | `scripts/start.sh:12` |
| **OPS-03** Passwort wird beim ersten Start erzeugt und gespeichert | ✓ | `scripts/start.sh:9` |
| **OPS-04** Start/Stop/Restart/Status/Open/Log (`web-trx …`), Frontend-Build bei Bedarf, `--build` | ✓ | `README.md:195`, `scripts/start.sh:129` |
| **OPS-05** PID-Datei und Start-Sperre; Stop mit Safe-State, Exit-Codes | ✓ | `scripts/start.sh:44`, `scripts/status.sh` |
| **OPS-06** systemd-Dienst ohne Anmeldung einrichten/entfernen (ALSA-Gerät `null`, damit Verbinden ohne Tonsystem geht) | ✓ | `scripts/install-service.sh`, `scripts/uninstall-service.sh` |
| **OPS-07** Installation `./install.sh web-trx` (venv mit Systempaketen, Frontend-Build, Starter) | ✓ | `install.sh` |
| **OPS-08** Debian-Paket: Starter `web-trx` (inkl. `service enable\|disable`), Unit-Vorlage, vorgebautes Frontend, Daten unter XDG | ✓ | `packaging/debian/extra/web-trx.sh:12`, `packaging/debian/extra/web-trx@.service:22`, `packaging/debian/rules:4` |
| **OPS-09** Zeile „Web-TRX“ in TX- und RX-App (Start/Stop/Open, Gerätekonflikt-Warnung), `PLUTO_WEBTRX_CONTROL=off` | ✓ | `pluto_tx/webtrx_control.py:122`, `pluto_tx/gui.py:266` |
| **OPS-10** Simulator-Backend ohne Hardware (`WEB_TRX_BACKEND=sim`) | ✓ | `scripts/start.sh:15` |
| **OPS-11** Einstellbare Pfade: TX-Log, Settings, Sessions, Run-Verzeichnis, env-Datei, pluto-tx-Pfad | ✓ | `scripts/start.sh:17`, `README.md:96` |
| **OPS-12** Weitere Schalter: `WEB_TRX_COOKIE_SECURE`, `WEB_TRX_CLIENT_TIMEOUT_S`, `WEB_TRX_HB_INTERVAL_S` | ✓ | `server.py:94`, `docs/BROWSER_AUDIO.md:49`, `docs/BROWSER_AUDIO.md:51` |
