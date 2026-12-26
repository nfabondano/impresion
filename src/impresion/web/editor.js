// Proyecto de cartas: lista, hojas y formato. Cada cambio se guarda y se puede deshacer.
import { mountSetup } from "./setup.js";
import {
  $, $$, api, btn, check, dialog, empty, esc, icon, iconBtn, input, loading, notice, plural, select, stepper, thumb, tick, val,
} from "./ui.js";
import { backs, formats, s } from "./state.js";
import { address, frame } from "./shell.js";
import { draw, preview } from "./panel.js";
import { simple } from "./runs.js";
import { count } from "./deck.js";
import { board, history, tabs, persist, resetFilter } from "./board.js";
import * as bringing from "./bring.js";

const path = () => "projects/" + s.project.id;
const pending = new Map();
let commit;

export function sizes(card) {
  const known = !!formats[card];
  return `${select("format", "Tamaño final", formats, known ? card : "custom")}<div id="custom" ${known ? "hidden" : ""}>${input("customsize", "Ancho x alto en mm", known ? "63x88" : card, "text")}</div>`;
}
export const formatFields = (f) =>
  `${sizes(f.card)}<div class="pair">${input("gap", "Separación (mm)", f.gap, "number", 'step=".5" min="0" max="20"')}${input("bleed", "Sangrado (mm)", f.bleed, "number", 'step=".1" min="0" max="5"')}</div>${select("backs", "Cartas de dos caras", backs, f.backs)}`;
const format = () => (val("format") === "custom" ? val("customsize") : val("format"));
export const fields = () => ({ card: format(), gap: +val("gap"), bleed: +val("bleed"), backs: val("backs") });

export async function openProject(id, tab = "board") {
  const project = await api("projects/" + id);
  let pending = [];
  try {
    pending = JSON.parse(localStorage["pendientes:" + id] || "[]");
  } catch {
    // Un registro ilegible solo pierde el recordatorio.
  }
  Object.assign(s, { project, pending, tab, layout: null, selection: new Set(), undo: [], redo: [], run: null, target: null, number: 1, face: 1, zoom: 1 });
  resetFilter();
  address("proyecto/" + id + (tab === "board" ? "" : "/" + tab));
  return editor();
}
function itemList() {
  const grid = localStorage.cards === "grid";
  return `<div class="items ${grid ? "asgrid" : ""}">${s.project.items
    .filter((i) => i.paper === s.tab)
    .map(
      (i) =>
        `<div class="item" data-name="${esc(i.name.toLowerCase())}"><button type="button" class="open" data-action="edit:${i.id}" title="${esc(i.name)}"><img loading="lazy" alt="" src="${thumb(i.front.sha256)}"><span>${esc(i.name)}${i.back ? "<small>Dos caras</small>" : ""}</span></button>${stepper("qty:" + i.id, i.qty, "Cantidad de " + i.name)}</div>`,
    )
    .join("")}</div>`;
}
export async function editor() {
  const scroll = $(".items")?.scrollTop || 0,
    filter = $(".left #filter")?.value || "",
    opened = $("#format")?.open;
  frame("Cartas", { wide: true, title: s.project.name });
  s.snap = null;
  const { settings: f, items, name } = s.project;
  if (s.tab !== "board" && !items.some((i) => i.paper === s.tab)) s.tab = "board";
  $("main").innerHTML = `<div class="edithead"><div class="flex grow">${iconBtn("nav:Cartas", "Volver a Cartas", "prev")}<h1>${esc(name)}</h1>${iconBtn("rename", "Cambiar nombre", "edit")}</div>
    <div class="tabs" role="tablist">${tabs()}</div>
    <div class="actions">${iconBtn("undo", "Deshacer (Ctrl+Z)", "undo")}${iconBtn("redo", "Rehacer (Ctrl+Y)", "redo")}${iconBtn("export", "Copiar o guardar la lista", "list")}${iconBtn("duplicate", "Duplicar proyecto", "copy")}<div id="download"></div>${btn("add", "Añadir", "plus", s.tab === "board" ? "primary" : "")}</div></div><div id="view"></div>`;
  history();
  if (s.tab === "board") return board();
  const mine = items.filter((i) => i.paper === s.tab),
    grid = localStorage.cards === "grid",
    plain = s.tab === "plain";
  $("#view").innerHTML = `<div class="editorgrid"><section class="panel left" aria-label="Cartas"><h2>${plural(count(mine), "carta")}</h2>
      <div class="flex"><input id="filter" type="search" placeholder="Buscar en el proyecto" aria-label="Buscar en el proyecto" value="${esc(filter)}">${iconBtn("view", grid ? "Ver como lista" : "Ver como cuadrícula", grid ? "list" : "grid")}</div>${itemList()}</section>
    <section class="stage" aria-label="Hojas">${loading("Preparando las hojas…")}</section>
    <section class="panel right" aria-label="Impresión"><div id="setup"></div><details id="format" ${opened ? "open" : ""}><summary><b>Formato</b><small>${esc((formats[f.default_card] || f.default_card).split(" · ")[0])} · separación ${plain ? f.plain_gap_mm : f.gap_mm} mm</small></summary>
      <div class="stack">${formatFields({ card: f.default_card, gap: f.gap_mm, bleed: f.bleed_mm, backs: f.back_mode })}${input("plaingap", "Separación en papel normal (mm)", f.plain_gap_mm, "number", 'step=".5" min="0" max="20"')}${check("numbers", "Numerar cartas y cortes fuera de la carta", f.numbers)}${check("marks", "Marcas de corte", f.cut_lines !== "none")}${check("mix", "Combinar tamaños en una hoja", f.fill_mixed)}${btn("apply", "Aplicar", "", "wide")}</div></details>
      <div id="print"></div></section></div>`;
  const apply = () => {
    const q = $("#filter").value.toLowerCase();
    $$(".item").forEach((el) => (el.hidden = !el.dataset.name.includes(q)));
  };
  mountSetup($("#setup"), s.tab, editor);
  $("#filter").oninput = apply;
  apply();
  $(".items").scrollTop = scroll;
  try {
    await preview(await api(path() + "/prepare?paper=" + s.tab, {}), true);
  } catch (e) {
    const stage = $(".stage");
    if (stage && !s.snap) stage.innerHTML = `<div class="empty-state">${icon("warn")}<b>No se pudieron preparar las hojas</b><p>${esc(e.message)}</p>${btn("retryprepare", "Reintentar", "refresh")}</div>`;
    else throw e;
  }
}
function stash() {
  s.undo.push(structuredClone(s.project));
  if (s.undo.length > 40) s.undo.shift();
  s.redo = [];
}
async function save(next) {
  const result = await api(path(), next, "PUT");
  stash();
  s.project = result;
  return editor();
}
/** Escribir las cantidades pendientes antes de cualquier otra operación del proyecto. */
export async function flush() {
  await persist();
  clearTimeout(commit);
  if (!pending.size || !s.project) return false;
  const next = structuredClone(s.project);
  for (const item of next.items) item.qty = pending.get(item.id) ?? item.qty;
  pending.clear();
  await save(next);
  return true;
}
export async function mutation(route, body) {
  const before = s.project.items.length;
  const output = await api(path() + route, body);
  stash();
  s.project = await api(path());
  if (s.project.items.length === before + 1) {
    const item = s.project.items.at(-1);
    // Una carta añadida desde una hoja va a ese papel y, si se pidió, a esa casilla.
    if (s.target || (s.tab !== "board" && item.paper !== s.tab)) {
      item.paper = s.tab === "board" ? item.paper : s.tab;
      item.target = s.target;
      s.project = await api(path(), s.project, "PUT");
    }
    if (s.wanted) bringing.found(s.wanted);
    if (s.tab === "board") s.selection = new Set([item.id]);
  }
  s.wanted = null;
  s.target = null;
  $("dialog").close();
  if (output.errors?.length) notice(output.errors.map((e) => e.message).join(" · "), { error: true });
  else if (output.added?.length) notice(plural(output.added.length, "carta añadida", "cartas añadidas"));
  return editor();
}
async function edit(id) {
  s.editing = id;
  s.target = null;
  const item = s.project.items.find((i) => i.id === id);
  const page = s.snap?.sheets.find((x) => x.slots.some((a) => a.id === id));
  if (page && page.n !== s.number) {
    s.number = page.n;
    s.face = 1;
    await draw();
  }
  dialog(
    item.name,
    `<div class="cardedit"><div class="faces"><img alt="Frente" src="${thumb(item.front.sha256)}">${item.back ? `<img alt="Dorso" src="${thumb(item.back.sha256)}">` : ""}</div>
      <div class="stack">${input("itemname", "Nombre", item.name, "text")}${input("qty", "Cantidad", item.qty, "number", "min=1 max=99")}${sizes(item.card)}</div></div>
    <div class="actions">${btn("art", "Cambiar arte", "search")}${btn("frontfile", "Usar otra imagen", "Fotos")}${btn("backfile", item.back ? "Cambiar dorso" : "Añadir dorso", "copy")}${item.back ? btn("plain", "Dorso en papel normal") + btn("unlink", "Quitar dorso") : ""}</div>
    <div class="actions">${btn("move:-1", "Mover antes", "prev")}${btn("move:1", "Mover después", "next")}</div>
    <div class="between">${btn("remove", "Quitar carta", "trash", "danger")}${btn("update", "Guardar", "", "primary")}</div>`,
  );
}
const add = () => {
  s.editing = null;
  return bringing.dialogAdd();
};
function searchDialog() {
  const name = s.wanted || s.project.items.find((i) => i.id === s.editing)?.name || "";
  dialog(
    s.editing ? "Elegir arte" : "Buscar una carta",
    `<div class="flex">${input("q", "Nombre de la carta", name, "search", 'list="suggestions" autofocus')}${btn("search", "Buscar", "search", "primary")}</div><datalist id="suggestions"></datalist><div class="arts"></div>`,
  );
  let delay;
  $("[name=q]").oninput = () => {
    clearTimeout(delay);
    delay = setTimeout(async () => {
      const q = $("[name=q]")?.value || "";
      if (q.length < 2) return;
      try {
        const r = await api("scryfall/autocomplete?q=" + encodeURIComponent(q));
        if ($("#suggestions")) $("#suggestions").innerHTML = r.names.map((n) => `<option value="${esc(n)}">`).join("");
      } catch (e) {
        notice(e.message, { error: true });
      }
    }, 400);
  };
}
export async function search() {
  $(".arts").innerHTML = loading("Buscando ediciones…");
  try {
    const { prints } = await api("scryfall/prints?name=" + encodeURIComponent(val("q")));
    $(".arts").innerHTML =
      prints
        .map(
          (c) =>
            `<button type="button" data-action="choose:${esc(c.id)}"><img loading="lazy" src="${esc(c.preview)}" alt=""><b>${esc(c.alias || c.name)}</b><small>${esc(c.set_name)} · ${esc(c.collector_number)} · ${esc(c.lang)}</small>${c.image_status === "highres_scan" ? "" : '<small class="bad">Baja resolución</small>'}</button>`,
        )
        .join("") || empty("search", "Sin resultados", "Prueba con el nombre en inglés.");
  } catch (e) {
    $(".arts").innerHTML = "";
    throw e;
  }
}
function pick_file(action) {
  const el = document.createElement("input");
  el.type = "file";
  el.multiple = ["files", "folder"].includes(action);
  if (action === "folder") el.webkitdirectory = true;
  if (action === "files") el.accept = "image/*,.pdf,.docx,.txt,.csv,.dek,.dec,.cod,.xml,.mwdeck,.tsv";
  el.onchange = () => document.dispatchEvent(new CustomEvent("work", { detail: () => upload([...el.files], action) }));
  el.click();
}
export async function upload(files, action = "files") {
  if (!files.length) return;
  if (action === "commonback") {
    const form = new FormData();
    form.append("file", files[0]);
    const result = await api(path() + "/backs", form);
    stash();
    s.project = result;
    return editor();
  }
  if (!["frontfile", "backfile"].includes(action)) return bringing.bring({ files });
  const data = new FormData();
  for (const f of files) data.append("files", f, f.webkitRelativePath || f.name);
  data.append("card", s.project.settings.default_card);
  data.append("role", "back");
  const r = await api(path() + "/import/files", data);
  if (!r.images.length) throw Error("Selecciona una imagen válida.");
  const next = structuredClone(s.project),
    item = next.items.find((i) => i.id === s.editing);
  if (action === "frontfile") {
    item.front = r.images[0];
    item.source = { type: "file" };
  } else item.back = r.images[0];
  $("dialog").close();
  return save(next);
}
export async function gridDialog(file) {
  s.gridFile = file;
  const data = new FormData();
  data.append("file", file);
  data.append("preview", "true");
  data.append("project", s.project.id);
  const g = await api("import/grid", data);
  dialog(
    "Recortar cartas de la página",
    `<p>Ajusta la cuadrícula hasta que cada recuadro cubra una carta.</p><div class="pair"><div id="gridpic"><img src="data:image/png;base64,${g.preview}" alt="Primera página"></div><div class="stack">${input("cols", "Columnas", g.cols)}${input("rows", "Filas", g.rows)}${input("margin_x", "Margen lateral (px)", 0)}${input("margin_y", "Margen vertical (px)", 0)}${input("spacing", "Separación (px)", 0)}</div></div>
    <div class="between">${btn("cutgrid", "Es un tablero: partirlo en hojas", "grid")}${btn("extract", "Importar recortes", "", "primary")}</div>`,
  );
  const drawGrid = () => {
    const picture = $("#gridpic");
    $$("div", picture).forEach((el) => el.remove());
    const [mx, my, gap, cols, rows] = ["margin_x", "margin_y", "spacing", "cols", "rows"].map((k) => +val(k));
    const w = (g.width - 2 * mx - gap * (cols - 1)) / cols,
      h = (g.height - 2 * my - gap * (rows - 1)) / rows;
    for (let i = 0; i < Math.min(225, cols * rows); i++) {
      const tile = document.createElement("div");
      const x = mx + (i % cols) * (w + gap),
        y = my + Math.floor(i / cols) * (h + gap);
      tile.style.cssText = `left:${(x * 100) / g.width}%;top:${(y * 100) / g.height}%;width:${(w * 100) / g.width}%;height:${(h * 100) / g.height}%`;
      picture.append(tile);
    }
  };
  $$("#modal input").forEach((e) => (e.oninput = drawGrid));
  drawGrid();
}
async function travel(from, to) {
  if (!from.length) return;
  const prior = await api(path(), from.at(-1), "PUT");
  from.pop();
  to.push(s.project);
  s.project = prior;
  s.selection.clear();
  return editor();
}
/** Copia editable del proyecto y la carta abierta en el diálogo. */
async function change(fn) {
  const next = structuredClone(s.project);
  const index = next.items.findIndex((i) => i.id === s.editing);
  fn(next, next.items[index], index);
  $("dialog").close();
  return save(next);
}
export const actions = {
  retryprepare: editor,
  ...bringing.actions,
  tab: async (tab) => {
    s.tab = tab;
    s.number = s.face = 1;
    address("proyecto/" + s.project.id + (tab === "board" ? "" : "/" + tab));
    return editor();
  },
  replaceimage: () => {
    [s.editing] = s.selection;
    return pick_file("frontfile");
  },
  view: () => {
    localStorage.cards = localStorage.cards === "grid" ? "list" : "grid";
    $(".items").classList.toggle("asgrid", localStorage.cards === "grid");
    const grid = localStorage.cards === "grid";
    $("[data-action=view]").outerHTML = iconBtn("view", grid ? "Ver como lista" : "Ver como cuadrícula", grid ? "list" : "grid");
  },
  undo: () => travel(s.undo, s.redo),
  redo: () => travel(s.redo, s.undo),
  duplicate: async () => {
    await openProject((await api(path() + "/duplicate", {})).id);
    notice("Proyecto duplicado");
  },
  rename: () =>
    dialog("Nombre del proyecto", input("name", "Nombre", s.project.name, "text", 'autofocus maxlength="200"') + `<div class="actions end">${btn("renamed", "Guardar", "", "primary")}</div>`),
  renamed: () => {
    const name = val("name").trim();
    if (!name) throw Error("Escribe el nombre del proyecto.");
    return change((p) => (p.name = name));
  },
  free: () => {
    s.number = s.snap.sheets.find((x) => x.slots.some((t) => !t.sha)).n;
    s.face = 1;
    return draw();
  },
  empty: (slot) => {
    s.target = [s.number, +slot];
    const linked = s.project.items.filter((i) => i.back);
    dialog(
      "Espacio libre",
      `<p>Aprovecha esta casilla con otra carta o con el dorso de una de dos caras.</p><div class="choices">${btn("tohole", "Añadir una carta", "plus")}${linked.map((i) => btn("insertback:" + i.id, "Dorso de " + i.name, "copy")).join("")}</div>`,
    );
  },
  tohole: add,
  add: () => {
    s.target = s.wanted = null;
    return add();
  },
  edit,
  art: searchDialog,
  addsearch: (name) => {
    s.editing = null;
    s.wanted = name || null;
    searchDialog();
    return name ? search() : undefined;
  },
  search,
  choose: (id) => mutation(s.editing ? "/items/" + s.editing + "/art" : "/add", { scryfall_id: id }),
  commonback: () => pick_file("commonback"),
  nocommonback: async () => {
    const result = await api(path() + "/backs", {});
    stash();
    s.project = result;
    return editor();
  },
  frontfile: () => pick_file("frontfile"),
  backfile: () => pick_file("backfile"),
  files: () => pick_file("files"),
  folder: () => pick_file("folder"),
  extract: async () => {
    const form = new FormData();
    form.append("project", s.project.id);
    form.append("file", s.gridFile);
    for (const k of ["cols", "rows", "margin_x", "margin_y"]) form.append(k, val(k));
    form.append("gap", val("spacing"));
    form.append("paper", s.bringPaper || "glossy");
    const known = new Set(s.project.items.map((i) => i.id));
    const output = await api("import/grid", form);
    stash();
    s.project = output;
    s.selection = new Set(output.items.filter((i) => !known.has(i.id)).map((i) => i.id));
    $("dialog").close();
    if (s.tab !== "board") s.tab = "board";
    await editor();
    return bringing.nextGrid();
  },
  plainback: async (id) => simple(await api(path() + "/prepare?back=" + id, {})),
  plain: async () => simple(await api(path() + "/prepare?back=" + s.editing, {})),
  update: () => {
    const next = { name: val("itemname").trim(), qty: +val("qty"), card: format(), oversized: format() === "oversized" };
    if (!(next.qty >= 1 && next.qty <= 99)) throw Error("La cantidad va de 1 a 99.");
    return change((p, item) => Object.assign(item, next));
  },
  move: (d) =>
    change((p, item, i) =>
      p.items.splice(Math.min(p.items.length - 1, Math.max(0, i + Number(d))), 0, ...p.items.splice(i, 1)),
    ),
  remove: async () => {
    const { name } = s.project.items.find((i) => i.id === s.editing);
    await change((p, item, i) => p.items.splice(i, 1));
    notice(`Quitaste ${name}`, { label: "Deshacer", run: () => travel(s.undo, s.redo) });
  },
  unlink: () => change((p, item) => Object.assign(item, { back: null, back_target: null })),
  insertback: (id) => {
    const target = s.target;
    s.target = null;
    return change((p) => (p.items.find((i) => i.id === id).back_target = target));
  },
  apply: () => {
    const f = fields();
    const mix = tick("mix"),
      marks = tick("marks"),
      numbers = tick("numbers"),
      plain = +val("plaingap");
    return change((p) => {
      const c = p.settings;
      if (c.default_card !== f.card)
        for (const i of p.items)
          if (i.card === c.default_card) Object.assign(i, { card: f.card, oversized: f.card === "oversized" });
      if (c.back_mode !== f.backs) p.items.forEach((i) => (i.back_target = null));
      Object.assign(c, { default_card: f.card, gap_mm: f.gap, bleed_mm: f.bleed, back_mode: f.backs, plain_gap_mm: plain, numbers, fill_mixed: mix, cut_lines: marks ? "marks" : "none" });
    });
  },
};
/** Las cantidades responden al instante; la hoja se recalcula cuando dejas de pulsar. */
export function quantity(id, delta, output) {
  const item = s.project.items.find((i) => i.id === id);
  const n = Math.min(99, Math.max(1, (pending.get(id) ?? item.qty) + +delta));
  pending.set(id, n);
  output.textContent = n;
  const button = $("[data-action=print]");
  if (button) button.disabled = true;
  clearTimeout(commit);
  commit = setTimeout(() => document.dispatchEvent(new CustomEvent("work", { detail: flush })), 700);
}
