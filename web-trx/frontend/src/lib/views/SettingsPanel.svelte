<!-- Language, data level, station data, log out. -->
<script lang="ts">
  import { app } from "../state/app.svelte";
  import { prefs, type PrefLevel } from "../state/prefs.svelte";
  import { LANGS, lang, t, fmt } from "../i18n";

  const levels: PrefLevel[] = ["auto", "full", "eco", "min"];
</script>

<div class="section">
  <h2>{$t("view.settings")}</h2>
  <h3>{$t("settings.language")}</h3>
  <div class="chips">
    {#each LANGS as [code, name]}
      <button class="chip" class:on={$lang === code} onclick={() => lang.set(code)}>{name}</button>
    {/each}
  </div>
  <span class="dim small">{$t("settings.language_hint")}</span>
</div>

<div class="section">
  <h3>{$t("tx.ptt_mode")}</h3>
  <div class="chips">
    {#each ["hold", "toggle"] as const as mode}
      <button class="chip" class:on={prefs.pttMode === mode} onclick={() => { app.pttUp(); prefs.pttMode = mode; }}>{$t(`tx.ptt_mode_${mode}`)}</button>
    {/each}
  </div>
</div>

<div class="section">
  <h3>{$t("settings.level")}</h3>
  <div class="chips">
    {#each levels as l}
      <button class="chip" class:on={prefs.level === l} onclick={() => { prefs.level = l; app.applyLevel(); }}>{$t(`settings.level_${l}`)}</button>
    {/each}
  </div>
  <span class="dim small">{$t(`settings.level_hint_${prefs.level}`)}</span>
  <span class="dim mono small">
    {$t("settings.link", { ping: app.rttMs === null ? "—" : `${app.rttMs} ms`, level: $t(`settings.level_${app.level}`), rate: app.kbitS === null ? "—" : $fmt.num(app.kbitS, 0) })}
  </span>
</div>

<div class="section">
  <h3>{$t("settings.station")}</h3>
  <div class="row">
    <div class="field"><label for="call">{$t("settings.call")}</label>
      <input id="call" type="text" bind:value={app.stationEdit.call} onchange={() => app.saveStation()} disabled={!app.ready} /></div>
    <div class="field"><label for="loc">{$t("settings.locator")}</label>
      <input id="loc" type="text" bind:value={app.stationEdit.locator} onchange={() => app.saveStation()} disabled={!app.ready} /></div>
  </div>
  <span class="dim small">{$t("settings.station_hint")}</span>
</div>

<div class="section">
  <span class="dim small">{$t("settings.server", { backend: app.backend })}</span>
  <a class="dim small" href="/ca.crt">{$t("settings.ca_cert")}</a>
  <button onclick={() => app.logout()}>{$t("settings.logout")}</button>
</div>

<style>
  .small {
    font-size: 0.76rem;
  }
</style>
