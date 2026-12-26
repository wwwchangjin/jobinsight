<script setup lang="ts">
withDefaults(defineProps<{ name: string; size?: number }>(), { size: 18 })
const paths: Record<string, string> = {
  grid: 'M3 3h7v8H3z M14 3h7v5h-7z M3 15h7v6H3z M14 12h7v9h-7z',
  job: 'M3 7h18v13H3z M8 7V4h8v3 M3 11q9 5 18 0 M12 12v4',
  resume:
    'M13 21H4V3h10l5 5v3 M14 3v6h5 M8 9h2 M8 13h4 M8 17h2 M20 17a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0 M19 20l3 3',
  spark: 'M12 2c0 6 4 10 10 10-6 0-10 4-10 10 0-6-4-10-10-10 6 0 10-4 10-10z M20 2v5 M17.5 4.5h5',
  book: 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5Q17 3 12 6v14',
  graph:
    'M11 5a3 3 0 1 1-6 0 3 3 0 0 1 6 0 M21 11a3 3 0 1 1-6 0 3 3 0 0 1 6 0 M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0 M11 6l4 3 M7 8l-1 7 M9 17l7-4',
  chat: 'M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H10l-6 4v-4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z M7 9h10 M7 13h6',
  chart: 'M3 3v18h18 M8 16v-5 M13 16V5 M18 16V9',
  flask: 'M8 3h8 M10 3v6L3 19q-1 2 2 2h14q3 0 2-2L14 9V3 M7 14h10',
  stack: 'M12 2 2 7l10 5 10-5z M2 12l10 5 10-5 M2 17l10 5 10-5',
  user: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1',
  audit: 'M9 4H4v17h16V4h-5 M9 2h6v5H9z M8 14l3 3 5-6',
  exit: 'M10 4H4v16h6 M9 12h12 M16 7l5 5-5 5',
  menu: 'M3 5h18 M3 12h18 M3 19h18',
  close: 'M6 6l12 12 M18 6 6 18',
  arrow: 'M4 12h16 M14 6l6 6-6 6',
  down: 'M5 9l7 7 7-7',
  back: 'M5 12h15 M11 6l-6 6 6 6',
  right: 'M9 5l7 7-7 7',
  send: 'M21 3 3 10l8 3 3 8z M11 13 21 3',
  upload: 'M12 16V3 M6 9l6-6 6 6 M3 15v6h18v-6',
  download: 'M12 3v13 M6 10l6 6 6-6 M3 16v5h18v-5',
  external: 'M14 3h7v7 M21 3 10 14 M10 5H4v15h15v-6',
  plus: 'M5 12h14 M12 5v14',
  check: 'm4 12 5 5 11-11',
  protect: 'M12 2 4 5v7q0 6 8 10 8-4 8-10V5z M8 12l3 3 5-6',
  circle: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0 M12 11v5 M12 7v.5',
  target: 'M19 9a8 8 0 1 1-4-4 M15 12a3.5 3.5 0 1 1-3.5-3.5 M11.5 12 18 5 M17 6V3l3-2v3h3l-2 3z',
  search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0 M16 16l5 5',
  coins: 'M19 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0 M9 9l2 3 2-3 M8.5 12h5 M8.5 14h5 M11 12v4 M17 4q10 8 0 16',
  play: 'M6 3v18l15-9z',
  refresh: 'M3 11a9 9 0 0 1 16-5l2 3 M21 3v6h-6 M21 13a9 9 0 0 1-16 5l-2-3 M3 21v-6h6',
  star: 'M12 3 9 9l-7 1 5 5-1 7 6-3.5 6 3.5-1-7 5-5-7-1z',
}
</script>

<template>
  <svg
    :width="size"
    :height="size"
    class="ji-glyph"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.75"
    stroke-linejoin="round"
    stroke-linecap="round"
    aria-hidden="true"
  >
    <path :d="paths[name]" />
  </svg>
</template>
