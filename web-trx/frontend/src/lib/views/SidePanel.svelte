<!-- The view the rail (or the phone's tabs) chose. -->
<script lang="ts">
  import { prefs, type View } from "../state/prefs.svelte";
  import VoicePanel from "./VoicePanel.svelte";
  import TextPanel from "./TextPanel.svelte";
  import SlotsPanel from "./SlotsPanel.svelte";
  import MapPanel from "./MapPanel.svelte";
  import RecordingsPanel from "./RecordingsPanel.svelte";
  import LogPanel from "./LogPanel.svelte";
  import DevicesPanel from "./DevicesPanel.svelte";
  import SettingsPanel from "./SettingsPanel.svelte";

  let { view = prefs.view }: { view?: View } = $props();
  const panels = { voice: VoicePanel, text: TextPanel, slots: SlotsPanel, map: MapPanel, rec: RecordingsPanel,
    log: LogPanel, devices: DevicesPanel, settings: SettingsPanel };
  let Panel = $derived(panels[view] ?? VoicePanel);
</script>

<div class="side-panel">
  <Panel />
</div>

<style>
  .side-panel {
    display: flex;
    flex-direction: column;
    gap: 14px;
    padding: 14px 16px 20px;
  }
</style>
