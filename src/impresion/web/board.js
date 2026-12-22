// Tablero «Repartir»: qué va en papel brillante, qué en papel normal y qué no se imprime.
import { $, $$, api, btn, esc, icon, iconBtn, notice, patch, plural, stepper, thumb } from "./ui.js";
import { describe } from "./setup.js";
import { s } from "./state.js";
import { LEVELS, PAPERS, assign, count, filters, matches, move, places, split } from "./deck.js";
import { inspector } from "./editions.js";

export const TYPE = "application/x-cartas";
const path = () => "projects/" + s.project.id;
const cards = new Map(); // elemento de cada carta: se mueve, no se vuelve a crear
let last = null,
  filter = "",
  query = "",
  saving = Promise.resolve(),
  dirty = false,
  timer,
  part = 0;

export const selected = () => s.project.items.filter((i) => s.selection.has(i.id));
const visible = () => s.project.items.filter((i) => matches(i, query, filter, s.layout?.quality));

export const tabs = () =>
  Object.entries({ board: "Repartir", glossy: "Hojas brillantes", plain: "Hojas normales" })
    .map(([key, label]) => {
      const n = key === "board" ? 0 : count(s.project.items.filter((i) => i.paper === key));
      if (key !== "board" && !n && s.tab !== key) return "";
      return `<button type="button" role="tab" data-action="tab:${key}" aria-selected="${s.tab === key}">${label}${n ? ` <small>${n}</small>` : ""}</button>`;
    })
    .join("");

export function board() {
  cards.clear();
  $("#view").innerHTML = `<div class="boardgrid"><section class="board" aria-label="Repartir cartas">
      <div class="boardtools"><input id="filter" type="search" placeholder="Buscar carta" aria-label="Buscar carta" value="${esc(query)}"><div id="filters"></div><div id="matched"></div></div>
      <div class="columns">${Object.entries(PAPERS)
        .map(
          ([key, p]) =>
            `<section class="column" data-paper="${key}" aria-label="${p.name}"><header><span class="papertag ${key}">${icon(p.icon)}</span><div class="grow"><h2>${p.name}</h2><small></small></div>${iconBtn("pickall:" + key, "Seleccionar toda la columna", "list")}</header><div class="cards"></div></section>`,
        )
        .join("")}</div>
      <div class="selectbar" role="toolbar" aria-label="Selección" hidden></div></section>
    <section class="panel right inspector" aria-label="Detalle"></section></div>`;
  $("#filter").oninput = (e) => {
    query = e.target.value;
    refresh();
  };
  refresh();
  return measure();
}
/** Hojas, huecos y calidad. El servidor los calcula sin crear imágenes. */
export async function measure() {
  const { id } = s.project;
  const layout = await api(path() + "/layout");
  if (s.project?.id !== id || s.tab !== "board") return;
  s.layout = layout;
  refresh();
}
function element(item) {
  let el = cards.get(item.id);
  if (!el) {
    el = document.createElement("div");
    el.className = "card";
    el.dataset.id = item.id;
    el.draggable = true;
    el.tabIndex = 0;
    el.setAttribute("role", "option");
    el.innerHTML = '<div class="art"><img loading="lazy" decoding="async" alt=""><b class="qty"></b><i class="mark"></i><span class="spot"></span></div><span class="name"></span>';
    cards.set(item.id, el);
  }
  const q = s.layout?.quality[item.id];
  const state = [item.name, item.qty, item.front.sha256, !!item.back, q?.level, el.spot].join("|");
  if (el.state !== state) {
    el.state = state;
    const src = thumb(item.front.sha256),
      img = $("img", el);
    if (!img.src.endsWith(src)) img.src = src;
    $(".name", el).textContent = item.name;
    $(".qty", el).textContent = item.qty > 1 ? "×" + item.qty : "";
    const mark = $(".mark", el);
    mark.className = "mark " + (q?.level || "");
    mark.textContent = q && q.level !== "nitida" ? LEVELS[q.level] : "";
    el.title = `${item.name}${item.back ? " · Dos caras" : ""}${q ? ` · ${q.dpi} ppp` : ""}`;
    el.classList.toggle("double", !!item.back);
    $(".spot", el).textContent = el.spot || "";
  }
  return el;
}
export function refresh() {
  if (s.tab !== "board" || !$(".board")) return;
  const { items } = s.project;
  const known = new Set(items.map((i) => i.id));
  s.selection.forEach((id) => known.has(id) || s.selection.delete(id));
  const shown = new Set(visible().map((i) => i.id));
  for (const key of Object.keys(PAPERS)) {
    const column = $(`.column[data-paper=${key}]`),
      mine = items.filter((i) => i.paper === key),
      plan = s.layout?.papers[key];
    const where = plan ? places(plan.sheets) : {};
    const list = $(".cards", column);
    const elements = mine.map((item) => {
      const el = element(item);
      const spots = where[item.id] || [];
      const spot = spots.length > 1 ? `${spots[0]} +${spots.length - 1}` : spots[0] || "";
      if ($(".spot", el).textContent !== spot) $(".spot", el).textContent = el.spot = spot;
      el.hidden = !shown.has(item.id);
      const on = s.selection.has(item.id);
      el.classList.toggle("on", on);
      el.setAttribute("aria-selected", on);
      return el;
    });
    if (!elements.length) list.innerHTML = `<p class="hollow">${key === "none" ? "Suelta aquí lo que ya tienes y no quieres imprimir." : `Suelta aquí lo que va en ${PAPERS[key].name.toLowerCase()}.`}</p>`;
    else if (list.children.length !== elements.length || elements.some((el, i) => list.children[i] !== el)) list.replaceChildren(...elements);
    const n = count(mine);
    $("small", column).textContent =
      key === "none" || !n
        ? n ? plural(n, "carta") : (key === "none" ? PAPERS.none.sheet : describe(key))
        : plural(n, "carta") + (plan?.error ? "" : plan ? ` · ${plural(plan.sheets.length, "hoja")}${plan.free ? ` · ${plural(plan.free, "hueco")}` : ""}` : "");
  }
  for (const [id, el] of cards) if (!known.has(id)) (el.remove(), cards.delete(id));
  tools(shown.size);
  patch($(".tabs"), tabs());
  bar();
  inspector();
}
function tools(n) {
  const box = $("#filters");
  const groups = filters(s.project.items, s.layout?.quality);
  const html = groups.length
    ? `<select aria-label="Filtrar cartas" id="kind"><option value="">Todas las cartas</option>${groups
        .map(([name, list]) => `<optgroup label="${name}">${list.map((o) => `<option value="${esc(o.key)}" ${o.key === filter ? "selected" : ""}>${esc(o.label)} (${o.n})</option>`).join("")}</optgroup>`)
        .join("")}</select>`
    : "";
  if (box.lastHtml !== html) {
    box.innerHTML = box.lastHtml = html;
    if ($("#kind"))
      $("#kind").onchange = (e) => {
        filter = e.target.value;
        refresh();
      };
  }
  if (filter && !groups.some(([, list]) => list.some((o) => o.key === filter))) {
    filter = "";
    return refresh();
  }
  const active = filter || query.trim();
  $("#matched").innerHTML = active ? (n ? btn("pickshown", `Seleccionar ${n}`, "check", "small") : "<small>Ninguna coincide</small>") + btn("clearfilter", "Quitar filtro", "", "link") : "";
}
function bar() {
  const el = $(".selectbar"),
    items = selected();
  el.hidden = !items.length;
  if (!items.length) return;
  const one = items.length === 1 && items[0].qty > 1 ? items[0] : null;
  if (!one || part >= one.qty) part = 0; // cero: todas
  const n = count(items);
  el.innerHTML = `<b>${plural(n, "carta")}</b>${one ? `<div class="flex"><small>Mover</small>${stepper("part", part || one.qty, "Copias que se mueven")}<small>de ${one.qty}</small></div>` : ""}
    <div class="flex papers">${Object.entries(PAPERS)
      .map(([key, p]) => btn("assign:" + key, p.short, p.icon, items.every((i) => i.paper === key) ? "small current" : "small").replace("<button", `<button title="Tecla ${p.key}"`))
      .join("")}</div>
    ${iconBtn("drop", "Quitar del proyecto (Supr)", "trash")}${iconBtn("unpick", "Quitar la selección (Esc)", "plus", "turn")}`;
}

// ------------------------------------------------------------------ cambios

/** Se ve al instante y se guarda una vez por gesto. Todo pasa por aquí para poder deshacerlo. */
export function commit(items) {
  s.undo.push(structuredClone(s.project));
  if (s.undo.length > 40) s.undo.shift();
  s.redo = [];
  s.project = { ...s.project, items };
  dirty = true;
  refresh();
  history();
  clearTimeout(timer);
  timer = setTimeout(() => persist().catch(() => {}), 350);
}
export function history() {
  const undo = $("[data-action=undo]"),
    redo = $("[data-action=redo]");
  if (undo) undo.disabled = !s.undo.length;
  if (redo) redo.disabled = !s.redo.length;
}
/** Escribir lo pendiente. Las demás operaciones esperan a que termine. */
export function persist() {
  clearTimeout(timer);
  saving = saving
    .catch(() => {})
    .then(async () => {
      if (!dirty || !s.project) return;
      dirty = false;
      const { id } = s.project;
      try {
        await api("projects/" + id, s.project, "PUT");
        if (s.project?.id === id) await measure();
      } catch (e) {
        if (s.project?.id === id) {
          s.project = await api("projects/" + id);
          refresh();
        }
        notice("No se guardó el último cambio. " + e.message, { error: true });
        throw e;
      }
    });
  return saving;
}
function put(paper) {
  const items = selected();
  if (!items.length) return;
  const one = items.length === 1 ? items[0] : null;
  const partial = one && part && part < one.qty;
  if (items.every((i) => i.paper === paper) && !partial) return;
  if (partial) {
    const id = crypto.randomUUID().replaceAll("-", "");
    commit(split(s.project.items, one.id, part, paper, id));
    pick([id]);
  } else commit(assign(s.project.items, items.map((i) => i.id), paper));
  part = 0;
}
export function pick(ids, keep = false) {
  if (!keep) s.selection.clear();
  ids.forEach((id) => s.selection.add(id));
  part = 0;
  last = ids.at(-1) ?? last;
  refresh();
}
function drop() {
  const items = selected();
  if (!items.length) return;
  const ids = new Set(items.map((i) => i.id));
  commit(s.project.items.filter((i) => !ids.has(i.id)));
  notice(`Quitaste ${items.length === 1 ? items[0].name : plural(items.length, "carta")}`, { label: "Deshacer", run: () => document.dispatchEvent(new CustomEvent("work", { detail: "undo" })) });
}
export const actions = {
  pickall: (paper) => {
    const ids = visible().filter((i) => i.paper === paper).map((i) => i.id);
    const all = ids.length && ids.every((id) => s.selection.has(id));
    pick(all ? [] : ids);
  },
  pickshown: () => pick(visible().map((i) => i.id)),
  clearfilter: () => {
    filter = query = "";
    $("#filter").value = "";
    refresh();
  },
  assign: put,
  drop,
  unpick: () => pick([]),
  part: (d) => {
    const { qty } = selected()[0];
    part = Math.min(qty, Math.max(1, (part || qty) + +d));
    bar();
  },
};
/** Ver una categoría concreta desde otro sitio, por ejemplo el resumen de una importación. */
export function show(key) {
  filter = key;
  query = "";
}
export function resetFilter() {
  filter = query = "";
  part = 0;
  last = null;
}

// ------------------------------------------------------------------ gestos

const cardOf = (e) => (s.tab === "board" ? e.target.closest?.(".card") : null);
document.addEventListener("click", (e) => {
  const el = cardOf(e);
  if (!el) {
    if (e.target.matches?.(".cards,.columns,.hollow") && s.selection?.size) pick([]);
    return;
  }
  const { id } = el.dataset;
  if (e.shiftKey && last) {
    const order = Object.keys(PAPERS).flatMap((p) => visible().filter((i) => i.paper === p).map((i) => i.id));
    const [a, b] = [order.indexOf(last), order.indexOf(id)].sort((x, y) => x - y);
    if (a >= 0) return pick(order.slice(a, b + 1), true);
  }
  if (e.ctrlKey || e.metaKey || (e.pointerType === "touch" && s.selection.size)) {
    s.selection.has(id) ? s.selection.delete(id) : s.selection.add(id);
    last = id;
    part = 0;
    return refresh();
  }
  pick(s.selection.size === 1 && s.selection.has(id) ? [] : [id]);
});
document.addEventListener("dragstart", (e) => {
  const el = cardOf(e);
  if (!el) return;
  if (!s.selection.has(el.dataset.id)) pick([el.dataset.id]);
  e.dataTransfer.setData(TYPE, "1");
  e.dataTransfer.effectAllowed = "move";
  const n = count(selected());
  if (n > 1) {
    const ghost = Object.assign(document.createElement("div"), { className: "ghost", textContent: plural(n, "carta") });
    document.body.append(ghost);
    e.dataTransfer.setDragImage(ghost, 20, 20);
    setTimeout(() => ghost.remove());
  }
  requestAnimationFrame(() => document.body.classList.add("moving"));
});
const clear = () => $$(".over,.before").forEach((el) => el.classList.remove("over", "before"));
document.addEventListener("dragend", () => {
  document.body.classList.remove("moving");
  clear();
});
/** Carta delante de la que caería lo que se arrastra, leyendo la cuadrícula en orden de lectura. */
function anchor(column, x, y) {
  return $$(".card:not([hidden])", column).find((el) => {
    const r = el.getBoundingClientRect();
    return y < r.top || (y < r.bottom && x < r.left + r.width / 2);
  });
}
document.addEventListener("dragover", (e) => {
  const column = e.target.closest?.(".column");
  clear();
  if (!column) return;
  column.classList.add("over");
  if (e.dataTransfer.types.includes(TYPE)) {
    e.dataTransfer.dropEffect = "move";
    anchor(column, e.clientX, e.clientY)?.classList.add("before");
  }
});
document.addEventListener("drop", (e) => {
  const column = e.target.closest?.(".column");
  if (!column || !e.dataTransfer.types.includes(TYPE)) return clear();
  const before = anchor(column, e.clientX, e.clientY)?.dataset.id || null;
  clear();
  const one = selected().length === 1 ? selected()[0] : null;
  if (one && part && part < one.qty && column.dataset.paper !== one.paper) return put(column.dataset.paper);
  commit(move(s.project.items, [...s.selection], column.dataset.paper, before));
});
export function key(e) {
  if (s.tab !== "board" || !$(".board")) return false;
  const paper = Object.keys(PAPERS).find((p) => PAPERS[p].key === e.key);
  const focused = document.activeElement?.closest?.(".card");
  if (paper && s.selection.size && !e.ctrlKey && !e.altKey) put(paper);
  else if (e.key === "Escape" && s.selection.size) pick([]);
  else if (e.ctrlKey && e.key.toLowerCase() === "a") pick(visible().map((i) => i.id));
  else if (["Delete", "Backspace"].includes(e.key) && s.selection.size) drop();
  else if (focused && [" ", "Enter"].includes(e.key)) pick([focused.dataset.id], e.ctrlKey || e.key === " ");
  else if (focused && e.key.startsWith("Arrow")) {
    const all = $$(".column").flatMap((c) => $$(".card:not([hidden])", c));
    const row = Math.max(1, Math.round(focused.parentElement.clientWidth / focused.offsetWidth - 0.4));
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -row, ArrowDown: row }[e.key];
    all[Math.max(0, Math.min(all.length - 1, all.indexOf(focused) + step))]?.focus();
  } else return false;
  e.preventDefault();
  return true;
}
