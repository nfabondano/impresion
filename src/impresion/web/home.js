// Inicio, Cartas (proyectos) y listado de historial.
import { $, api, btn, dialog, empty, esc, icon, input, loading, plural, segmented, thumb } from "./ui.js";
import { s } from "./state.js";
import { device } from "./shell.js";

const inks = { MB: "Negro mate", PB: "Negro foto", C: "Cian", M: "Magenta", Y: "Amarillo", GY: "Gris" };
export const inkBars = (markers) =>
  `<div class="inks">${markers
    .map(
      (m) =>
        `<div title="${esc(inks[m.name] || m.name)}"><div class="ink"><i style="height:${Math.max(3, m.level)}%;background:${/^#[0-9a-f]{6}$/i.test(m.color) ? m.color : "var(--muted)"}"></i></div><b>${m.level < 0 ? "?" : m.level + " %"}</b><small>${esc(inks[m.name] || m.name)}</small></div>`,
    )
    .join("")}</div>`;
export const trayRow = ({ tray }, use) =>
  `<div class="tray"><div class="papericon ${tray.needs.startsWith("A4") ? "" : "letter"}">${esc((tray.panel || "?").split(" ")[0].slice(0, 5))}</div><div class="grow"><b>${esc(tray.name)}</b><p>${esc(tray.panel || "Sin información del panel")}</p>${tray.match ? "" : `<small class="bad">${icon("warn")} Para ${use}: ${esc(tray.needs)}</small>`}</div></div>`;

export function projects(list) {
  if (!list.length)
    return `<div class="box">${empty("Cartas", "Aún no tienes proyectos", "Un proyecto guarda tus cartas, su tamaño y cómo se reparten en las hojas.", btn("new", "Crear el primero", "plus", "primary"))}</div>`;
  return `<div class="projects">${list
    .map(
      (p) =>
        `<button type="button" class="project" data-action="project:${p.id}"><span class="cover">${p.thumbs.map((t) => `<img alt="" loading="lazy" src="${thumb(t)}">`).join("") || icon("Cartas")}</span><span class="caption"><b>${esc(p.name)}</b><small>${p.card === "oversized" ? plural(p.count, "plano") : plural(p.count, "carta")}</small></span></button>`,
    )
    .join("")}</div>`;
}
const tone = (state) =>
  ({ Terminada: "ok", Confirmada: "ok", Cerrada: "quiet", "En curso": "live" })[state] || "warn";
export const pill = (state) => `<span class="pill ${tone(state)}">${esc(state)}</span>`;
export function history(list) {
  if (!list.length) return `<div class="box">${empty("Historial", "Aún no hay impresiones", "Aquí verás cada tirada, podrás repetirla o reponer una carta.")}</div>`;
  return `<div class="box rows">${list
    .map(
      (r) =>
        `<button type="button" class="listrow" data-action="run:${r.id}"><span class="grow"><b>${esc(r.title)}</b><small>${new Date(r.created * 1000).toLocaleString("es-CO", { dateStyle: "medium", timeStyle: "short" })} · ${plural(r.sheets.length, "hoja")}${r.simulated ? " · Simulada" : ""}</small></span>${pill(r.state)}${icon("next")}</button>`,
    )
    .join("")}</div>`;
}
export const title = (name, sub = "", action = "") =>
  `<div class="between pagehead"><div><h1>${esc(name)}</h1>${sub ? `<p>${esc(sub)}</p>` : ""}</div>${action}</div>`;
export const group = (name, action = "") => `<div class="between section-title"><h2>${esc(name)}</h2>${action}</div>`;

export async function home() {
  const { dash } = s;
  const tile = (name, label, copy) =>
    `<button type="button" class="tile" data-action="${name === "Juegos" ? "newgame" : "nav:" + name}"><span class="art">${icon(name)}</span><span><b>${label}</b><small>${copy}</small></span></button>`;
  $("main").innerHTML = `${title("¿Qué quieres imprimir?")}
    ${dash.active ? `<button type="button" class="banner" data-action="run:${dash.active.id}">${icon("Impresora")}<span class="grow"><b>${esc(dash.active.title)}</b> · ${esc(dash.active.state)}</span><span>Ver avance</span>${icon("next")}</button>` : ""}
    <section class="box bringbox"><div class="grow stack"><div><h2>Trae un mazo</h2><p>Pega el enlace o la lista. O suelta aquí un Word, un CSV, imágenes o cualquier archivo de mazo.</p></div>
      <textarea id="deck" rows="2" aria-label="Enlace o lista del mazo" placeholder="https://archidekt.com/decks/…  ·  1 Sol Ring (cmm) 410"></textarea>
      <div class="between"><small>Archidekt, Moxfield, MTGTop8, EDHREC, CubeCobra, AetherHub, Deckstats…</small><div class="actions">${btn("homefiles", "Elegir archivos", "folder")}${btn("homebring", "Traer mazo", "arrow", "primary")}</div></div></div></section>
    <div class="tiles">${tile("Cartas", "Cartas", "Magic, Planechase y tus mazos")}${tile("Juegos", "Juegos de mesa", "Escribe cartas o parte un tablero")}${tile("Documentos", "Documentos", dash.today ? plural(dash.today, "PDF de hoy", "PDF de hoy") + " en Descargas" : "PDF a color o en gris, una o dos caras")}${tile("Fotos", "Fotos", "Papel brillante, tamaño a elegir")}</div>
    ${dash.idle >= 7 ? `<div class="warning between"><span>Han pasado ${dash.idle} días sin imprimir. Una hoja de mantenimiento evita que se seque la tinta.</span>${btn("maintenance", "Preparar hoja", "", "small")}</div>` : ""}
    <div class="homesplit"><section>${group("Tus proyectos", btn("nav:Cartas", "Ver todos", "", "link"))}${projects(dash.projects.slice(0, 4))}
      ${dash.runs.length ? group("Últimas impresiones", btn("nav:Historial", "Ver todas", "", "link")) + history(dash.runs.slice(0, 3)) : ""}</section>
    <section>${group("Impresora", btn("nav:Impresora", "Detalles", "", "link"))}<div class="box stack" id="homeprinter">${loading("Consultando la impresora…")}</div></section></div>`;
  // La consulta a la Epson puede tardar. No retrasa el resto de la página.
  Promise.all([api("printer/status"), api("printer/status?use=documents")])
    .then(([rear, tray]) => {
      device(rear);
      const box = $("#homeprinter");
      if (box && rear.setup)
        box.innerHTML = `<div><b>Conecta tu impresora</b><p>Se busca sola en tu WiFi. Tarda un minuto y no imprime nada.</p></div>${btn("nav:Impresora", "Conectar la impresora", "Impresora", "primary")}<small>Puedes preparar tus cartas antes de conectarla.</small>`;
      else if (box)
        box.innerHTML = `<div class="flex"><i class="dot ${rear.ready ? "" : "off"}"></i><b>${esc(rear.simulated ? "Simulador" : rear.message)}</b></div>${trayRow(rear, "cartas")}${tray.tray.name === rear.tray.name && tray.tray.needs === rear.tray.needs ? "" : trayRow(tray, "documentos")}${rear.markers.length ? inkBars(rear.markers) : ""}`;
    })
    .catch((e) => {
      if ($("#homeprinter")) $("#homeprinter").innerHTML = `<div class="warning">${esc(e.message)}</div>`;
    });
}
export function newProject() {
  dialog(
    "Nuevo proyecto",
    input("name", "Nombre", "", "text", 'autofocus maxlength="200" placeholder="Mazo de Ral"') +
      segmented("kind", "Tamaño de las cartas", { fav: "Mi favorito", mtg: "Magic", oversized: "Planechase" }, "fav") +
      `<div class="actions end">${btn("create", "Crear proyecto", "", "primary")}</div>`,
  );
}
