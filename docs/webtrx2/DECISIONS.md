# Web-TRX 2.0: Entscheidungen bei der Umsetzung

Stand 2027-01-01. Ergänzt [`PLAN.md`](PLAN.md) und [`../UX_CONCEPT.md`](../UX_CONCEPT.md); wo etwas
abweicht, gilt diese Datei.

| Nr. | Entscheidung | Grund |
|---|---|---|
| E1 | 2.0 entsteht **in `web-trx/`** und ersetzt die alte Oberfläche dort. Kein `web-trx2/`, Port bleibt 8321. | Der Betreiber will Web-TRX ersetzt haben. So bleiben Befehl, systemd-Dienst, Installer, `.deb` und der Start aus den Qt-Apps gleich. Die alte Fassung steht auf `main`. |
| E2 | Die GNU-Radio-Arbeit läuft in **eigenen Prozessen** (ein „Rig“ je Empfänger). Der Serverprozess lädt kein GNU Radio. | Flowgraphs können weder Steuerung, Audio noch Wasserfall aufhalten; ein zweiter Empfänger ist ein zweites Rig. |
| E3 | Das erste Rig trägt **RX 1 und den Sender zusammen**, jedes weitere Rig nur einen Empfänger. | Pluto-Takt, FT8/JS8-Serien, JS8-Automatik, APRS-Quittung und MeshCore koppeln Senden und Empfangen. Diese Kopplung bleibt unverändert. |
| E4 | Audio per **WebRTC/Opus** (`aiortc`), Steuerung, Texte und Wasserfall per WebSocket. Audio über WebSocket (PCM) bleibt als Rückfall. | `aiortc` 1.18 läuft unter Python 3.14. Der Rückfall deckt Installationen ohne `aiortc` und Netze ohne UDP ab. |
| E5 | Sendefreigabe für diese Umsetzung: vom Betreiber pauschal bis 2027-01-02 08:00 UTC für alle Amateurfunkbänder erteilt. Genutzt werden 70 cm/2 m, kleine Leistung, Rufzeichen DA2JH, nie 144,800 MHz, keine Automatik auf Sendung. | Ersetzt PLAN.md Abschnitt 0 Nr. 1 für diesen Zeitraum. |
| E6 | Die Stufen werden **ohne Zwischenabnahme** durchgearbeitet. | Wunsch des Betreibers: erst bei einem funktionierenden Prototyp wieder einbeziehen. |
| E7 | **Ein HackRF für RX 1 und TX**: Der Empfänger behält ihn bis zur PTT, dann bekommt ihn der Sender und gibt ihn danach zurück (`web_trx/half_duplex.py`). In Ruhe ist der TX-Flowgraph gegen einen Platzhalter gebaut. FT8- und JS8-Serien werden dabei abgelehnt. | UX-Konzept „Relais-Betrieb“. Gemessen: rund 0,3 s bis auf Sendung, 0,35 s bis zum Empfang. Eine Serie müsste zwischen ihren Zeitschlitzen empfangen. |
| E8 | Der Sender folgt nie in Betriebsarten, die nur empfangen (ADS-B, ADS-L, MeshCore, WFM). | Sonst stünde der Sender nach einem Abstecher auf 1090 MHz. |
