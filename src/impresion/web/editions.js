// Panel lateral del tablero: resumen, detalle de una carta con todas sus ediciones, o acciones para varias.
import { $, api, btn, dialog, empty, esc, icon, iconBtn, loading, notice, patch, plural, select, stepper, thumb, tick } from "./ui.js";
import { describe } from "./setup.js";
import { s } from "./state.js";
import { LEVELS, PAPERS, UNNAMED, count } from "./deck.js";
import { own, written } from "./design.js";
import { commit, persist, pick, selected } from "./board.js";

const LANGS = { en: "Inglés", es: "Español", any: "Todos los idiomas", ja: "Japonés", fr: "Francés", de: "Alemán", it: "Italiano", pt: "Portugués", ko: "Coreano", ru: "Ruso", zhs: "Chino simplificado", zht: "Chino tradicional" };
const STYLES = { all: "Todos los marcos", normal: "Marco normal", special: "Sin borde y especiales" };
const found = new Map();
let shown,
  timer,
  lang = "en",
  style = "all",
  words = "",
  list = [];

export function inspector() {
  const el = $(".inspector"),
    items = selected();
  if (!el) return;
  const mode = items.length === 1 ? items[0].id : items.length ? "many" : "none";
  if (mode === "none") {
    shown = null;
    return patch(el, summary());
  }
  if (mode === "many") {
    shown = null;
    return patch(el, many(items));
  }
  const item = items[0];
  const fresh = shown !== item.id + item.front.sha256;
  if (fresh || !$("#card", el)) {
    if (shown?.slice(0, item.id.length) !== item.id) words = "";
    shown = item.id + item.front.sha256;
    el.lastHtml = null;
    el.innerHTML = `<div id="card"></div><section id="editions" class="stack"></section>`;
    el.scrollTop = 0;
    clearTimeout(timer);
    timer = setTimeout(() => editions(item), 180);
  }
  patch($("#card", el), detail(item));
  const name = $("[name=cardname]", el);
  if (name) name.onchange = () => rename(item.id, name.value);
}
function summary() {
  const { items } = s.project;
  if (!items.length) return `<div class="stack">${btn("add", "Añadir cartas", "plus", "primary wide")}<p>Pega un enlace o una lista con Ctrl+V, o suelta archivos en una columna.</p></div>`;
  const row = (key) => {
    const mine = items.filter((i) => i.paper === key),
      plan = s.layout?.papers[key];
    if (!mine.length) return "";
    return `<div class="step"><div class="flex"><span class="papertag ${key}">${icon(PAPERS[key].icon)}</span><div class="grow"><b>${PAPERS[key].name}</b><small>${(key === "none" ? PAPERS.none.sheet : describe(key))}</small></div></div>
      <p>${plural(count(mine), "carta")}${plan && !plan.error ? ` en ${plural(plan.sheets.length, "hoja")}${plan.free ? `. ${plural(plan.free, "hueco")} por aprovechar` : ", sin huecos"}` : ""}.</p>
      ${plan?.error ? `<p class="bad">${esc(plan.error)}</p>` : ""}${btn("tab:" + key, "Ver hojas e imprimir", "arrow", "primary wide")}</div>`;
  };
  const low = items.filter((i) => i.paper !== "none" && s.layout?.quality[i.id]?.level === "baja");
  const none = !items.some((i) => i.paper !== "none");
  return `<div class="stack">${s.pending.length ? `<button type="button" class="warning wide pendingnote" data-action="pending">${icon("warn")}<span>${plural(s.pending.length, "carta pendiente", "cartas pendientes")} de encontrar</span></button>` : ""}
    ${row("glossy")}${row("plain")}${none ? "<p>Todo está en «Ya la tengo». Mueve algo a un papel para imprimirlo.</p>" : ""}
    ${low.length ? `<div class="step"><b>${plural(low.length, "imagen", "imágenes")} con poca resolución</b><p>Impresas se verán borrosas. Puedo buscar la misma edición en alta resolución.</p>${btn("better:low", "Buscar versión nítida", "search", "wide")}</div>` : ""}
    <details data-key="ayuda"><summary>Atajos</summary><dl class="summary"><div><dt>Mover</dt><dd>Arrastrar, o teclas 1, 2 y 3</dd></div><div><dt>Elegir varias</dt><dd>Mayús, Ctrl o Ctrl+A</dd></div><div><dt>Pegar un mazo</dt><dd>Ctrl+V</dd></div><div><dt>Deshacer</dt><dd>Ctrl+Z</dd></div><div><dt>Quitar</dt><dd>Supr</dd></div></dl></details></div>`;
}
function many(items) {
  const low = items.filter((i) => s.layout?.quality[i.id]?.level !== "nitida").length;
  return `<div class="stack"><h2>${plural(count(items), "carta")} seleccionadas</h2><p>Arrástralas a una columna o usa la barra inferior.</p>
    <div class="step"><b>Mejorar la imagen</b><p>${low ? `${plural(low, "carta")} por debajo de 300 ppp.` : "Todas tienen buena resolución."} Verás el antes y el después antes de cambiar nada.</p>
    ${btn("better:same", "Misma edición, más nítida", "search", "wide")}${btn("better:best", "La mejor edición disponible", "check", "wide")}</div>
    <div class="step"><b>Encaje</b>${btn("fitall:fill", "Llenar la carta", "", "wide")}${btn("fitall:whole", "Mostrarla completa", "", "wide")}</div></div>`;
}
function detail(item) {
  const q = s.layout?.quality[item.id];
  const all = s.project.items.filter((i) => i.paper === item.paper),
    at = all.findIndex((i) => i.id === item.id);
  const step = (d, label, symbol) => iconBtn("step:" + d, label, symbol).replace("<button", all[at + d] ? "<button" : "<button disabled");
  return `<div class="stack"><div class="between"><div class="flex">${step(-1, "Carta anterior", "prev")}<small>${at + 1} de ${all.length}</small>${step(1, "Carta siguiente", "next")}</div>${stepper("amount", item.qty, "Cantidad")}</div>
    <div class="portrait ${item.fit}"><img alt="${esc(item.name)}" src="/api/images/${item.front.sha256}">${item.back ? `<img alt="Dorso" src="${thumb(item.back.sha256)}">` : ""}</div>
    ${written(item) ? btn("rewrite:" + item.id, "Editar texto y dorso", "edit", "primary wide") : ""}
    <label>Nombre<input name="cardname" type="text" ${own(item) ? "" : 'list="cardnames"'} autocomplete="off" value="${item.name === UNNAMED ? "" : esc(item.name)}" placeholder="Escribe el nombre para ver sus ediciones"></label><datalist id="cardnames"></datalist>
    ${q ? `<details class="quality ${q.level}" data-key="calidad" ${q.level === "baja" ? "open" : ""}><summary><i class="mark ${q.level}">${LEVELS[q.level]}</i> ${q.dpi} ppp${q.cut ? ` · recorta ${String(q.cut).replace(".", ",")} %` : ""}</summary>
      <p>${advice(q, item)}</p></details>` : ""}
    <details data-key="ajustes"><summary>Encaje, tamaño y dorso</summary><div class="stack">
      <div class="flex">${btn("fit:fill", "Llenar", "", item.fit === "fill" ? "small current" : "small")}${btn("fit:whole", "Completa", "", item.fit === "whole" ? "small current" : "small")}${btn("trim", item.trim ? "No quitar sangrado" : "Quitar sangrado", "", item.trim ? "small current" : "small")}</div>
      <small>${item.fit === "fill" ? "Llenar cubre toda la carta y recorta lo mínimo." : "Completa no recorta nada: añade borde del mismo color."} «Quitar sangrado» recorta 3,2 mm por lado en archivos de imprenta.</small>
      <div class="flex wrap">${btn("edit:" + item.id, "Tamaño y dorso", "edit", "small")}${btn("replaceimage", "Usar otra imagen", "Fotos", "small")}</div></div></details></div>`;
}
function advice(q, item) {
  const size = `La imagen mide ${q.px.join(" × ")} px.`;
  if (q.bleeding) return `${size} Por su proporción parece traer sangrado de imprenta. ${btn("trim", "Quitar sangrado", "", "small")}`;
  if (q.level === "nitida") return `${size} Se imprime con todo el detalle.`;
  if (own(item)) return `${size} El archivo original tiene poca resolución para este tamaño.`;
  if (item.name === UNNAMED) return `${size} Escribe el nombre arriba y elige una edición para sustituirla por una nítida.`;
  return `${size} A este tamaño ${q.level === "baja" ? "se verá borrosa" : "pierde algo de detalle"}. Elige abajo una edición en alta resolución.`;
}

// ------------------------------------------------------------------ ediciones

async function editions(item, force) {
  const box = $("#editions");
  if (!box || selected()[0]?.id !== item.id) return;
  if (item.name === UNNAMED || own(item)) return void (box.innerHTML = "");
  const key = item.name + "|" + lang;
  if (!$("[name=lang]", box) || force) {
    box.innerHTML = `<div class="between"><h2>Ediciones</h2><small id="howmany"></small></div><div class="pair">${select("lang", "Idioma", LANGS, lang)}${select("style", "Marco", STYLES, style)}</div><input type="search" name="words" placeholder="Edición, año o número" aria-label="Buscar edición" value="${esc(words)}"><div class="arts small"></div>`;
    $("[name=lang]", box).onchange = (e) => {
      lang = e.target.value;
      editions(selected()[0], true);
    };
    $("[name=style]", box).onchange = (e) => {
      style = e.target.value;
      paint(item);
    };
    $("[name=words]", box).oninput = (e) => {
      words = e.target.value;
      paint(item);
    };
  }
  if (!found.has(key)) {
    $(".arts", box).innerHTML = loading("Buscando ediciones…");
    try {
      const result = await api(`editions?name=${encodeURIComponent(item.name)}&lang=${lang}`);
      found.set(key, result.prints);
    } catch (e) {
      if ($("#editions .arts")) $("#editions .arts").innerHTML = `<div class="warning">${esc(e.message)}${btn("reeditions", "Reintentar", "refresh", "small")}</div>`;
      return;
    }
  }
  if (selected()[0]?.id !== item.id || key !== selected()[0].name + "|" + lang) return;
  list = found.get(key);
  paint(item);
}
function paint(item) {
  const box = $("#editions .arts");
  if (!box) return;
  const q = words.trim().toLowerCase();
  const rows = list.filter(
    (c) => (style === "all" || c.special === (style === "special")) && (!q || `${c.set_name} ${c.set} ${c.collector_number} ${c.released_at}`.toLowerCase().includes(q)),
  );
  $("#howmany").textContent = plural(rows.length, "edición", "ediciones");
  box.innerHTML =
    rows
      .slice(0, 120)
      .map(
        (c) =>
          `<button type="button" data-action="useart:${esc(c.id)}" class="${c.id === item.source.scryfall_id ? "current" : ""}" title="${esc(c.set_name)}"><img loading="lazy" src="${esc(c.preview)}" alt=""><b>${esc(c.set_name)}</b><small>${esc(c.set.toUpperCase())} ${esc(c.collector_number)} · ${esc((c.released_at || "").slice(0, 4))}${c.lang === "en" ? "" : " · " + esc(LANGS[c.lang] || c.lang)}</small>${c.style ? `<small>${esc(c.style)}</small>` : ""}${c.highres ? "" : '<small class="bad">Baja resolución</small>'}</button>`,
      )
      .join("") || empty("search", "Sin ediciones", lang === "en" ? "Revisa el nombre: debe ser exacto." : "Prueba con otro idioma.");
}
function rename(id, value) {
  const name = value.trim();
  const item = s.project.items.find((i) => i.id === id);
  if (!name || !item || item.name === name) return;
  commit(s.project.items.map((i) => (i.id === id ? { ...i, name } : i)));
  editions(s.project.items.find((i) => i.id === id), true);
}
let suggest;
document.addEventListener("input", (e) => {
  if (e.target.name !== "cardname") return;
  clearTimeout(suggest);
  suggest = setTimeout(async () => {
    const q = e.target.value;
    if (q.length < 2) return;
    const r = await api("scryfall/autocomplete?q=" + encodeURIComponent(q)).catch(() => ({ names: [] }));
    const box = $("#cardnames");
    if (box) box.innerHTML = r.names.map((n) => `<option value="${esc(n)}">`).join("");
  }, 350);
});
const edit = (fn) => {
  const ids = new Set(s.selection);
  commit(s.project.items.map((i) => (ids.has(i.id) ? { ...i, ...fn(i) } : i)));
};
/** Cambiar ediciones en el servidor. Conserva papel, cantidad y posición; se puede deshacer. */
export async function useArt(choices) {
  await persist();
  const before = structuredClone(s.project);
  const project = await api("projects/" + s.project.id + "/art", { choices });
  s.undo.push(before);
  s.redo = [];
  s.project = project;
}
let offers = [];
export const actions = {
  step: (d) => {
    const item = selected()[0],
      all = s.project.items.filter((i) => i.paper === item.paper);
    const next = all[all.indexOf(item) + +d];
    if (next) pick([next.id]);
    $(`.card[data-id="${next?.id}"]`)?.scrollIntoView({ block: "nearest" });
  },
  amount: (d) => {
    const item = selected()[0],
      qty = Math.min(99, Math.max(1, item.qty + +d));
    if (qty !== item.qty) edit(() => ({ qty }));
  },
  fit: (fit) => edit(() => ({ fit })),
  fitall: (fit) => {
    edit(() => ({ fit }));
    notice(fit === "whole" ? "Se mostrarán completas, con borde" : "Llenarán la carta");
  },
  trim: () => edit((i) => ({ trim: !i.trim })),
  reeditions: () => editions(selected()[0], true),
  useart: async (id) => {
    const item = selected()[0];
    await useArt({ [item.id]: id });
    document.dispatchEvent(new CustomEvent("board"));
  },
  better: async (kind, ids) => {
    await persist();
    const items = kind === "low" ? s.project.items.filter((i) => s.layout.quality[i.id]?.level === "baja") : ids ? s.project.items.filter((i) => ids.includes(i.id)) : selected();
    dialog("Buscar imágenes más nítidas", loading(`Consultando ${plural(items.length, "carta")}…`));
    const mode = kind === "best" ? "best" : "same";
    const { proposals } = await api("projects/" + s.project.id + "/better", { ids: items.map((i) => i.id), mode });
    offers = proposals.filter((p) => p.card);
    const missing = proposals.length - offers.length;
    if (!offers.length)
      return dialog("Buscar imágenes más nítidas", `${empty("check", "No hay cambios que proponer", mode === "same" ? "Esas ediciones no tienen una imagen mejor, o a las cartas les falta el nombre y la edición." : "Ya usan la mejor imagen disponible, o les falta el nombre.")}<div class="actions end">${mode === "same" ? btn("better:best", "Probar con otra edición", "search") : ""}${btn("dismiss", "Cerrar", "", "primary")}</div>`);
    dialog(
      "Antes y después",
      `<p>${plural(offers.length, "carta")} con una imagen mejor.${missing ? ` ${missing} se quedan como están.` : ""} Nada cambia hasta que confirmes.</p>
      <div class="offers">${offers
        .map((p, n) => {
          const item = s.project.items.find((i) => i.id === p.id);
          return `<label class="offer"><input type="checkbox" name="offer${n}" checked><img loading="lazy" alt="Antes" src="${thumb(item.front.sha256)}">${icon("arrow")}<img loading="lazy" alt="Después" src="${esc(p.card.preview)}"><span><b>${esc(p.name)}</b><small>${esc(p.card.set_name)} · ${esc(p.card.collector_number)}</small><small>De ${p.dpi} a unos 300 ppp</small></span></label>`;
        })
        .join("")}</div><div class="actions end">${btn("dismiss", "Cancelar")}${btn("acceptart", "Cambiar las marcadas", "check", "primary")}</div>`,
    );
  },
  acceptart: async () => {
    const choices = Object.fromEntries(offers.filter((_, n) => tick("offer" + n)).map((p) => [p.id, p.card.id]));
    const n = Object.keys(choices).length;
    if (!n) throw Error("Marca al menos una carta.");
    dialog("Cambiando imágenes", loading(`Descargando ${plural(n, "carta")}…`));
    await useArt(choices);
    $("dialog").close();
    notice(plural(n, "carta mejorada", "cartas mejoradas"));
    document.dispatchEvent(new CustomEvent("board"));
  },
};
