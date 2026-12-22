// Reglas del tablero sin DOM: filtrar, mover, separar copias. Las prueba tests/js/deck.test.mjs.
export const PAPERS = {
  glossy: { name: "Papel brillante", short: "Brillante", key: "1", sheet: "A4 · bandeja posterior", icon: "Fotos" },
  plain: { name: "Papel normal", short: "Normal", key: "2", sheet: "Carta · bandeja 2", icon: "Documentos" },
  none: { name: "Ya la tengo", short: "Ya la tengo", key: "3", sheet: "No se imprime", icon: "check" },
};
export const LEVELS = { nitida: "Nítida", justa: "Justa", baja: "Baja" };
export const UNNAMED = "Carta sin nombre";
const TYPES = { Creature: "Criaturas", Instant: "Instantáneos", Sorcery: "Conjuros", Artifact: "Artefactos", Enchantment: "Encantamientos", Planeswalker: "Planeswalkers", Land: "Tierras", Battle: "Batallas" };

export const clean = (text) =>
  String(text || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
export const count = (items) => items.reduce((n, i) => n + i.qty, 0);
const owned = (i) => i.source.owned || clean(i.source.label) === "have";
const front = (i) => String(i.source.type_line || "").split(" // ")[0];

const simple = {
  basicas: ["Tierras básicas", (i) => /^Basic\b/.test(front(i))],
  dorso: ["Dos caras", (i) => !!i.back],
  baja: ["Calidad baja", (i, q) => q[i.id]?.level === "baja"],
  justa: ["Calidad justa o baja", (i, q) => ["baja", "justa"].includes(q[i.id]?.level)],
  sinnombre: ["Sin nombre", (i) => i.name === UNNAMED],
  tengo: ["Marcadas como mías en el origen", owned],
  banquillo: ["Banquillo", (i) => i.source.section === "Sideboard"],
};
/** Solo los filtros que encuentran algo, agrupados para un `select`. */
export function filters(items, quality = {}) {
  const groups = [["Rápidos", []], ["Tipo", []], ["Categoría", []], ["Etiqueta", []]];
  const add = (group, key, label, test) => {
    const n = count(items.filter(test));
    if (n) groups[group][1].push({ key, label, n });
  };
  for (const [key, [label, test]] of Object.entries(simple)) add(0, key, label, (i) => test(i, quality));
  for (const [key, label] of Object.entries(TYPES)) add(1, "tipo:" + key, label, (i) => front(i).includes(key));
  const values = (read) => [...new Set(items.flatMap(read).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  for (const c of values((i) => i.source.categories || [])) add(2, "categoria:" + c, c, (i) => i.source.categories?.includes(c));
  for (const l of values((i) => [i.source.label])) add(3, "etiqueta:" + l, l, (i) => i.source.label === l);
  return groups.filter(([, list]) => list.length);
}
export function matches(item, text, key, quality = {}) {
  if (text && !clean(item.name).includes(clean(text.trim()))) return false;
  if (!key) return true;
  if (simple[key]) return !!simple[key][1](item, quality);
  const at = key.indexOf(":"),
    value = key.slice(at + 1);
  if (key.startsWith("tipo:")) return front(item).includes(value);
  if (key.startsWith("categoria:")) return !!item.source.categories?.includes(value);
  return item.source.label === value;
}
/** Pasar cartas a un papel, delante de `before` o al final. Al cambiar de papel se olvida la casilla fijada. */
export function move(items, ids, paper, before = null) {
  const chosen = new Set(ids);
  const moved = items
    .filter((i) => chosen.has(i.id))
    .map((i) => (i.paper === paper ? i : { ...i, paper, target: null, back_target: null }));
  // Si se suelta sobre una de las cartas que se mueven, manda la siguiente que se queda.
  let anchor = before;
  if (chosen.has(before)) anchor = items.slice(items.findIndex((i) => i.id === before)).find((i) => !chosen.has(i.id) && i.paper === paper)?.id ?? null;
  const rest = items.filter((i) => !chosen.has(i.id));
  const at = anchor ? rest.findIndex((i) => i.id === anchor) : rest.findLastIndex((i) => i.paper === paper) + 1;
  rest.splice(at < 0 ? rest.length : at || (anchor ? 0 : rest.length), 0, ...moved);
  return rest;
}
/** Cambiar de papel sin mover de sitio: con teclas o botones el orden de la lista se conserva. */
export const assign = (items, ids, paper) => {
  const chosen = new Set(ids);
  return items.map((i) => (chosen.has(i.id) && i.paper !== paper ? { ...i, paper, target: null, back_target: null } : i));
};
/** Separar `n` copias de una carta en otra entrada con su propio papel. */
export function split(items, id, n, paper, newId) {
  const at = items.findIndex((i) => i.id === id),
    item = items[at];
  if (!item || n >= item.qty) return assign(items, [id], paper);
  const twin = { ...structuredClone(item), id: newId, qty: n, paper, target: null, back_target: null };
  return items.toSpliced(at, 1, { ...item, qty: item.qty - n }, twin);
}
/** Dónde sale cada carta: {id: ["2-5", …]}. */
export function places(sheets) {
  const out = {};
  sheets.forEach((sheet, n) => sheet.forEach((slot, i) => slot.id && (out[slot.id] ||= []).push(`${n + 1}-${i + 1}`)));
  return out;
}
