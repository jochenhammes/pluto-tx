## ESP32-S3 (13 cm): mehr Betriebsarten (Entwurf für die nächsten Release-Notes)

- **Neu wählbar:** SSB, LSB, RTTY, PSK31, FreeDV, RADE und POCSAG, in den Desktop-Apps, `pluto-cli` und Web-TRX.
- **Keine Leistungsgrenze mehr:** Regler und `--power` reichen von −17,9 bis 0 dB, der Startwert ist damit 0 dB statt bisher −12 dB.
- **Empfänger mit AFC nötig** (außer bei POCSAG): Der Träger schwankt während der Sendung um einige hundert Hz; bei SSB/LSB muss man eventuell nachstimmen. RTTY liest `pluto-cli` live bisher nur mit Fehlern.
- Das Board braucht für die neuen I/Q-Betriebsarten sein Wärmemodell und seinen I/Q-Abgleich (siehe README).

## Behoben (Entwurf)

- **RADE mit „Send EOO tail on unkey“:** Das Loslassen der PTT brach mit einem Fehler ab, und der Sender konnte getastet bleiben. Auch erneutes Tasten während des Schlusssignals ließ den nächsten Durchgang stumm.
- **E-STOP und Beenden** schalten den Sender jetzt auch dann ab, wenn beim Entkeyen ein Fehler auftritt.
