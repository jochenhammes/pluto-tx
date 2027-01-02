<!-- The map of the stations heard in FT8, with translated labels. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { t, lang } from "../i18n";
  import StationMap from "../map/StationMap.svelte";
  import { knownLocators, heardList, stationsOf } from "../state/ft8";
  import { stationLocator } from "../map/resolve";

  let rx = $derived(app.active);
  let stations = $derived(stationsOf(heardList(rx.ft8Slots, app.station.call)));
  let own = $derived.by(() => {
    const p = stationLocator(app.station.locator);
    return p ? { lat: p[0], lon: p[1] } : null;
  });
</script>

<StationMap {own} {stations} knownLocators={knownLocators(rx.ft8Slots)} selectedId={app.selectedStation}
  onSelect={(id) => (app.selectedStation = id)} locale={$lang}
  labels={{ map: $t("map.title"), zoomIn: $t("map.zoom_in"), zoomOut: $t("map.zoom_out"), fit: $t("map.fit"), unplaced: $t("map.unplaced") }} />
