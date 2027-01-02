# Web-TRX 2.0: Messwerte zu Stufe 0

Gemessen am 2027-01-01 auf dem Funkrechner (8 Kerne), Pluto+ über Ethernet, HackRF an USB, RTL-SDR über
`rtl_tcp` an einem zweiten Rechner im WLAN. Gesendet wurde über die Luft auf 433,450 MHz mit kleiner
Leistung (Pluto 30 dB Dämpfung, HackRF VGA 10 dB ohne Verstärker). Browser war ein Headless-Chromium auf
demselben Rechner, Netzanteile eines Heimnetzes sind also **nicht** enthalten.

## Ziel und Messwert

| Größe | Ziel | Gemessen | Erfüllt |
|---|---|---|---|
| Sichtbare Reaktion auf einen Klick | unter 50 ms | 3–17 ms bis zum nächsten Bild | ja |
| PTT bis aufgetastet, Pluto oder HackRF | unter 100 ms | 9–85 ms, meist 21 ms | ja |
| PTT bis aufgetastet, ein HackRF für beides | unter 100 ms | 290–370 ms (Gerätewechsel, E7) | nein |
| Empfangsweg, HackRF als Empfänger, plus Wiedergabepuffer | unter 250 ms | 16–62 ms + 20–40 ms | ja |
| Empfangsweg, Pluto als Empfänger, plus Wiedergabepuffer | unter 250 ms | 135–410 ms (Mitte 250) + 20–40 ms | **nein** |
| Empfangsweg, RTL-SDR über `rtl_tcp` im WLAN | – | rund 2 s | Netz, siehe unten |
| Mikrofon bis empfangener Ton, Pluto sendet, HackRF hört | – | 250–280 ms | |
| Mikrofon bis empfangener Ton, HackRF sendet, Pluto hört | – | 550–650 ms | |
| Nutzdaten je Empfänger, „Voll“ | rund 250 kbit/s | Wasserfall 210 + Ton 22–50 | ja |
| Nutzdaten je Empfänger, „Sparsam“ | rund 60 kbit/s | Wasserfall 36 + Ton höchstens 24 (Vorgabe) | ja |
| Nutzdaten je Empfänger, „Minimal“ | rund 15 kbit/s | Ton höchstens 12 (Vorgabe), kein Wasserfall | ja |
| Ereignisse (Pegel, Status), je Browser | – | rund 5 kbit/s | |
| Wasserfall in „Voll“ | 25 Zeilen/s | 22–28 Zeilen/s | ja |

Rückfall ohne WebRTC (PCM über WebSocket): 256 kbit/s Ton je Empfänger, in „Minimal“ 128 kbit/s.

Wie gemessen: Datenraten und Zeilen am WebSocket mit einem Testclient, Opus mit `getStats()` im Browser
(nur in „Voll“). Der Empfangsweg ist die Zeit vom Loslassen der PTT (Träger sofort weg) bis das Rauschen
wieder im empfangenen Ton liegt; er enthält das Abschalten des Senders und ist damit eine Obergrenze.

## Dauerlauf mit zwei Empfängern (Plan Stufe 3)

Eine Stunde am 2027-01-01/02: Pluto als RX 1 und TX, HackRF als RX 2 mit 2 MS/s, beide in USB auf
433,450 MHz, sechs RTTY-Durchgänge über den Pluto. Gemessen ist der angekommene Ton je Minute.

| | RX 1 (Pluto) | RX 2 (HackRF) |
|---|---|---|
| Angekommener Ton über die Stunde | 99,48 % | 100,00 % |
| Schlechteste Minute | 96,6 % | 99,9 % |
| Minuten unter 99 % | 11 von 60 | 0 |
| Längste Pause zwischen zwei Tonpaketen | 173 ms | 182 ms |

Keine Fehler, keine Abstürze; Arbeitsspeicher 897 → 955 MB, Zuwachs vor allem bei den Durchgängen.
**Das Kriterium „ohne Sample-Verlust“ ist für den Pluto nicht erfüllt.**

- Der Verlust entsteht an der Quelle (der Pluto liefert die Werte nicht), nicht auf dem Weg zum Browser.
- Mit dem HackRF bei 4 MS/s als RX 2 fehlten dem Pluto 5–8 %. Web-TRX startet den HackRF deshalb mit 2 MS/s.
- Ohne Wirkung oder schlechter: RADE-Dekoder und Datei-Broadcast stilllegen (mehr Verlust), größerer
  Ausgangspuffer der Quelle, niedrigere Priorität für RX 2. Der größere libiio-Puffer (524 288) halbiert
  den Verlust ungefähr, kostet aber 0,1 s Verzögerung.
- Bei 2 MS/s hatte der HackRF nur 15 Wasserfall-Zeilen je Sekunde (eine je Datenblock). Behoben, jetzt 25;
  der Dauerlauf oben lief noch ohne diese Korrektur.

## Rechenlast

Prozent eines Kerns, 8 Kerne vorhanden.

| Aufbau | Rig 1 (RX 1 + TX) | Rig 2 (RX 2, RTL-SDR) | Server |
|---|---|---|---|
| HackRF RX 1, RTL RX 2, Pluto TX, Empfang | 270 | 60 | 3 |
| dasselbe, sendend | 340 | 80 | 5 |
| Pluto RX 1 + TX, RTL RX 2, Empfang | 320 | 65 | 4 |
| dasselbe, sendend | 320 | 40 | 4 |

Ohne verbundene Geräte rund 1 % je Prozess. Rig 1 belegt also drei bis vier Kerne, auch ohne zu senden.
Für einen kleineren Rechner (Raspberry Pi) ist das zu viel; der TX-Flowgraph und die Pluto-Abtastrate sind
dieselben wie in den Qt-Apps.

## Was dabei gefunden und behoben wurde

- **Ton kam Sekunden zu spät.** Der Browser holte den WebRTC-Ton erst ab, nachdem er per Klick gestartet
  war, hatte bis dahin 2–3 s angesammelt und blieb bei rauschigem Empfang so weit zurück. Eine stumme
  Wiedergabe nimmt den Ton jetzt ab der ersten Sekunde ab: Puffer 20–40 ms.
- **Wasserfall nur rund 10 Zeilen/s.** Die FFT rechnete mit 15 Hz; Web-TRX verlangt jetzt 40 Hz und dünnt
  je Datenstufe aus.

## Offen und Risiken

- **Pluto als Empfänger ist träger als der HackRF.** Der libiio-Puffer ist mit 262 144 Werten (105 ms je
  Block) absichtlich groß: mit 32 768 gingen bei DMR in 4 von 4 Empfängen Werte verloren
  (`pluto_advanced_rx/config.py`). Eine Zwischengröße ist nicht gemessen.
- **`rtl_tcp` im WLAN** staut: 2,4 MS/s sind 38 Mbit/s. Mit 1,024 MS/s läuft der Strom durch, hängt aber
  rund 2 s nach. Am Kabel nicht gemessen.
- **DMR am Pluto, HackRF als Sender daneben:** einzelne Rufe kamen zweigeteilt an, der RTL-SDR hörte
  dieselbe Aussendung durchgehend. Ursache nicht untersucht.
- **Pluto mit zwei Empfängern:** rund 0,5 % Sample-Verlust, siehe Dauerlauf. Abhilfe wäre, im Empfänger nur
  die Zweige der gewählten Betriebsart zu bauen (Änderung in `pluto_advanced_rx`, betrifft die Qt-App).
- Nicht gemessen: Verlust und Laufzeit mit `tc netem`, Gegenprobe der Datenraten mit `tcpdump`, das alte
  Web-TRX als Vergleich, VPN.
- **iPad und iPhone** (Mikrofon, Sperrbildschirm, Unterbrechungen) brauchen den Betreiber.
