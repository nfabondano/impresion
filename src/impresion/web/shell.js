// Marco: navegación, estado de la impresora, tema y dirección de cada vista.
import { $, api, esc, icon } from "./ui.js";
import { s } from "./state.js";

const nav = ["Inicio", "Cartas", "Documentos", "Fotos", "Historial", "Impresora", "Ajustes"];
export const isSection = (name) => nav.includes(name);
const dark = matchMedia("(prefers-color-scheme: dark)");
export const theme = () => localStorage.theme || "system";
export function applyTheme() {
  const on = theme() === "dark" || (theme() === "system" && dark.matches);
  document.documentElement.classList.toggle("dark", on);
}
dark.addEventListener("change", applyTheme);
applyTheme();

/** La dirección identifica la vista: atrás, adelante y recargar funcionan. */
export function address(path) {
  const hash = "#" + path.split("/").map(encodeURIComponent).join("/");
  if (location.hash !== hash) history.pushState(null, "", hash);
}
export async function refresh() {
  [s.dash, s.prefs] = await Promise.all([api("dashboard"), api("profiles")]);
}
export function frame(name, { wide = false, title = name } = {}) {
  clearTimeout(s.timer);
  s.section = name;
  document.title = title + " · Impresión";
  document.body.classList.toggle("wide", wide);
  $("nav").innerHTML = nav
    .map(
      (n) =>
        `<button type="button" data-action="nav:${n}" ${n === name ? 'aria-current="page"' : ""}>${icon(n)}<span>${n}</span></button>`,
    )
    .join("");
  scrollTo(0, 0);
}
export function device(info) {
  const active = s.dash?.active;
  const label = active
    ? "Tirada en curso"
    : info.simulated
      ? "Modo simulador"
      : info.setup
        ? "Sin conectar"
        : !info.ready
        ? "Necesita atención"
        : "Lista";
  $("#device").innerHTML =
    `<button type="button" data-action="${active ? "run:" + active.id : "nav:Impresora"}" title="${esc(info.message)}">
      <i class="dot ${info.ready ? "" : "off"}"></i><span><b>Epson L8180</b><small>${label}</small></span></button>`;
}
