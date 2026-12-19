<!--
  Inline 16px stroke icons. <Icon name="map" /> ; size / stroke via props.
  Icons inherit `currentColor`. Add new ones to PATHS (24x24 viewBox, 1.6 stroke).
-->
<script lang="ts" module>
  export const PATHS = {
    overview: 'M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z',
    map: 'M9 4 3 6.5v13L9 17l6 2.5 6-2.5v-13L15 6.5 9 4zM9 4v13M15 6.5v13',
    logs: 'M5 3v18M5 7h2M5 11h1M5 15h3M12 3v18M12 6c3 1 1 3 4 4s0 4 3 5M19 3v18',
    statistics: 'M4 20h16M6 20v-6M10 20V8M14 20v-9M18 20v-4',
    spatial: 'M3 19c2-9 6-13 9-13s4 4 9 4M3 19h18M3 19V5M7 13.5l.01 0M11 9l.01 0M15 9.5l.01 0',
    view3d: 'M12 3 4 7.5v9L12 21l8-4.5v-9L12 3zM4 7.5 12 12l8-4.5M12 12v9',
    gridqc: 'M4 4h16v16H4zM4 9.33h16M4 14.66h16M9.33 4v16M14.66 4v16',
    modeling: 'M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1M15 4v4M9 10v4M17 16v4',
    simready: 'M12 3s6 6.6 6 11a6 6 0 0 1-12 0c0-4.4 6-11 6-11zM9 15a3 3 0 0 0 3 3',
    play: 'M7 5v14l11-7z',
    pause: 'M7 5h3.5v14H7zM13.5 5H17v14h-3.5z',
    stepBack: 'M6 5v14M19 5 9 12l10 7z',
    stepFwd: 'M18 5v14M5 5l10 7-10 7z',
    series: 'M3 20h18M3 16l4-6 4 3 4-7 6 5',
    wells: 'M6 3v18M12 3v12M18 3v8M4 21h4M10 15h4M16 11h4',
    section: 'M3 7h18M3 7v12h18V7M3 11c4 1 6-2 9-1s5 3 9 1M3 15c4 1 6-1 9 0s5 2 9 0',
    compare: 'M8 4v16M16 4v16M4 8l4-4 4 4M12 16l4 4 4-4',
    scenarios: 'M4 18c3 0 4-6 7-6s3 3 5 3 3-9 4-9M4 21h16',
    lock: 'M7 11V8a5 5 0 0 1 10 0v3M5 11h14v9H5z',
    unlock: 'M7 11V8a5 5 0 0 1 9.5-2M5 11h14v9H5z',
    chevronDown: 'M6 9l6 6 6-6',
    chevronRight: 'M9 6l6 6-6 6',
    check: 'M5 12.5l4.5 4.5L19 7.5',
    x: 'M6 6l12 12M18 6 6 18',
    plus: 'M12 5v14M5 12h14',
    minus: 'M5 12h14',
    search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4',
    sun: 'M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4',
    moon: 'M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z',
    monitor: 'M3 5h18v11H3zM8 20h8M12 16v4',
    folder: 'M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2.5h8.5A1.5 1.5 0 0 1 21 9v9.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z',
    file: 'M14 3H6.5A1.5 1.5 0 0 0 5 4.5v15A1.5 1.5 0 0 0 6.5 21h11a1.5 1.5 0 0 0 1.5-1.5V8zM14 3v5h5',
    download: 'M12 4v11M7 10.5l5 5 5-5M5 20h14',
    table: 'M4 5h16v14H4zM4 10h16M4 14.5h16M10 10v9',
    chart: 'M4 20h16M7 16l4-5 3 3 5-7',
    warning: 'M12 4 2.5 20h19L12 4zM12 10v4.5M12 17.2v.3',
    info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5.5M12 7.8v.2',
    error: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9 9l6 6M15 9l-6 6',
    filter: 'M4 5h16l-6 7.5V19l-4 1.5v-8z',
    refresh: 'M20 11a8 8 0 0 0-14.6-4.5M4 4v3h3M4 13a8 8 0 0 0 14.6 4.5M20 20v-3h-3',
    well: 'M12 3v18M8 3h8M9.5 9.5c1 1.2 4 1.2 5 0M9.5 14.5c1 1.2 4 1.2 5 0',
    layers: 'M12 4 3 8.5l9 4.5 9-4.5L12 4zM3 12.5l9 4.5 9-4.5M3 16.5 12 21l9-4.5',
    external: 'M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5',
    lasso: 'M12 4.5c4.7 0 8.5 2.2 8.5 5s-3.8 5-8.5 5-8.5-2.2-8.5-5 3.8-5 8.5-5zM7.5 13.8c-1.500.4-2.5 1.3-2.5 2.4 0 1.200 1 2 2.200 2 .9 0 1.600.8 1.300 2.300',
    // the assistant panel
    assistant: 'M12 3.5l1.6 4.3 4.4 1.7-4.4 1.7L12 15.5l-1.6-4.3L6 9.5l4.4-1.7zM18.5 15l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8zM5.5 15.5l.6 1.4 1.4.6-1.4.6-.6 1.4-.6-1.4-1.4-.6 1.4-.6z',
    send: 'M12 19V5M6 11l6-6 6 6',
    stop: 'M7 7h10v10H7z',
    settings: 'M4 7h10M18 7h2M4 17h4M12 17h8M16 5v4M10 15v4',
    undo: 'M9 14 4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11',
    eye: 'M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
    pencil: 'M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4',
    expand: 'M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7',
    newChat: 'M12 20H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v6M18 15v6M15 18h6',
    redo: 'M15 14l5-5-5-5M20 9H9.5a5.5 5.5 0 0 0 0 11H13',
    copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
    save: 'M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6',
    trash: 'M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3',
    shrink: 'M4 14h6v6M20 10h-6V4M14 10l7-7M10 14l-7 7',
    text: 'M5 6h14M12 6v13M9 19h6',
    heading: 'M6 5v14M18 5v14M6 12h12',
    image: 'M4 5h16v14H4zM4 16l5-5 4 4 2-2 5 5M15.5 9.5h.01',
    panel: 'M3 4h18v16H3zM3 8h18M7 12h4v5H7zM13 12h4v5h-4z',
    dyntext: 'M4 7h9M4 12h6M4 17h9M15 9l3 3-3 3M19 9l2 3-2 3',
    kpi: 'M4 18h16M6 14l4-4 3 3 5-6M17 7h2v2',
    page: 'M6 3h9l4 4v14H6zM14 3v5h5',
    sparkle: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z',
    palette: 'M12 3a9 9 0 1 0 0 18c1 0 1.5-.8 1.5-1.5 0-1.5-1.5-1.5-1.5-3s1-2 2.5-2H17a4 4 0 0 0 4-4c0-4-4-7.5-9-7.5zM7.5 11.5l.01 0M10 7.5l.01 0M15 7.5l.01 0',
    grip: 'M9 6l.01 0M15 6l.01 0M9 12l.01 0M15 12l.01 0M9 18l.01 0M15 18l.01 0',
    calc: 'M5 3h14v18H5zM8 7h8M8 12h.01M12 12h.01M16 12h.01M8 16h.01M12 16h.01M16 16h.01',
  } as const;
  export type IconName = keyof typeof PATHS;
</script>

<script lang="ts">
  interface Props {
    name: IconName;
    size?: number;
    stroke?: number;
    /** accessible label; omit for decorative icons */
    label?: string;
  }
  let { name, size = 16, stroke = 1.6, label }: Props = $props();
</script>

<svg
  width={size}
  height={size}
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width={stroke}
  stroke-linecap="round"
  stroke-linejoin="round"
  role={label ? 'img' : undefined}
  aria-label={label}
  aria-hidden={label ? undefined : 'true'}
  style="flex: none; display: block"
>
  <path d={PATHS[name]} />
</svg>
