// Estado de la página: un único objeto en memoria. Cada mutación llama al API y sustituye el estado con la
// respuesta del servidor (sin estado optimista). Sin DOM: las funciones puras se prueban con `node --test`.

import { ApiError, api, describeError } from "./api.js";

/** @typedef {import("./api.js").Project} Project */
/** @typedef {import("./api.js").ProjectSummary} ProjectSummary */
/** @typedef {import("./api.js").ImageRef} ImageRef */
/** @typedef {import("./api.js").RenderedGroup} RenderedGroup */
/** @typedef {import("./api.js").RenderSettings} RenderSettings */
/** @typedef {import("./api.js").ImportIssue} ImportIssue */

/**
 * @typedef {{
 *   presets: import("./api.js").Presets|null,
 *   projects: ProjectSummary[],
 *   project: Project|null,
 *   plan: RenderedGroup[]|null,
 *   planError: string|null,
 *   quote: import("./api.js").Quote|null,
 *   output: {results: RenderedGroup[], backs: string, generatedAt: string}|null,
 *   outputStale: boolean,
 *   undo: Project[],
 *   redo: Project[],
 *   busy: Record<string, string>,
 *   looseImages: ImageRef[],
 *   importErrors: {source: string, errors: ImportIssue[]}|null,
 * }} State
 */

/** @type {State} */
const state = {
  presets: null,
  projects: [],
  project: null,
  plan: null, // `/render?dry=1` del proyecto actual
  planError: null,
  quote: null, // precios de las cartas normales, del mismo `/render?dry=1`
  output: null, // último PDF generado (de esta sesión o restaurado con /render/last)
  outputStale: false, // el proyecto cambió después de generar ese PDF (aparte: no recarga la preview)
  undo: [], // snapshots de Project previos a cada mutación de items/nombre (se vacía al cambiar de proyecto)
  redo: [],
  busy: {}, // clave → texto visible ("import" → "Importando 3 archivos…")
  looseImages: [], // dorsos subidos con role=back en esta sesión (no están en ningún item)
  importErrors: null,
};

/** @type {Set<(s: State) => void>} */
const listeners = new Set();
/** @type {Set<(msg: string, kind: "info"|"error") => void>} */
const notifiers = new Set();

export const getState = () => state;

/** @param {(s: State) => void} fn */
export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** @param {(msg: string, kind: "info"|"error") => void} fn */
export function onNotify(fn) {
  notifiers.add(fn);
}

/** @param {string} msg @param {"info"|"error"} [kind] */
export function notify(msg, kind = "info") {
  for (const fn of notifiers) fn(msg, kind);
}

/** @param {Partial<State>} patch */
function set(patch) {
  Object.assign(state, patch);
  for (const fn of listeners) fn(state);
}

// ------------------------------------------------------------------ funciones puras

/** Hojas físicas de un grupo: con dorsos, cada hoja son 2 páginas del PDF. */
export function sheetsOf(/** @type {{pages: number}} */ group, /** @type {string} */ backs) {
  return backs === "none" ? group.pages : Math.ceil(group.pages / 2);
}

/** Etiqueta de la página `n` (1-based): con dorsos, impares frente y pares dorso (layout.Imposer.add). */
export function pageLabel(/** @type {number} */ n, /** @type {string} */ backs) {
  if (backs === "none") return "FRENTE";
  return n % 2 === 1 ? "FRENTE" : "DORSO";
}

/** Pesos con punto de miles, igual que pricing.cop: 16100 → "$16.100". */
export function formatCOP(/** @type {number} */ amount) {
  return `$${String(Math.round(amount)).replace(/\B(?=(\d{3})+(?!\d))/g, ".")}`;
}

/** Nueva lista de ids moviendo `id` a la posición de `targetId` (antes si viene de detrás, después si de delante). */
export function moveId(/** @type {string[]} */ ids, /** @type {string} */ id, /** @type {string} */ targetId) {
  const from = ids.indexOf(id);
  const to = ids.indexOf(targetId);
  if (from < 0 || to < 0 || from === to) return ids.slice();
  const out = ids.slice();
  out.splice(from, 1);
  out.splice(to, 0, id);
  return out;
}

/** Mueve `id` `delta` posiciones, acotado a los extremos. */
export function shiftId(/** @type {string[]} */ ids, /** @type {string} */ id, /** @type {number} */ delta) {
  const from = ids.indexOf(id);
  if (from < 0) return ids.slice();
  const to = Math.max(0, Math.min(ids.length - 1, from + delta));
  const out = ids.slice();
  out.splice(from, 1);
  out.splice(to, 0, id);
  return out;
}

/** Imágenes elegibles como dorso: sueltas de la sesión, dorsos de items, frentes; sin duplicados. */
export function candidateImages(/** @type {Project|null} */ project, /** @type {ImageRef[]} */ loose) {
  /** @type {Map<string, ImageRef>} */
  const seen = new Map();
  const add = (/** @type {ImageRef|null} */ ref) => ref && !seen.has(ref.sha256) && seen.set(ref.sha256, ref);
  loose.forEach(add);
  project?.items.forEach((i) => add(i.back));
  project?.items.forEach((i) => add(i.front));
  return [...seen.values()];
}

/** "Fable of the Mirror-Breaker // Reflection of Kiki-Jiki" → cara frontal, que Scryfall resuelve por nombre. */
export function frontFaceName(/** @type {string} */ name) {
  return name.split(" // ")[0].trim();
}

/** "1 carta" / "3 cartas". */
export function plural(/** @type {number} */ n, /** @type {string} */ one, /** @type {string} */ many) {
  return `${n} ${n === 1 ? one : many}`;
}

/** "Hoja de mantenimiento: 9 días sin imprimir (umbral 7) → impresora maintenance". */
export function controlLine(/** @type {import("./api.js").ControlNeed} */ need) {
  const sheet = need.kind === "mantenimiento" ? "Hoja de mantenimiento" : "Hoja de calibración";
  return `${sheet}: ${need.reason} → ${need.command}`;
}

/** Línea de precios, igual que pricing.describe: "Precio de 95 cartas normales: Hermano $33.250 · …". */
export function quoteText(/** @type {import("./api.js").Quote} */ q) {
  const extra = q.unpriced ? ` (${plural(q.unpriced, "carta", "cartas")} con dorso u oversized, sin precio)` : "";
  const tiers = q.prices.map((p) => `${p.label} ${formatCOP(p.total)}`).join(" · ");
  return `Precio de ${plural(q.cards, "carta normal", "cartas normales")}${extra}: ${tiers} · costo aprox. ${formatCOP(q.cost)}`;
}

export function totalCards(/** @type {Project|null} */ project) {
  return project ? project.items.reduce((n, i) => n + i.qty, 0) : 0;
}

// ------------------------------------------------------------------ acciones

const LAST_PROJECT_KEY = "proxies.project";
let projectSeq = 0;
let planSeq = 0;

/**
 * Ejecuta `fn` marcando `key` como ocupado; los errores se notifican y se devuelven como null.
 * @template T
 * @param {string} key
 * @param {string} label
 * @param {() => Promise<T>} fn
 * @returns {Promise<T|null>}
 */
export async function run(key, label, fn) {
  set({ busy: { ...state.busy, [key]: label } });
  try {
    return await fn();
  } catch (e) {
    notify(describeError(e), "error");
    return null;
  } finally {
    const { [key]: _, ...rest } = state.busy;
    set({ busy: rest });
  }
}

export const isBusy = (/** @type {string} */ key) => key in state.busy;

function currentId() {
  if (!state.project) throw new Error("no hay proyecto abierto");
  return state.project.id;
}

export async function init() {
  const [presets, projects] = await Promise.all([api.presets(), api.listProjects()]);
  set({ presets, projects });
  let id = null;
  try {
    id = localStorage.getItem(LAST_PROJECT_KEY);
  } catch {
    // almacenamiento bloqueado: se abre el más reciente
  }
  const target = projects.find((p) => p.id === id) ?? projects[0];
  if (target) await openProject(target.id);
  else await createProject("Mi proyecto");
}

/** @param {string} id */
export async function openProject(id) {
  const seq = ++projectSeq;
  const project = await api.getProject(id);
  if (seq !== projectSeq) return;
  try {
    localStorage.setItem(LAST_PROJECT_KEY, id);
  } catch {
    // sin persistencia local: no afecta a los datos, que están en el servidor
  }
  const history = state.project?.id === id ? {} : { undo: [], redo: [] };
  set({ project, plan: null, planError: null, quote: null, output: null, outputStale: false, importErrors: null, ...history });
  await Promise.all([refreshPlan(), restoreOutput(project.id, seq)]);
}

/** Recupera el último PDF del proyecto para la preview; sin PDF (404) la deja vacía. */
async function restoreOutput(/** @type {string} */ id, /** @type {number} */ seq) {
  try {
    const last = await api.lastRender(id);
    if (seq !== projectSeq || state.project?.id !== id) return;
    set({ output: { results: last.results, backs: last.backs, generatedAt: last.generated_at }, outputStale: last.stale });
  } catch (e) {
    if (!(e instanceof ApiError && e.code === "render_not_found")) notify(describeError(e), "error");
  }
}

/** Relee el proyecto actual tras una mutación; descarta respuestas que llegan fuera de orden. */
export async function refreshProject() {
  const id = currentId();
  const seq = ++projectSeq;
  const [project, projects] = await Promise.all([api.getProject(id), api.listProjects()]);
  if (seq !== projectSeq || state.project?.id !== id) return;
  set({ project, projects, outputStale: state.outputStale || isStale(state.output, project) });
  await refreshPlan();
}

/** ¿Se modificó el proyecto después de generar el PDF? (mismo reloj: servidor local). */
export function isStale(
  /** @type {{generatedAt: string}|null} */ output,
  /** @type {{updated_at: string}} */ project,
) {
  return Boolean(output) && Date.parse(project.updated_at) > Date.parse(/** @type {any} */ (output).generatedAt);
}

/**
 * `/render?dry=1`: grid/páginas por grupo. Con `settings` el servidor además las guarda en el proyecto;
 * sin ellas usa las guardadas (abrir o releer un proyecto no lo modifica).
 * @param {RenderSettings|null} [settings]
 */
export async function refreshPlan(settings = null) {
  const project = state.project;
  if (!project) return;
  const seq = ++planSeq;
  try {
    const { results, quote } = await api.render(project.id, settings, true);
    if (seq !== planSeq || state.project?.id !== project.id) return;
    const saved = settings ? { project: { ...state.project, settings }, outputStale: Boolean(state.output) } : {};
    set({ plan: results, quote, planError: null, ...saved });
  } catch (e) {
    if (seq !== planSeq) return;
    set({ plan: null, quote: null, planError: describeError(e) });
  }
}

/** @param {string} name */
export async function createProject(name) {
  const project = await api.createProject(name);
  set({ projects: await api.listProjects() });
  await openProject(project.id);
}

/** Renombra releyendo antes para no pisar items añadidos por una importación en curso. */
export const renameProject = (/** @type {string} */ name) =>
  recorded(async () => {
    const fresh = await api.getProject(currentId());
    await api.putProject({ ...fresh, name });
    await refreshProject();
  });

export async function duplicateProject() {
  const copy = await api.duplicateProject(currentId());
  set({ projects: await api.listProjects() });
  await openProject(copy.id);
  notify(`Proyecto duplicado: «${copy.name}»`);
}

export async function deleteProject() {
  await api.deleteProject(currentId());
  const projects = await api.listProjects();
  set({ projects, project: null });
  if (projects[0]) await openProject(projects[0].id);
  else await createProject("Mi proyecto");
}

/**
 * Aplica una importación: relee el proyecto y deja los errores por línea/archivo a la vista.
 * @param {string} source
 * @param {import("./api.js").ImportResponse} res
 */
async function afterImport(source, res) {
  set({ importErrors: res.errors.length ? { source, errors: res.errors } : null });
  if (res.images.length) set({ looseImages: [...res.images, ...state.looseImages] });
  await refreshProject();
  const cards = res.added.reduce((n, i) => n + i.qty, 0);
  const parts = [];
  if (res.added.length) parts.push(`${plural(res.added.length, "entrada", "entradas")} (${plural(cards, "carta", "cartas")})`);
  if (res.images.length) parts.push(plural(res.images.length, "imagen suelta", "imágenes sueltas"));
  if (res.errors.length) parts.push(plural(res.errors.length, "error", "errores"));
  notify(`${source}: ${parts.join(", ") || "nada que añadir"}`, res.errors.length ? "error" : "info");
  return res;
}

// ------------------------------------------------------------------ deshacer / rehacer

export const HISTORY_MAX = 50;

/** Contenido que deshacer restaura: nombre e items (las settings las gobierna el formulario de Salida). */
const content = (/** @type {Project} */ p) => JSON.stringify([p.name, p.items]);

/** Añade `snapshot` a la pila si difiere del contenido actual; descarta los más antiguos por encima de `max`. */
export function pushSnapshot(
  /** @type {Project[]} */ stack,
  /** @type {Project} */ snapshot,
  /** @type {Project} */ current,
  max = HISTORY_MAX,
) {
  if (content(snapshot) === content(current)) return stack;
  return [...stack, snapshot].slice(-max);
}

/**
 * Ejecuta una mutación de items/nombre y, si cambió el proyecto, guarda el estado previo para deshacer.
 * @template T
 * @param {() => Promise<T>} fn
 * @returns {Promise<T>}
 */
async function recorded(fn) {
  const before = state.project ? structuredClone(state.project) : null;
  const result = await fn();
  const after = state.project;
  if (before && after && before.id === after.id) {
    const undo = pushSnapshot(state.undo, before, after);
    if (undo !== state.undo) set({ undo, redo: [] });
  }
  return result;
}

/** Sustituye nombre e items por los de `target` (PUT); conserva las settings actuales del servidor. */
async function restore(/** @type {Project} */ target) {
  const fresh = await api.getProject(target.id);
  await api.putProject({ ...fresh, name: target.name, items: target.items });
  await refreshProject();
  return fresh;
}

export async function undo() {
  const target = state.undo.at(-1);
  if (!target || state.project?.id !== target.id) return;
  const previous = await restore(target);
  set({ undo: state.undo.slice(0, -1), redo: [...state.redo, previous] });
  notify("Deshecho");
}

export async function redo() {
  const target = state.redo.at(-1);
  if (!target || state.project?.id !== target.id) return;
  const previous = await restore(target);
  set({ redo: state.redo.slice(0, -1), undo: pushSnapshot(state.undo, previous, target) });
  notify("Rehecho");
}

// ------------------------------------------------------------------ mutaciones de items

export const importText = (/** @type {string} */ text) =>
  recorded(() => api.importText(currentId(), text).then((r) => afterImport("Texto", r)));

/** Sitios de mazos con API pública: nombre del importador → etiqueta visible. */
export const DECK_SOURCES = { archidekt: "Archidekt", moxfield: "Moxfield" };

/**
 * @param {"archidekt"|"moxfield"} importer
 * @param {{ref: string, include_maybeboard: boolean, include_sideboard: boolean}} body
 */
export const importDeck = (importer, body) =>
  recorded(() => api.importDeck(currentId(), importer, body).then((r) => afterImport(DECK_SOURCES[importer], r)));

/** @param {string} xml @param {string} card */
export const importMpcfill = (xml, card) =>
  recorded(() => api.importMpcfill(currentId(), { xml, card }).then((r) => afterImport("MPC Autofill", r)));

export const importUrl = (/** @type {{url: string, html?: string, card?: string}} */ body) =>
  recorded(() => api.importUrl(currentId(), body).then((r) => afterImport("URL", r)));

export const importFiles = (
  /** @type {{file: Blob, name: string}[]} */ files,
  /** @type {"front"|"back"|"auto"} */ role,
  /** @type {string} */ card,
) => recorded(() => api.importFiles(currentId(), files, role, card).then((r) => afterImport("Archivos", r)));

/** @param {string} itemId @param {{qty?: number, name?: string, card?: string, back?: string|null}} patch */
export const patchItem = (itemId, patch) =>
  recorded(async () => {
    const item = await api.patchItem(currentId(), itemId, patch);
    const project = state.project;
    if (project) set({ project: { ...project, items: project.items.map((i) => (i.id === item.id ? item : i)) } });
    await refreshProject();
    return item;
  });

/** Cambia la impresión (arte) de una carta; conserva la cantidad. @param {string} itemId @param {string} scryfallId */
export const setItemArt = (itemId, scryfallId) =>
  recorded(async () => {
    const item = await api.setItemArt(currentId(), itemId, scryfallId);
    const project = state.project;
    if (project) set({ project: { ...project, items: project.items.map((i) => (i.id === item.id ? item : i)) } });
    await refreshProject();
    return item;
  });

export const deleteItem = (/** @type {string} */ itemId) =>
  recorded(async () => {
    await api.deleteItem(currentId(), itemId);
    await refreshProject();
  });

export const clearItems = () =>
  recorded(async () => {
    await api.clearItems(currentId());
    await refreshProject();
  });

export const reorder = (/** @type {string[]} */ ids) =>
  recorded(async () => {
    await api.reorderItems(currentId(), ids);
    await refreshProject();
  });

/** Genera los PDFs con `settings` (se guardan en el proyecto). */
export async function generate(/** @type {RenderSettings} */ settings) {
  const id = currentId();
  const { results } = await api.render(id, settings, false);
  if (state.project?.id !== id) return;
  set({
    output: { results, backs: settings.backs, generatedAt: new Date().toISOString() },
    outputStale: false,
    project: { ...state.project, settings },
  });
  const pages = results.map((r) => `${r.kind === "standard" ? "estándar" : "oversized"} ${r.pages} págs`);
  notify(`PDF generado: ${pages.join(", ") || "sin cartas"}`);
}

export const clearImportErrors = () => set({ importErrors: null });
