// Traer cartas de cualquier fuente: una caja para enlaces, listas y archivos, y un resumen de lo que pasó.
import { $, $$, api, btn, dialog, esc, icon, notice, plural, segmented, val } from "./ui.js";
import { s } from "./state.js";
import { PAPERS } from "./deck.js";
import { editor, gridDialog, openProject } from "./editor.js";
import { show } from "./board.js";

let source, // lo último que se trajo, para pedir después lo que quedó fuera o señalar columnas
  grids = [];

const remember = () => {
  const key = "pendientes:" + s.project.id;
  s.pending.length ? (localStorage[key] = JSON.stringify(s.pending)) : localStorage.removeItem(key);
};
export function dialogAdd() {
  dialog(
    "Añadir cartas",
    `<label>Pega un enlace o una lista<textarea id="list" rows="6" autofocus placeholder="https://moxfield.com/decks/…&#10;1 Lightning Bolt (2x2) 117&#10;4 Island"></textarea></label>
    ${segmented("bringpaper", "Van a", { glossy: PAPERS.glossy.name, plain: PAPERS.plain.name }, s.tab === "plain" ? "plain" : "glossy")}
    <div class="between"><small>Después las repartes una por una.</small>${btn("import", "Traer cartas", "arrow", "primary")}</div>
    <div class="choices">${btn("files", "Elegir archivos", "Fotos")}${btn("folder", "Una carpeta", "folder")}${btn("addsearch", "Buscar por nombre", "search")}${btn("write", "Escribir una carta", "edit")}${btn("cutboard", "Partir un tablero", "grid")}</div>
    <details><summary>Qué puedo traer</summary><p><b>Enlaces:</b> Archidekt, Moxfield, MTGGoldfish, MTGTop8, EDHREC, CubeCobra, AetherHub, Deckstats, o una imagen.</p><p><b>Archivos:</b> Word, PDF, imágenes, texto, CSV de Archidekt, Moxfield, ManaBox, Deckbox y otros, Arena, MTGO <code>.dek</code>, Cockatrice <code>.cod</code>, EDHREC, MPC Autofill y mazos escritos en <code>.toml</code>.</p></details>`,
  );
}
/** Avance de la descarga mientras responde el servidor. */
async function tracked(id, task) {
  const box = $("#progress");
  const label = Object.assign(document.createElement("span"), { textContent: "Leyendo…" });
  ($("dialog").open ? $("#modal") : document.body).append(label);
  label.className = "tracking";
  label.setAttribute("role", "status");
  box.hidden = false;
  const poll = setInterval(async () => {
    const p = await api(`projects/${id}/import/progress`).catch(() => ({}));
    if (p.total) label.textContent = `Trayendo ${p.done} de ${p.total}`;
  }, 500);
  try {
    return await task;
  } finally {
    clearInterval(poll);
    label.remove();
  }
}
/** Enviar textos y archivos juntos. El servidor reconoce cada formato por su contenido. */
export async function bring({ files = [], text = "", paper, columns, outside } = {}) {
  if (!files.length && !text.trim()) throw Error("Pega un enlace o una lista.");
  paper ||= $("[name=bringpaper]:checked")?.value || (s.tab === "plain" ? "plain" : "glossy");
  s.bringPaper = paper;
  source = { files, text, paper };
  const data = new FormData();
  data.append("text", files.length ? "" : text);
  data.append("paper", paper);
  if (columns) data.append("columns", columns);
  if (outside) data.append("outside", "true");
  for (const f of files) data.append("files", f, f.webkitRelativePath || f.name);
  const before = s.project;
  const r = await tracked(before.id, api(`projects/${before.id}/import/any`, data));
  if (r.added.length) {
    s.undo.push(before);
    s.redo = [];
    s.project = r.project;
    s.selection = new Set();
  }
  const missing = r.problems.filter((p) => /Scryfall/.test(p.message));
  s.pending = [...s.pending, ...missing.filter((p) => !s.pending.some((q) => q.name === p.name))];
  remember();
  grids = files.filter((f) => r.grids.includes(f.webkitRelativePath || f.name));
  $("dialog").close();
  if (r.added.length) {
    if (s.target && r.added.length === 1) {
      s.project.items.at(-1).target = s.target;
      s.project = await api("projects/" + s.project.id, s.project, "PUT");
    } else s.tab = "board";
  }
  s.target = null;
  await editor();
  if (r.table) return tableDialog(r.table);
  report(r);
  if (grids.length && !$("dialog").open) return nextGrid();
  return r;
}
export const nextGrid = () => {
  const file = grids.shift();
  return file && gridDialog(file);
};
function report(r) {
  const added = new Set(r.added);
  const items = s.project.items.filter((i) => added.has(i.id));
  const low = items.filter((i) => ["word", "grid", "file"].includes(i.source.type) && s.layout?.quality[i.id]?.level === "baja" && i.source.set);
  const have = items.filter((i) => i.source.owned || i.source.label?.toLowerCase() === "have");
  const away = r.outside.reduce((n, x) => n + x.qty, 0);
  const sum = r.cards ? plural(r.cards, "carta añadida", "cartas añadidas") : "No se añadió ninguna carta";
  if (!(r.problems.length || r.notes.length || away || low.length || have.length)) return r.cards && notice(sum);
  const lines = (list, action) =>
    `<ul class="findings">${list.map((p) => `<li><div class="grow"><b>${esc(p.name || "Línea " + p.line)}</b><small>${esc(p.message)}</small></div>${action && /Scryfall/.test(p.message) ? btn("addsearch:" + p.name, "Buscar", "search", "small") : ""}</li>`).join("")}</ul>`;
  s.lowIds = low.map((i) => i.id);
  dialog(
    sum,
    `${r.problems.length ? `<section class="step"><b>${icon("warn")} ${plural(r.problems.length, "cosa por revisar", "cosas por revisar")}</b>${lines(r.problems, true)}</section>` : ""}
    ${low.length ? `<section class="step"><b>${plural(low.length, "imagen", "imágenes")} con poca resolución</b><p>El archivo indica su edición. Puedo usar la misma en alta resolución.</p>${btn("betterlow", "Ver antes y después", "search", "wide")}</section>` : ""}
    ${away ? `<section class="step"><b>${plural(away, "carta")} fuera del mazo</b><p>${esc(r.outside.slice(0, 6).map((x) => x.name).join(", "))}${r.outside.length > 6 ? "…" : ""}</p>${btn("bringoutside", "Añadirlas también", "plus", "wide")}</section>` : ""}
    ${have.length ? `<section class="step"><b>${plural(have.length, "carta marcada", "cartas marcadas")} como tuyas en el origen</b><p>Revísalas para pasarlas a «Ya la tengo».</p>${btn("showowned", "Verlas en el tablero", "arrow", "wide")}</section>` : ""}
    ${r.notes.length ? `<details class="step"><summary>${plural(r.notes.length, "edición distinta", "ediciones distintas")} de la pedida</summary>${lines(r.notes)}</details>` : ""}
    <div class="actions end">${btn("dismiss", "Ir al tablero", "arrow", "primary")}</div>`,
  );
}
function tableDialog(table) {
  const width = Math.max(...table.rows.map((r) => r.length));
  dialog(
    "¿Qué hay en cada columna?",
    `<p>El archivo no trae títulos conocidos. Señala al menos la columna del nombre.</p><div class="tablebox"><table><thead><tr>${Array.from({ length: width }, (_, n) => `<th><select name="col${n}" aria-label="Columna ${n + 1}">${Object.entries(table.columns).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></th>`).join("")}</tr></thead>
    <tbody>${table.rows.map((r) => `<tr>${Array.from({ length: width }, (_, n) => `<td>${esc(r[n] ?? "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
    <div class="actions end">${btn("dismiss", "Cancelar")}${btn("bringtable", "Traer cartas", "arrow", "primary")}</div>`,
  );
}
/** Desde Inicio: crear el proyecto con el nombre del mazo. Si no se trae nada, no queda un proyecto vacío. */
export async function homeBring({ files = [], text = "" }) {
  if (!files.length && !text.trim()) throw Error("Pega un enlace o una lista, o suelta un archivo.");
  const name = files.length ? files[0].name.replace(/\.[^.]+$/, "") : "Mazo nuevo";
  const { id } = await api("projects", { name });
  const place = location.hash;
  try {
    await openProject(id);
    const r = await bring({ files, text, paper: "glossy" });
    if (r?.title && r.title !== name) {
      s.project = await api("projects/" + id, { ...s.project, name: r.title.slice(0, 200) }, "PUT");
      $(".edithead h1").textContent = s.project.name;
      document.title = s.project.name + " · Impresión";
      s.undo.forEach((p) => (p.name = s.project.name));
    }
  } catch (e) {
    const now = await api("projects/" + id).catch(() => null);
    if (now && !now.items.length) {
      await api("projects/" + id, undefined, "DELETE");
      document.dispatchEvent(new CustomEvent("leave", { detail: place }));
    }
    throw e;
  }
}
/** Una carta pendiente ya se encontró a mano. */
export function found(name) {
  s.pending = s.pending.filter((p) => p.name !== name);
  remember();
}
async function exportList() {
  const kind = val("listkind"),
    scope = val("listscope");
  const query = scope === "pick" ? "&ids=" + [...s.selection].join(",") : scope === "all" ? "" : "&paper=" + scope;
  s.list = await api(`projects/${s.project.id}/list?kind=${kind}${query}`);
  $("#listtext").value = s.list.text;
  $("#listcount").textContent = plural(s.list.count, "carta");
}
export const actions = {
  import: () => bring({ text: $("#list").value }),
  bringoutside: async () => {
    const r = await bring({ ...source, outside: true });
    show("");
    return r;
  },
  bringtable: () => bring({ ...source, columns: $$("[name^=col]", $("#modal")).map((el) => el.value).join(",") }),
  showowned: () => {
    $("dialog").close();
    show("tengo");
    return editor();
  },
  pending: () =>
    dialog(
      "Cartas pendientes",
      `<p>No están en Scryfall con ese nombre exacto. Búscalas a mano o descártalas.</p><ul class="findings">${s.pending.map((p, n) => `<li><b class="grow">${esc(p.name)}</b>${btn("addsearch:" + p.name, "Buscar", "search", "small")}${btn("forget:" + n, "Descartar", "", "small")}</li>`).join("")}</ul><div class="actions end">${btn("dismiss", "Cerrar", "", "primary")}</div>`,
    ),
  forget: (n) => {
    s.pending.splice(+n, 1);
    remember();
    document.dispatchEvent(new CustomEvent("board"));
    return s.pending.length ? actions.pending() : $("dialog").close();
  },
  export: async () => {
    const scopes = { all: "Todo el proyecto", glossy: "Papel brillante", plain: "Papel normal", none: "Ya la tengo", ...(s.selection.size ? { pick: "La selección" } : {}) };
    dialog(
      "Copiar o guardar la lista",
      `${segmented("listkind", "Formato", { texto: "Texto", csv: "CSV", arena: "Arena", dek: "MTGO" }, "texto")}${segmented("listscope", "Cartas", scopes, "all")}
      <label>Lista<textarea id="listtext" rows="9" readonly></textarea></label><div class="between"><small id="listcount"></small><div class="actions">${btn("copylist", "Copiar", "copy")}${btn("savelist", "Guardar archivo", "save", "primary")}</div></div>`,
    );
    $$("#modal [type=radio]").forEach((el) => (el.onchange = () => exportList().catch((e) => notice(e.message, { error: true }))));
    return exportList();
  },
  copylist: async () => {
    $("#listtext").select();
    await navigator.clipboard.writeText(s.list.text);
    notice("Lista copiada");
  },
  savelist: () => {
    const url = URL.createObjectURL(new Blob([s.list.text], { type: "text/plain" }));
    Object.assign(document.createElement("a"), { href: url, download: `${s.project.name.replace(/[\\/:*?"<>|]/g, " ")}.${s.list.extension}` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  },
};
