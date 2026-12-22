// Arranque y DOM: funciones render*() sobre el estado (state.js) y cableado de eventos. Sin frameworks.

import { api, urls } from "./api.js";
import { installGlobalDrop, installPaste, INTERNAL_TYPE } from "./dnd.js";
import { createPreview } from "./preview.js";
import { createPrintBar } from "./printbar.js";
import * as S from "./state.js";

/** @typedef {import("./api.js").Item} Item */
/** @typedef {import("./api.js").ImageRef} ImageRef */
/** @typedef {import("./api.js").RenderSettings} RenderSettings */
/** @typedef {import("./dnd.js").NamedFile} NamedFile */

const $ = (/** @type {string} */ id) => /** @type {any} */ (document.getElementById(id));
const HTML_MAX = 200_000; // UrlInput.html en el servidor
const PLAN_DEBOUNCE_MS = 400;

// ------------------------------------------------------------------ utilidades DOM

/**
 * @param {string} tag
 * @param {Record<string, any>} [props]
 * @param {(Node|string|null|false)[]} children
 */
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) node.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "dataset") Object.assign(node.dataset, v);
    else if (k in node && typeof v !== "string") /** @type {any} */ (node)[k] = v;
    else node.setAttribute(k, v === true ? "" : String(v));
  }
  node.append(...children.filter((c) => c !== null && c !== false));
  return node;
}

const { plural } = S;

let statusTimer = 0;
S.onNotify((msg, kind) => {
  const out = $("status");
  out.textContent = msg;
  out.dataset.kind = kind;
  out.classList.add("visible");
  clearTimeout(statusTimer);
  statusTimer = window.setTimeout(() => out.classList.remove("visible"), kind === "error" ? 12_000 : 5_000);
});
$("status").addEventListener("click", () => $("status").classList.remove("visible"));

/**
 * Diálogo de texto o confirmación (sin prompt/confirm nativos).
 * @param {string} message
 * @param {{value?: string, input?: boolean, ok?: string}} [opts]
 * @returns {Promise<string|null>} texto (o "" si no hay input) al aceptar; null al cancelar
 */
function ask(message, { value = "", input = true, ok = "Aceptar" } = {}) {
  const dlg = $("ask-dialog");
  $("ask-message").textContent = message;
  const field = $("ask-input");
  field.hidden = !input;
  field.required = input;
  field.value = value;
  $("ask-ok").textContent = ok;
  dlg.returnValue = "";
  dlg.showModal();
  if (input) field.select();
  return new Promise((resolve) => {
    dlg.addEventListener(
      "close",
      () => resolve(dlg.returnValue === "ok" ? (input ? field.value.trim() || null : "") : null),
      { once: true },
    );
  });
}

// ------------------------------------------------------------------ cabecera: proyectos y ocupado

function renderProjects() {
  const { projects, project } = S.getState();
  const select = $("project-select");
  const signature = JSON.stringify([project?.id, projects.map((p) => [p.id, p.name, p.cards])]);
  if (select.dataset.signature === signature) return; // no cerrar el desplegable abierto en cada cambio de estado
  select.dataset.signature = signature;
  select.replaceChildren(
    ...projects.map((p) =>
      h("option", { value: p.id, selected: p.id === project?.id }, `${p.name} (${plural(p.cards, "carta", "cartas")})`),
    ),
  );
}

$("project-select").addEventListener("change", (/** @type {Event} */ e) => {
  const id = /** @type {HTMLSelectElement} */ (e.target).value;
  S.run("project", "Abriendo proyecto…", () => S.openProject(id));
});
$("project-new").addEventListener("click", async () => {
  const name = await ask("Nombre del nuevo proyecto", { value: "Nuevo proyecto", ok: "Crear" });
  if (name) S.run("project", "Creando proyecto…", () => S.createProject(name));
});
$("project-rename").addEventListener("click", async () => {
  const project = S.getState().project;
  if (!project) return;
  const name = await ask("Nuevo nombre", { value: project.name, ok: "Renombrar" });
  if (name && name !== project.name) S.run("project", "Renombrando…", () => S.renameProject(name));
});
$("project-delete").addEventListener("click", async () => {
  const project = S.getState().project;
  if (!project) return;
  const msg = `¿Borrar «${project.name}» y sus PDFs? Las imágenes siguen en data/images.`;
  if ((await ask(msg, { input: false, ok: "Borrar" })) !== null) {
    S.run("project", "Borrando proyecto…", () => S.deleteProject());
  }
});
$("project-duplicate").addEventListener("click", () =>
  S.run("project", "Duplicando proyecto…", () => S.duplicateProject()),
);
$("items-clear").addEventListener("click", async () => {
  const project = S.getState().project;
  if (!project?.items.length) return;
  const msg = `¿Quitar las ${plural(S.totalCards(project), "carta", "cartas")} de «${project.name}»?`;
  if ((await ask(msg, { input: false, ok: "Vaciar" })) !== null) S.run("items", "Vaciando…", () => S.clearItems());
});

const undoAction = () => {
  if (S.getState().undo.length && !S.isBusy("history")) S.run("history", "Deshaciendo…", () => S.undo());
};
const redoAction = () => {
  if (S.getState().redo.length && !S.isBusy("history")) S.run("history", "Rehaciendo…", () => S.redo());
};
$("undo").addEventListener("click", undoAction);
$("redo").addEventListener("click", redoAction);
document.addEventListener("keydown", (e) => {
  const t = e.target;
  if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
  if (t instanceof HTMLElement && (t.isContentEditable || t.tagName === "TEXTAREA" || t.tagName === "INPUT")) return;
  if (document.querySelector("dialog[open]")) return;
  const key = e.key.toLowerCase();
  if (key === "z" && !e.shiftKey) {
    e.preventDefault();
    undoAction();
  } else if ((key === "z" && e.shiftKey) || key === "y") {
    e.preventDefault();
    redoAction();
  }
});

function renderBusy() {
  const { busy } = S.getState();
  const labels = Object.values(busy);
  $("busy").textContent = labels.join(" · ");
  $("busy").classList.toggle("active", labels.length > 0);
  for (const node of document.querySelectorAll("[data-busy]")) {
    const disabled = (/** @type {HTMLElement} */ (node).dataset.busy ?? "") in busy;
    if (node instanceof HTMLButtonElement) node.disabled = disabled;
    else {
      node.classList.toggle("disabled", disabled);
      const inner = node.querySelector("input");
      if (inner) inner.disabled = disabled;
    }
  }
  const { project, undo, redo } = S.getState();
  $("undo").disabled = !undo.length || "history" in busy;
  $("redo").disabled = !redo.length || "history" in busy;
  $("undo").title = `Deshacer (Ctrl+Z) · ${undo.length} en historial`;
  $("generate").disabled = "render" in busy || !project?.items.length || Boolean(S.getState().planError);
}

// ------------------------------------------------------------------ columna Agregar

const tabs = /** @type {HTMLButtonElement[]} */ ([...document.querySelectorAll(".col-add [role=tab]")]);

/** @param {HTMLButtonElement} tab @param {boolean} [focus] */
function selectTab(tab, focus = false) {
  for (const t of tabs) {
    const on = t === tab;
    t.setAttribute("aria-selected", String(on));
    t.tabIndex = on ? 0 : -1;
    $(t.getAttribute("aria-controls")).hidden = !on;
  }
  if (focus) tab.focus();
}

for (const tab of tabs) {
  tab.addEventListener("click", () => selectTab(tab));
  tab.addEventListener("keydown", (/** @type {KeyboardEvent} */ e) => {
    const i = tabs.indexOf(tab);
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    selectTab(tabs[(next + tabs.length) % tabs.length], true);
  });
}

const importBusy = () => S.isBusy("import");

$("panel-text").addEventListener("submit", (/** @type {Event} */ e) => {
  e.preventDefault();
  const text = $("text-input").value;
  if (!text.trim() || importBusy()) return;
  const lines = text.split("\n").filter((l) => l.trim()).length;
  S.run("import", `Importando ${plural(lines, "línea", "líneas")}…`, () => S.importText(text));
});
$("text-input").addEventListener("keydown", (/** @type {KeyboardEvent} */ e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    $("panel-text").requestSubmit();
  }
});

for (const [importer, label] of Object.entries(S.DECK_SOURCES)) {
  $(`panel-${importer}`).addEventListener("submit", (/** @type {Event} */ e) => {
    e.preventDefault();
    const ref = $(`${importer}-ref`).value.trim();
    if (!ref || importBusy()) return;
    S.run("import", `Importando mazo de ${label}…`, () =>
      S.importDeck(/** @type {any} */ (importer), {
        ref,
        include_maybeboard: $(`${importer}-maybe`).checked,
        include_sideboard: $(`${importer}-side`).checked,
      }),
    );
  });
}

let searchAbort = new AbortController();
let searchTimer = 0;
$("search-input").addEventListener("input", () => {
  clearTimeout(searchTimer);
  const q = $("search-input").value.trim();
  searchTimer = window.setTimeout(async () => {
    searchAbort.abort();
    searchAbort = new AbortController();
    if (q.length < 2) return;
    try {
      const { names } = await api.autocomplete(q, searchAbort.signal);
      $("search-list").replaceChildren(...names.map((n) => h("option", { value: n })));
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) console.warn("autocomplete", e);
    }
  }, 150);
});
$("panel-search").addEventListener("submit", async (/** @type {Event} */ e) => {
  e.preventDefault();
  const name = S.frontFaceName($("search-input").value);
  if (!name || importBusy()) return;
  const res = await S.run("import", `Buscando «${name}»…`, () => S.importText(`1 ${name}`));
  if (res && !res.errors.length) $("search-input").value = "";
  $("search-input").focus();
});

const filesCard = () => $("files-card").value.trim() || "mtg";
const filesRole = () => /** @type {"front"|"back"|"auto"} */ ($("files-role").value);

const mpcCard = () => $("mpc-card").value.trim() || "mtg";
const isOrderXml = (/** @type {string} */ name) => /\.xml$/i.test(name);

/**
 * Importa los XML de pedido de MPC Autofill del lote y devuelve el resto de archivos.
 * @param {NamedFile[]} files
 * @param {string} key
 * @returns {Promise<NamedFile[]>}
 */
async function importOrderXml(files, key) {
  for (const f of files.filter((f) => isOrderXml(f.name))) {
    const xml = await f.file.text();
    await S.run(key, `Importando ${f.name}…`, () => S.importMpcfill(xml, mpcCard()));
  }
  return files.filter((f) => !isOrderXml(f.name));
}

/**
 * Sube imágenes al proyecto; los `.xml` del lote van al importador de MPC Autofill.
 * @param {NamedFile[]} files
 * @param {"front"|"back"|"auto"} role
 * @param {string} [key]
 */
async function uploadFiles(files, role = filesRole(), key = "import") {
  const rest = await importOrderXml(files, key);
  if (!rest.length) return null;
  return S.run(key, `Subiendo ${plural(rest.length, "archivo", "archivos")}…`, () =>
    S.importFiles(rest, role, filesCard()),
  );
}

/** @param {HTMLInputElement} input */
function filesFromInput(input) {
  const files = [...(input.files ?? [])].map((f) => ({ file: f, name: f.webkitRelativePath || f.name }));
  input.value = "";
  return files;
}
$("panel-mpc").addEventListener("submit", (/** @type {Event} */ e) => {
  e.preventDefault();
  const xml = $("mpc-xml").value.trim();
  if (!xml || importBusy()) return;
  S.run("import", "Importando pedido de MPC Autofill…", () => S.importMpcfill(xml, mpcCard()));
});
$("mpc-input").addEventListener("change", async () => {
  const [file] = filesFromInput($("mpc-input"));
  if (!file) return;
  $("mpc-xml").value = await file.file.text();
  $("panel-mpc").requestSubmit();
});

$("files-input").addEventListener("change", () => uploadFiles(filesFromInput($("files-input"))));
$("folder-input").addEventListener("change", () => uploadFiles(filesFromInput($("folder-input"))));

function renderImportErrors() {
  const { importErrors } = S.getState();
  const box = $("import-errors");
  box.hidden = !importErrors;
  if (!importErrors) return;
  $("import-errors-title").textContent = `${importErrors.source}: ${plural(importErrors.errors.length, "error", "errores")}`;
  $("import-errors-list").replaceChildren(
    ...importErrors.errors.map((err) =>
      h(
        "li",
        {},
        err.line ? h("span", { class: "line" }, `línea ${err.line}`) : null,
        err.ref ? h("code", {}, err.ref) : null,
        ` ${err.message}`,
      ),
    ),
  );
}
$("import-errors-close").addEventListener("click", () => S.clearImportErrors());

let dropCount = 0;
installGlobalDrop({
  overlay: $("drop-overlay"),
  async onDrop(p) {
    if (!S.getState().project) return;
    const key = `drop-${++dropCount}`;
    if (p.url) {
      const url = p.url;
      const html = p.html && p.html.length <= HTML_MAX ? p.html : undefined;
      const short = new URL(url).hostname;
      const res = await S.run(key, `Importando imagen de ${short}…`, () => S.importUrl({ url, html, card: filesCard() }));
      if (res || !p.files.length) return;
      S.notify("La URL no se pudo importar; se usa la imagen del arrastre", "error");
    }
    if (p.files.length) {
      await uploadFiles(p.files, filesRole(), key);
    } else if (p.text) {
      pasteText(p.text);
    }
  },
});

/** @param {string} text */
function pasteText(text) {
  selectTab($("tab-text"));
  const area = $("text-input");
  area.value = area.value.trim() ? `${area.value.replace(/\s*$/, "")}\n${text}` : text;
  area.focus();
  S.notify("Texto pegado en la pestaña Texto; pulsa Añadir (Ctrl+Enter)");
}

installPaste({
  onFiles: (files) => uploadFiles(files, "front", `paste-${++dropCount}`),
  onUrl: (url) => S.run(`paste-${++dropCount}`, "Importando URL…", () => S.importUrl({ url, card: filesCard() })),
  onText: pasteText,
});

// ------------------------------------------------------------------ columna Cartas

/** @type {Map<string, HTMLLIElement>} */
const tiles = new Map();
let draggingId = /** @type {string|null} */ (null);

/** @param {Item} item */
function createTile(item) {
  const qty = h("input", {
    type: "number",
    min: "1",
    max: "99",
    class: "qty-input",
    "aria-label": "Cantidad",
    onchange: () => {
      const n = Math.round(Number(qty.value));
      if (n >= 1 && n <= 99) S.run(`item-${item.id}`, "Guardando cantidad…", () => S.patchItem(item.id, { qty: n }));
      else S.notify("La cantidad va de 1 a 99", "error");
    },
  });
  const step = (/** @type {number} */ d) => () => {
    const current = S.getState().project?.items.find((i) => i.id === item.id);
    const n = (current?.qty ?? 1) + d;
    if (n >= 1 && n <= 99) S.run(`item-${item.id}`, "Guardando cantidad…", () => S.patchItem(item.id, { qty: n }));
  };
  const li = /** @type {HTMLLIElement} */ (
    h(
      "li",
      { class: "tile", draggable: "true", tabindex: "0", dataset: { id: item.id } },
      h(
        "button",
        { type: "button", class: "thumb", title: "Ver y editar", onclick: () => openItem(item.id) },
        h("img", { alt: "", loading: "lazy", decoding: "async", draggable: "false" }),
      ),
      h(
        "div",
        { class: "tile-body" },
        h("span", { class: "tile-name" }),
        h(
          "span",
          { class: "badges" },
          h("span", { class: "badge size" }),
          h("span", { class: "badge over" }, "oversized"),
          h("button", { type: "button", class: "badge back", onclick: () => openItem(item.id, true) }, "dorso"),
        ),
        h(
          "span",
          { class: "qty" },
          h("button", { type: "button", "aria-label": "Una copia menos", onclick: step(-1) }, "−"),
          qty,
          h("button", { type: "button", "aria-label": "Una copia más", onclick: step(1) }, "+"),
        ),
      ),
      h(
        "button",
        {
          type: "button",
          class: "remove",
          "aria-label": "Quitar",
          title: "Quitar",
          onclick: () => S.run(`item-${item.id}`, "Quitando…", () => S.deleteItem(item.id)),
        },
        "×",
      ),
    )
  );
  li.addEventListener("dragstart", (e) => {
    if (!e.dataTransfer) return;
    draggingId = item.id;
    e.dataTransfer.setData(INTERNAL_TYPE, item.id);
    e.dataTransfer.effectAllowed = "move";
    li.classList.add("dragging");
  });
  li.addEventListener("dragend", () => {
    draggingId = null;
    li.classList.remove("dragging");
    for (const t of tiles.values()) t.classList.remove("drop-target");
  });
  li.addEventListener("dragover", (e) => {
    if (!draggingId || !e.dataTransfer?.types.includes(INTERNAL_TYPE)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    li.classList.toggle("drop-target", draggingId !== item.id);
  });
  li.addEventListener("dragleave", () => li.classList.remove("drop-target"));
  li.addEventListener("drop", (e) => {
    if (!draggingId || !e.dataTransfer?.types.includes(INTERNAL_TYPE)) return;
    e.preventDefault();
    li.classList.remove("drop-target");
    const ids = S.getState().project?.items.map((i) => i.id) ?? [];
    const next = S.moveId(ids, draggingId, item.id);
    if (next.join() !== ids.join()) S.run("items", "Reordenando…", () => S.reorder(next));
  });
  li.addEventListener("keydown", (e) => {
    if (e.target !== li) return;
    const delta = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
    if (e.key === "Enter") {
      e.preventDefault();
      openItem(item.id);
    } else if (e.key === "Delete") {
      e.preventDefault();
      S.run(`item-${item.id}`, "Quitando…", () => S.deleteItem(item.id));
    } else if (delta && e.altKey) {
      e.preventDefault();
      const ids = S.getState().project?.items.map((i) => i.id) ?? [];
      const next = S.shiftId(ids, item.id, delta);
      if (next.join() !== ids.join()) {
        S.run("items", "Reordenando…", () => S.reorder(next)).then(() => tiles.get(item.id)?.focus());
      }
    }
  });
  return li;
}

/** @param {HTMLLIElement} li @param {Item} item */
function updateTile(li, item) {
  const img = /** @type {HTMLImageElement} */ (li.querySelector(".thumb img"));
  const src = urls.thumb(item.front.sha256);
  if (img.getAttribute("src") !== src) img.src = src;
  /** @type {HTMLElement} */ (li.querySelector(".tile-name")).textContent = item.name;
  li.setAttribute("aria-label", `${item.qty} × ${item.name}`);
  /** @type {HTMLElement} */ (li.querySelector(".badge.size")).textContent = item.card;
  /** @type {HTMLElement} */ (li.querySelector(".badge.over")).hidden = !item.oversized;
  const back = /** @type {HTMLButtonElement} */ (li.querySelector(".badge.back"));
  back.hidden = !item.back;
  back.title = "Ver dorso propio";
  const qty = /** @type {HTMLInputElement} */ (li.querySelector(".qty-input"));
  if (document.activeElement !== qty) qty.value = String(item.qty);
}

function renderCards() {
  const { project } = S.getState();
  const items = project?.items ?? [];
  const list = $("cards");
  const keep = new Set(items.map((i) => i.id));
  for (const [id, li] of tiles) {
    if (!keep.has(id)) {
      li.remove();
      tiles.delete(id);
    }
  }
  let prev = /** @type {Element|null} */ (null);
  for (const item of items) {
    let li = tiles.get(item.id);
    if (!li) {
      li = createTile(item);
      tiles.set(item.id, li);
    }
    updateTile(li, item);
    const expected = prev ? prev.nextElementSibling : list.firstElementChild;
    if (expected !== li) {
      if (prev) prev.after(li);
      else list.prepend(li);
    }
    prev = li;
  }
  $("cards-empty").hidden = items.length > 0;
  $("items-clear").disabled = !items.length;
  const total = S.totalCards(project);
  $("cards-total").textContent = items.length ? `${plural(total, "carta", "cartas")} · ${plural(items.length, "entrada", "entradas")}` : "";
}

function renderPlan() {
  const { plan, planError, project, quote } = S.getState();
  const settings = project?.settings;
  const groupBacks = (/** @type {RenderedGroup} */ g) =>
    g.duplex == null ? (settings?.backs ?? "auto") : g.duplex ? "auto" : "none";
  $("plan-summary").replaceChildren(
    ...(plan ?? []).map((g) =>
      h(
        "li",
        {},
        h("strong", {}, g.kind === "standard" ? "Estándar" : "Oversized"),
        ` ${plural(g.cards, "carta", "cartas")} (${g.card}) · ${g.cols}×${g.rows}${g.rotated ? " apaisado" : ""} · `,
        h("strong", {}, plural(S.sheetsOf(g, groupBacks(g)), "hoja", "hojas")),
        ` (${plural(g.pages, "pág.", "págs.")}) · ≥${Math.floor(g.min_dpi)} DPI`,
        g.filler_cards
          ? ` · +${plural(g.filler_cards, "carta normal", "cartas normales")} en ` +
              plural(g.mixed_sheets || 1, "hoja mixta", "hojas mixtas")
          : "",
      ),
    ),
  );
  $("plan-quote").hidden = !quote?.cards;
  $("plan-quote").textContent = quote?.cards ? S.quoteText(quote) : "";
  const warnings = [...new Set((plan ?? []).flatMap((g) => g.warnings))];
  $("plan-warnings").replaceChildren(
    ...(planError ? [h("p", { class: "error" }, planError)] : []),
    ...warnings.map((w) => h("p", { class: "warning" }, w)),
  );
}

// ------------------------------------------------------------------ diálogo de item

let editing = /** @type {{id: string, back: string|null, name: string, card: string}|null} */ (null);
let prints = /** @type {{itemId: string, list: import("./api.js").Print[]}|null} */ (null);

/** @param {HTMLElement} container @param {ImageRef[]} images @param {string|null} selected @param {(sha: string) => void} onPick */
function renderPicker(container, images, selected, onPick) {
  const signature = `${images.map((i) => i.sha256).join()}|${selected}`;
  if (container.dataset.signature === signature) return; // evita recargar miniaturas en cada cambio de estado
  container.dataset.signature = signature;
  container.replaceChildren(
    ...images.map((ref) =>
      h(
        "button",
        {
          type: "button",
          role: "option",
          class: "pick",
          "aria-selected": String(ref.sha256 === selected),
          title: ref.source_url ?? `${ref.width}×${ref.height} ${ref.ext}`,
          onclick: () => onPick(ref.sha256),
        },
        h("img", { src: urls.thumb(ref.sha256), alt: `${ref.width}×${ref.height}`, loading: "lazy" }),
      ),
    ),
  );
}

/** Línea de procedencia de la ficha: tipo de fuente, edición y número, o ruta del archivo. */
function sourceLabel(/** @type {Item} */ item) {
  const src = item.source ?? {};
  return [src.type, src.set && `${src.set} ${src.collector_number ?? ""}`.trim(), src.path].filter(Boolean).join(" · ");
}

/** Impresiones de Scryfall de la carta abierta; la imagen se sirve desde cards.scryfall.io. */
function renderPrints() {
  const item = S.getState().project?.items.find((i) => i.id === editing?.id);
  const list = prints && item && prints.itemId === item.id ? prints.list : null;
  const container = $("item-prints-list");
  const current = item?.source?.scryfall_id ?? null;
  $("item-prints-note").textContent = list
    ? list.length
      ? `${plural(list.length, "impresión", "impresiones")}; se conserva la cantidad`
      : "Scryfall no tiene impresiones con ese nombre exacto"
    : "";
  const signature = `${list?.map((p) => p.id).join()}|${current}`;
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;
  container.replaceChildren(
    ...(list ?? []).map((p) =>
      h(
        "button",
        {
          type: "button",
          role: "option",
          class: "pick",
          "aria-selected": String(p.id === current),
          title: `${p.set.toUpperCase()} ${p.collector_number} · ${p.set_name || p.set} · ${p.lang}${p.two_faced ? " · dos caras" : ""}`,
          onclick: () => item && S.run(`item-${item.id}`, "Cambiando arte…", () => S.setItemArt(item.id, p.id)),
        },
        p.preview ? h("img", { src: p.preview, alt: `${p.set} ${p.collector_number}`, loading: "lazy" }) : `${p.set}`,
      ),
    ),
  );
}

function renderItemDialog() {
  if (!editing) return;
  const { project, looseImages } = S.getState();
  const item = project?.items.find((i) => i.id === editing?.id);
  if (!item) return;
  const back = editing.back;
  $("item-back").hidden = !back;
  if (back) $("item-back").src = urls.image(back);
  $("item-back-caption").textContent = back ? "Dorso propio" : "Sin dorso propio (usa el común)";
  renderPicker($("item-back-images"), S.candidateImages(project, looseImages), back, (sha) => {
    if (editing) editing.back = sha;
    renderItemDialog();
  });
  const front = $("item-front");
  if (front.getAttribute("src") !== urls.image(item.front.sha256)) front.src = urls.image(item.front.sha256);
  $("item-dialog-title").textContent = item.name;
  $("item-source").textContent = sourceLabel(item);
  // Cambiar el arte puede cambiar nombre y tamaño: se reflejan en el formulario salvo que se esté escribiendo.
  for (const [field, id] of [["name", "item-name"], ["card", "item-card"]]) {
    if (item[field] === editing[field]) continue;
    editing[field] = item[field];
    if (document.activeElement !== $(id)) $(id).value = item[field];
  }
  renderPrints();
}

/** @param {string} id @param {boolean} [showBack] */
function openItem(id, showBack = false) {
  const item = S.getState().project?.items.find((i) => i.id === id);
  if (!item) return;
  editing = { id, back: item.back?.sha256 ?? null, name: item.name, card: item.card };
  if (prints?.itemId !== id) prints = null;
  $("item-dialog-title").textContent = item.name;
  $("item-front").src = urls.image(item.front.sha256);
  $("item-name").value = item.name;
  $("item-qty").value = String(item.qty);
  $("item-card").value = item.card;
  renderItemDialog();
  $("item-dialog").showModal();
  if (showBack && item.back) $("item-back").scrollIntoView({ block: "center" });
}

$("item-prints").addEventListener("click", async () => {
  const item = S.getState().project?.items.find((i) => i.id === editing?.id);
  if (!item || S.isBusy("prints")) return;
  const res = await S.run("prints", `Buscando impresiones de «${item.name}»…`, () => api.prints(item.name));
  if (res) prints = { itemId: item.id, list: res.prints };
  renderPrints();
});
$("item-back-none").addEventListener("click", () => {
  if (editing) editing.back = null;
  renderItemDialog();
});
$("item-back-upload").addEventListener("change", async () => {
  const res = await uploadFiles(filesFromInput($("item-back-upload")), "back");
  if (res?.images[0] && editing) editing.back = res.images[0].sha256;
  renderItemDialog();
});
$("item-dialog").addEventListener("close", () => {
  const dlg = $("item-dialog");
  const target = editing;
  editing = null;
  if (dlg.returnValue !== "save" || !target) return;
  const item = S.getState().project?.items.find((i) => i.id === target.id);
  if (!item) return;
  /** @type {{qty?: number, name?: string, card?: string, back?: string|null}} */
  const patch = {};
  const name = $("item-name").value.trim();
  const qty = Math.round(Number($("item-qty").value));
  const card = $("item-card").value.trim();
  if (name && name !== item.name) patch.name = name;
  if (qty !== item.qty) patch.qty = qty;
  if (card && card !== item.card) patch.card = card;
  if (target.back !== (item.back?.sha256 ?? null)) patch.back = target.back;
  if (Object.keys(patch).length) S.run(`item-${item.id}`, "Guardando carta…", () => S.patchItem(item.id, patch));
});

// ------------------------------------------------------------------ columna Salida

let filledFor = /** @type {string|null} */ (null);
let backsImage = /** @type {string|null} */ (null); // sha elegido cuando backs = "image"
let overBacksImage = /** @type {string|null} */ (null); // sha elegido cuando oversized_backs = "image"

/** Rellena el formulario desde el proyecto; solo al cambiar de proyecto (no pisa lo que se está editando). */
function fillSettings() {
  const { project, presets } = S.getState();
  if (!project || !presets || filledFor === project.id) return;
  filledFor = project.id;
  const s = project.settings;
  const pages = presets.pages.map((p) => p.name);
  if (!pages.includes(s.page)) pages.push(s.page);
  $("s-page").replaceChildren(...pages.map((p) => h("option", { value: p, selected: p === s.page }, p)));
  $("s-quality").value = s.quality;
  $("s-bleed").value = s.bleed_mm ?? "";
  $("s-gap").value = String(s.gap_mm);
  $("s-margin").value = String(s.margin_mm);
  $("s-cut").value = s.cut_lines;
  $("s-dx").value = String(s.offset_back_mm[0]);
  $("s-dy").value = String(s.offset_back_mm[1]);
  const mode = s.backs === "none" || s.backs === "auto" ? s.backs : "image";
  backsImage = mode === "image" ? s.backs : null;
  const overBacks = s.oversized_backs ?? "auto";
  const overMode = overBacks === "none" || overBacks === "auto" ? overBacks : "image";
  overBacksImage = overMode === "image" ? overBacks : null;
  $("s-over-backs").value = overMode;
  $("s-fill").checked = s.fill_mixed ?? true;
  for (const r of document.querySelectorAll('input[name="backs"]')) {
    /** @type {HTMLInputElement} */ (r).checked = /** @type {HTMLInputElement} */ (r).value === mode;
  }
  renderBacksPicker();
  renderOverBacksPicker();
  renderCalibration();
}

const num = (/** @type {string} */ id, /** @type {number} */ fallback) => {
  const v = $(id).value.trim();
  return v === "" ? fallback : Number(v);
};

/** @returns {RenderSettings} */
function readSettings() {
  const project = S.getState().project;
  const mode = /** @type {HTMLInputElement|null} */ (document.querySelector('input[name="backs"]:checked'))?.value ?? "auto";
  const bleed = $("s-bleed").value.trim();
  return {
    page: $("s-page").value,
    quality: $("s-quality").value,
    bleed_mm: bleed === "" ? null : Number(bleed),
    gap_mm: num("s-gap", 0),
    backs: mode === "image" ? (backsImage ?? "auto") : mode,
    oversized_backs: $("s-over-backs").value === "image" ? (overBacksImage ?? "auto") : $("s-over-backs").value,
    fill_mixed: $("s-fill").checked,
    offset_back_mm: [num("s-dx", 0), num("s-dy", 0)],
    cut_lines: $("s-cut").value,
    margin_mm: num("s-margin", 5),
    jpeg_quality: project?.settings.jpeg_quality ?? null,
    resample_dpi: project?.settings.resample_dpi ?? 360,
    sharpen: project?.settings.sharpen ?? 0,
  };
}

function renderBacksPicker() {
  const { project, looseImages } = S.getState();
  const mode = /** @type {HTMLInputElement|null} */ (document.querySelector('input[name="backs"]:checked'))?.value;
  $("backs-picker").hidden = mode !== "image";
  if (mode !== "image") return;
  const images = S.candidateImages(project, looseImages);
  if (backsImage && !images.some((i) => i.sha256 === backsImage)) {
    images.unshift({ sha256: backsImage, ext: "png", width: 1, height: 1, source_url: null });
  }
  renderPicker($("backs-images"), images, backsImage, (sha) => {
    backsImage = sha;
    renderBacksPicker();
    settingsChanged();
  });
}

function renderOverBacksPicker() {
  const { project, looseImages } = S.getState();
  const on = $("s-over-backs").value === "image";
  $("over-backs-picker").hidden = !on;
  if (!on) return;
  const images = S.candidateImages(project, looseImages);
  if (overBacksImage && !images.some((i) => i.sha256 === overBacksImage)) {
    images.unshift({ sha256: overBacksImage, ext: "png", width: 1, height: 1, source_url: null });
  }
  renderPicker($("over-backs-images"), images, overBacksImage, (sha) => {
    overBacksImage = sha;
    renderOverBacksPicker();
    settingsChanged();
  });
}

function renderCalibration() {
  const s = readSettings();
  const card = S.getState().project?.items.find((i) => !i.oversized)?.card ?? "mtg";
  $("calibration-link").href = urls.calibration({
    page: s.page,
    card,
    dx: s.offset_back_mm[0],
    dy: s.offset_back_mm[1],
    margin: s.margin_mm,
  });
}

let planTimer = 0;
function settingsChanged() {
  renderCalibration();
  printBar.settingsChanged();
  clearTimeout(planTimer);
  planTimer = window.setTimeout(() => {
    const mode = /** @type {HTMLInputElement|null} */ (document.querySelector('input[name="backs"]:checked'))?.value;
    if (mode === "image" && !backsImage) return; // falta elegir la imagen: no se guarda un "auto" por error
    if ($("s-over-backs").value === "image" && !overBacksImage) return;
    S.refreshPlan(readSettings());
  }, PLAN_DEBOUNCE_MS);
}

$("settings").addEventListener("input", (/** @type {Event} */ e) => {
  if (/** @type {HTMLInputElement} */ (e.target).name === "backs") renderBacksPicker();
  if (/** @type {HTMLElement} */ (e.target).id === "s-over-backs") renderOverBacksPicker();
  settingsChanged();
});
$("backs-upload").addEventListener("change", async () => {
  const res = await uploadFiles(filesFromInput($("backs-upload")), "back");
  if (!res?.images[0]) return;
  backsImage = res.images[0].sha256;
  renderBacksPicker();
  settingsChanged();
});

$("over-backs-upload").addEventListener("change", async () => {
  const res = await uploadFiles(filesFromInput($("over-backs-upload")), "back");
  if (!res?.images[0]) return;
  overBacksImage = res.images[0].sha256;
  renderOverBacksPicker();
  settingsChanged();
});

$("settings").addEventListener("submit", (/** @type {Event} */ e) => {
  e.preventDefault();
  if (S.isBusy("render")) return;
  const mode = /** @type {HTMLInputElement|null} */ (document.querySelector('input[name="backs"]:checked'))?.value;
  if (mode === "image" && !backsImage) {
    S.notify("Elige o sube la imagen del dorso común", "error");
    return;
  }
  if ($("s-over-backs").value === "image" && !overBacksImage) {
    S.notify("Elige o sube la imagen del dorso de los planos", "error");
    return;
  }
  const settings = readSettings();
  clearTimeout(planTimer);
  const cards = S.totalCards(S.getState().project);
  S.run("render", `Generando PDF (${plural(cards, "carta", "cartas")})…`, () => S.generate(settings));
});

const printBar = createPrintBar(
  {
    root: $("print-bar"),
    profile: $("print-profile"),
    steps: $("print-steps"),
    offset: $("print-offset"),
    note: $("print-note"),
    control: $("print-control"),
  },
  {
    projectId: () => S.getState().project?.id ?? null,
    offset: () => {
      const o = S.getState().project?.settings.offset_back_mm ?? [0, 0];
      return [o[0], o[1]];
    },
    applyOffset: ([dx, dy]) => {
      $("s-dx").value = String(dx);
      $("s-dy").value = String(dy);
      settingsChanged();
    },
    notify: (msg, kind) => S.notify(msg, kind),
  },
);

const preview = createPreview({
  root: $("preview"),
  tabs: $("preview-tabs"),
  pages: $("preview-pages"),
  zoom: $("preview-zoom"),
  zoomLabel: $("preview-zoom-label"),
  jump: $("preview-jump"),
  total: $("preview-total"),
  open: $("preview-open"),
  onKind: (kind) => printBar.setKind(kind),
});

function renderPreviewNote() {
  const { output, outputStale } = S.getState();
  const note = $("preview-note");
  note.hidden = !output;
  if (!output) return;
  const at = new Date(output.generatedAt).toLocaleString("es", { dateStyle: "short", timeStyle: "short" });
  note.textContent = outputStale ? `PDF del ${at}; el proyecto cambió después: vuelve a generar.` : `PDF del ${at}.`;
  note.classList.toggle("stale", outputStale);
}

// ------------------------------------------------------------------ arranque

S.subscribe((state) => {
  renderProjects();
  renderBusy();
  renderImportErrors();
  renderCards();
  renderPlan();
  fillSettings();
  renderItemDialog();
  if (!$("backs-picker").hidden) renderBacksPicker();
  if (!$("over-backs-picker").hidden) renderOverBacksPicker();
  preview.show(state.output);
  renderPreviewNote();
});

$("card-sizes").replaceChildren();
S.run("project", "Cargando…", async () => {
  await S.init();
  const presets = S.getState().presets;
  $("card-sizes").replaceChildren(
    ...(presets?.cards ?? []).map((c) => h("option", { value: c.name }, `${c.width_mm}×${c.height_mm} ${c.note}`)),
  );
});
