// Piezas compartidas de la interfaz: selectores, campos, avisos, diálogos y llamadas a la API.
const icons = {
  Inicio: "M3 10 12 3l9 7v11h-6v-7H9v7H3Z",
  Cartas: "M8 3h12v17H8z M5 6 2 7l3 15 10-1 M12 8l2-2 2 2-2 2z",
  Documentos: "M5 3h9l5 5v13H5z M14 3v6h5M9 13h6m-6 4h5",
  Fotos: "M3 4h18v16H3zM3 17l6-6 5 5 3-3 4 4 M17 8a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0",
  Juegos: "M4 4h16v16H4zM8.5 8.5h.01M15.5 8.5h.01M12 12h.01M8.5 15.5h.01M15.5 15.5h.01",
  Historial: "M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2",
  Impresora: "M6 8V3h12v5M6 18H2V8h20v10h-4 M6 14h12v7H6zM17 11h1",
  Ajustes:
    "M3 6h4m5 0h9M3 17h10m5 0h3M7 6a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M13 17a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0",
  moon: "M20 15A9 9 0 0 1 9 4 9 9 0 1 0 20 15Z",
  sun: "M12 3V1m0 22v-2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0",
  plus: "M12 5v14M5 12h14",
  next: "M9 5l7 7-7 7",
  prev: "M15 5l-7 7 7 7",
  arrow: "M5 12h14m-6-6 6 6-6 6",
  open: "M6 18 18 6M7 6h11v11",
  undo: "M4 10h10a6 6 0 0 1 0 12M9 5l-5 5 5 5",
  redo: "M20 10H10a6 6 0 0 0 0 12M15 5l5 5-5 5",
  save: "M5 17v4h14v-4M12 3v13l-5-5m5 5 5-5",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M16 16l5 5",
  minus: "M5 12h14",
  check: "M5 13l4 4L19 7",
  warn: "M12 3 2 20h20zM12 10v4m0 3v.01",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6m4-6v6",
  copy: "M9 9h11v12H9zM5 15H4V3h11v2",
  refresh: "M20 11a8 8 0 0 0-14-4L3 10m0-6v6h6M4 13a8 8 0 0 0 14 4l3-3m0 6v-6h-6",
  upload: "M5 17v4h14v-4M12 16V3M7 8l5-5 5 5",
  grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  drag: "M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01",
  up: "M12 19V5m-6 6 6-6 6 6",
  down: "M12 5v14m-6-6 6 6 6-6",
  edit: "M4 20h4L19 9l-4-4L4 16z",
  money: "M12 2v20m5-16H9a3 3 0 0 0 0 6h6a3 3 0 0 1 0 6H7",
  folder: "M2 5h8l2 3h10v12H2z M2 11h20",
  fit: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  pause: "M8 5v14M16 5v14",
  play: "M7 4l13 8-13 8z",
};

export const $ = (s, root = document) => root.querySelector(s);
export const $$ = (s, root = document) => [...root.querySelectorAll(s)];
export const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
export const icon = (n) => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[n]}"/></svg>`;
export const money = (n) =>
  new Intl.NumberFormat("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 }).format(n);
export const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
export const thumb = (sha) => "/api/images/" + sha + "/thumb";
export const btn = (id, name, symbol = "", cls = "") =>
  `<button type="button" class="${cls}" data-action="${esc(id)}">${symbol ? icon(symbol) : ""}<span>${esc(name)}</span></button>`;
export const iconBtn = (id, name, symbol, cls = "") =>
  `<button type="button" class="icon ${cls}" data-action="${esc(id)}" title="${esc(name)}" aria-label="${esc(name)}">${icon(symbol)}</button>`;
export const input = (name, label, value, type = "number", extra = "") =>
  `<label>${esc(label)}<input name="${name}" type="${type}" value="${esc(value)}" ${extra}></label>`;
export const check = (name, label, yes = false) =>
  `<label class="check"><input type="checkbox" name="${name}" ${yes ? "checked" : ""}><span>${esc(label)}</span></label>`;
export const select = (name, label, choices, value) =>
  `<label>${esc(label)}<select name="${name}">${Object.entries(choices)
    .map(([k, v]) => `<option value="${esc(k)}" ${k === String(value) ? "selected" : ""}>${esc(v)}</option>`)
    .join("")}</select></label>`;
export const segmented = (name, label, choices, value) =>
  `<fieldset class="segmented"><legend>${esc(label)}</legend><div>${Object.entries(choices)
    .map(
      ([k, v]) =>
        `<label><input type="radio" name="${name}" value="${esc(k)}" ${k === String(value) ? "checked" : ""}><span>${esc(v)}</span></label>`,
    )
    .join("")}</div></fieldset>`;
export const stepper = (id, value, name) =>
  `<div class="stepper" role="group" aria-label="${esc(name)}">${iconBtn(id + ":-1", "Una menos", "minus")}<output>${value}</output>${iconBtn(id + ":1", "Una más", "plus")}</div>`;
export const empty = (symbol, title, text, action = "") =>
  `<div class="empty-state">${icon(symbol)}<b>${esc(title)}</b><p>${esc(text)}</p>${action}</div>`;
export const loading = (text) => `<div class="empty-state" aria-busy="true"><i class="spinner"></i><p>${esc(text)}</p></div>`;
export const val = (name) => ($(`[name="${name}"]:checked`) || $(`[name="${name}"]`)).value;
export const tick = (name) => $(`[name="${name}"]`).checked;
/** Sustituir solo si cambió, para no perder el foco ni los detalles abiertos en cada consulta. */
export function patch(el, html) {
  if (!el || el.lastHtml === html) return;
  const open = $$("details[open]", el).map((d) => d.dataset.key);
  el.innerHTML = el.lastHtml = html;
  $$("details", el).forEach((d) => (d.open ||= !!d.dataset.key && open.includes(d.dataset.key)));
}

let answer;
export const dialog = (title, html) => {
  $("#modal").innerHTML = `<h2 id="modal-title">${esc(title)}</h2><div class="stack">${html}</div>`;
  if (!$("dialog").open) $("dialog").showModal();
};
export function ask(title, text, yes) {
  dialog(
    title,
    `<p>${esc(text)}</p><div class="actions end">${btn("answer:no", "Volver")}${btn("answer:yes", yes, "", "danger")}</div>`,
  );
  return new Promise((resolve) => (answer = resolve));
}
export function reply(value) {
  answer?.(value);
  answer = null;
}
$("dialog").addEventListener("close", () => reply(false));

let timer, undoNotice;
export function notice(message, { error = false, label, run } = {}) {
  const box = $("#notice");
  ($("dialog").open ? $("dialog") : document.body).append(box);
  box.className = error ? "error" : "";
  box.innerHTML = `<span>${esc(message)}</span>${label ? btn("noticeaction", label) : ""}${iconBtn("noticeclose", "Cerrar aviso", "plus", "turn")}`;
  box.hidden = false;
  undoNotice = run;
  clearTimeout(timer);
  timer = setTimeout(() => (box.hidden = true), error ? 9000 : 6000);
}
export const noticeActions = {
  noticeclose: () => void ($("#notice").hidden = true),
  noticeaction: () => {
    $("#notice").hidden = true;
    return undoNotice?.();
  },
};
export async function api(path, body, method) {
  const form = body instanceof FormData;
  let res;
  try {
    res = await fetch("/api/" + path, {
      method: method || (body ? "POST" : "GET"),
      headers: { "X-Estudio": "1", ...(form ? {} : { "Content-Type": "application/json" }) },
      body: form ? body : JSON.stringify(body),
    });
  } catch {
    throw Error("La aplicación no responde. Ciérrala y ábrela de nuevo.");
  }
  const result = res.status === 204 ? {} : await res.json();
  if (!res.ok) throw Error(result.error?.message || "No se pudo completar la operación.");
  return result;
}
export function drawing(posterior, label = posterior ? "A4 · BRILLO ARRIBA" : "2  ·  CARTA") {
  return `<svg viewBox="0 0 220 136" class="diagram" aria-label="${posterior ? "Entrada posterior" : "Bandeja inferior"}">
 <path fill="${posterior ? "var(--soft)" : "var(--bg)"}" d="M66 5h88v55H66Z"/>
 <rect x="23" y="52" width="174" height="76" rx="9" fill="var(--bg)"/><path d="M23 73h174M44 83h131v14H44z"/>
 <rect x="44" y="103" width="131" height="16" fill="${posterior ? "none" : "var(--soft)"}"/>
 <path d="M35 62h9m5 0h2" stroke-width="3" stroke="var(--accent)"/>
 <path d="${posterior ? "M110 15v28m-7-8 7 8 7-8" : "M210 110h-29m8-7-8 7 8 7"}" stroke="var(--accent)" stroke-width="3"/>
 <text x="110" y="${posterior ? 67 : 115}" text-anchor="middle" font-size="11" stroke="none" fill="var(--accent)">${esc(label)}</text></svg>`;
}
