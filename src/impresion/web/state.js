// Estado de la ventana. Lo persistente vive en el servidor.
export const s = {
  dash: null,
  prefs: null,
  section: "Inicio",
  project: null,
  snap: null,
  run: null,
  number: 1,
  face: 1,
  zoom: 1,
  undo: [],
  redo: [],
  editing: null,
  target: null,
  gridFile: null,
  timer: null,
  tab: "board",
  layout: null, // hojas y calidad calculadas por el servidor
  selection: new Set(),
  pending: [], // cartas que no se encontraron
  wanted: null,
  busy: false,
};
export const formats = {
  mtg: "Magic · 63 × 88 mm",
  oversized: "Planechase · 88,9 × 127 mm",
  poker: "Póquer",
  "65x100": "Juegos de mesa · 65 × 100 mm",
  "103x128": "Ayuda grande · 103 × 128 mm",
  tarot: "Tarot",
  euro: "Euro",
  bridge: "Bridge",
  custom: "Personalizado",
};
export const backs = { separate: "Dorso en otra casilla", front: "Solo frentes", plain: "Dorso en papel normal" };
