# Stationskarte ohne Netz

Konzept Abschnitt 9. SVG, keine Kacheln, kein Kartendienst, keine Laufzeit-Abhängigkeit.

## Einbinden

```svelte
<script lang="ts">
  import StationMap from "./lib/map/StationMap.svelte";
</script>

<div style="height: 260px">
  <StationMap own={{ lat: 53.5, lon: 9 }} {stations} {selectedId} onSelect={(id) => (selectedId = id)}
    locale="de" {knownLocators} labels={{ map: "Stationskarte", zoomIn: "Vergrößern", zoomOut: "Verkleinern",
    fit: "Alle zeigen", unplaced: "ohne Position" }} />
</div>
```

- Die Karte füllt ihr Elternelement (mindestens 180 px hoch).
- `stations`: `{ id, label, call?, locator?, lat?, lon?, kind?: "normal" | "calling" | "selected" }`.
  `label` wird angezeigt, `call` und `locator` bestimmen die Position.
- `knownLocators` (optional, z. B. aus dem Log): `callKey(call) -> Locator`. Was die Karte selbst sieht,
  merkt sie sich, solange sie eingehängt ist.
- Texte kommen von außen (Übersetzung); ohne `labels` sind sie englisch. Ländernamen liefert
  `Intl.DisplayNames` in `locale`.
- Farben: `--map-sea`, `--map-land`, `--map-border`, `--map-own`, `--map-normal`, `--map-calling`,
  `--map-selected`, `--map-text`; ohne diese gelten die Werte aus `theme.css`.
- Bedienen: ziehen, Mausrad oder zwei Finger, Knöpfe. `⤢` folgt wieder allen Stationen.

## Position

Gesendete Position > Locator > zuletzt bekannter Locator desselben Rufzeichens > Land aus dem Präfix
(gestrichelter Kreis) > nicht auf der Karte (wird unten gezählt). `RR73` gilt nicht als Locator.
`/MM` und `/AM` bekommen kein Land.

## Kartendaten (`world.json`)

Natural Earth 1:50m, **gemeinfrei** (<https://www.naturalearthdata.com/about/terms-of-use/>), ohne
Antarktis, vereinfacht auf rund 6 km, kleine Inseln entfallen; etwa 140 kB (komprimiert 52 kB).
Erzeugt von `make-map-data.mjs` aus dem TopoJSON des npm-Pakets `world-atlas` 2.0.2 (Michael Bostock,
ISC), das Natural Earth nur ins andere Format bringt. Der Aufruf steht im Skript.

## Präfix-Tabelle (`prefixes.ts`)

Von Hand zusammengestellt aus der ITU-Zuteilung der Rufzeichenreihen (Radio Regulations, Anhang 42):
Tatsachenangaben, keine übernommene Datei. Die Punkte je Land sind grob gewählt. Bewusst **nicht**
verwendet: `cty.dat` von AD1C, weil sich dafür keine Lizenz finden ließ.

Grenzen: Die Tabelle ist aus dem Gedächtnis des Verfassers erstellt und nicht maschinell gegen die
ITU-Liste geprüft; seltene Reihen können fehlen oder falsch sein. Ein Land ist ein Punkt, nur weit
entfernte Teile (z. B. Kanaren, Alaska, Sibirien) haben eigene. Das Ergebnis ist eine Schätzung und
wird in der Karte auch so dargestellt.

## Tests

`node --test tests/map.test.mjs`
