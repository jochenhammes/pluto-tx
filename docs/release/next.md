## Digitale Sprache: DMR, D-STAR, C4FM, experimentell (Entwurf für die nächsten Release-Notes)

- **DMR im Direktmodus:** Empfangen und senden mit Sprache, geprüft mit einem OpenGD77-Funkgerät an Pluto und HackRF. Kein Relaisbetrieb.
- **D-STAR und C4FM (System Fusion, DN):** Empfangen und senden mit Sprache und Rufzeichen. Geprüft mit synthetischen Signalen, Aufnahmen und dsd-neo; D-STAR auch über Funk zwischen Pluto und HackRF, C4FM noch nicht. **Keins von beiden mit passenden Funkgeräten.**
- **Erkennung der Betriebsart:** Passt das Signal nicht zur gewählten Art (DMR, D-STAR, C4FM, M17), bieten Web-TRX und `pluto-advanced-rx` das Umschalten an.
- In `pluto-tx`, `pluto-advanced-rx`, `pluto-cli` und Web-TRX.
- **Installation nur aus dem Checkout** mit `./install.sh digital` (`dmr` geht weiter), nicht in `--all` und nicht im `.deb` (GPL-3.0-only, AMBE-Patente). Wer `dmr` schon installiert hatte: einmal `./install.sh digital`.

## ESP32-S3 (13 cm): mehr Betriebsarten (Entwurf für die nächsten Release-Notes)

- **Neu wählbar:** SSB, LSB, RTTY, PSK31, FreeDV, RADE und POCSAG, in den Desktop-Apps, `pluto-cli` und Web-TRX.
- **Keine Leistungsgrenze mehr:** Regler und `--power` reichen von −17,9 bis 0 dB, der Startwert ist damit 0 dB statt bisher −12 dB.
- **Empfänger mit AFC nötig** (außer bei POCSAG): Der Träger schwankt während der Sendung um einige hundert Hz; bei SSB/LSB muss man eventuell nachstimmen. RTTY liest `pluto-cli` live bisher nur mit Fehlern.
- Das Board braucht für die neuen I/Q-Betriebsarten sein Wärmemodell und seinen I/Q-Abgleich (siehe README).

## Behoben (Entwurf)

- **RADE mit „Send EOO tail on unkey“:** Das Loslassen der PTT brach mit einem Fehler ab, und der Sender konnte getastet bleiben. Auch erneutes Tasten während des Schlusssignals ließ den nächsten Durchgang stumm.
- **E-STOP und Beenden** schalten den Sender jetzt auch dann ab, wenn beim Entkeyen ein Fehler auftritt.
- **HackRF-Empfang mit Aussetzern:** Der Treiber wiederholte alte Datenblöcke, und der Gleichanteil störte schmale Signale; der HackRF wird jetzt neben dem Kanal abgestimmt.
- **Pluto-Empfang über das Netzwerk verlor still Daten:** Der RX-Puffer steht jetzt auf 262144.
- **HackRF-Senden aus einer Datei** hatte kurze Lücken; Moduswechsel sowie FT8- und JS8-Start warteten bis zu 2,6 s.
- **FT8:** Eine zu spät beginnende Aussendung wird nicht mehr gesendet.
- **Empfang:** PSK31 bei üblichem Pegel, RTTY mit AFC, RADE Auto Fine-Tune (neu auch `pluto-cli rx rade --auto-fine-tune`) und File Broadcast am RTL-SDR.
- **Wasserfall:** Der Zoom bleibt auf dem Kanal.
