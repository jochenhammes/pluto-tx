<!-- The line icons of the rail and the buttons (own drawings, 24x24). -->
<script lang="ts">
  let { name, size = 20 }: { name: string; size?: number } = $props();
  const paths: Record<string, string> = {
    voice: "M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3Z M5 11a7 7 0 0 0 14 0 M12 18v3",
    text: "M4 5h16v11H9l-5 4V5Z M8 9h8 M8 12h5",
    slots: "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18Z M12 7v5l4 2",
    map: "M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2V6Z M9 4v14 M15 6v14",
    rec: "M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16Z M12 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6Z",
    log: "M5 7h14 M5 12h14 M5 17h10",
    devices: "M4 9h16v9H4Z M8 9V5 M16 9V5 M8 13h2 M14 13h2",
    settings: "M12 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6Z M12 2v3 M12 19v3 M2 12h3 M19 12h3 M5 5l2 2 M17 17l2 2 M19 5l-2 2 M7 17l-2 2",
    speaker: "M4 9h4l5-4v14l-5-4H4Z M16 9a4 4 0 0 1 0 6 M18.5 6.5a8 8 0 0 1 0 11",
    muted: "M4 9h4l5-4v14l-5-4H4Z M16 9l5 6 M21 9l-5 6",
    close: "M6 6l12 12 M18 6L6 18",
    panel: "M4 5h16v14H4Z M14 5v14",
    play: "M8 5l11 7-11 7Z",
    download: "M12 4v11 M7 11l5 5 5-5 M5 20h14",
    trash: "M5 7h14 M10 7V4h4v3 M7 7l1 13h8l1-13",
  };
</script>

<svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" stroke-width="1.7"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d={paths[name] ?? ""} />
</svg>
