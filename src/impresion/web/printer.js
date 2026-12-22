// Impresora (bandejas, tinta, calibración, simulador) y Ajustes.
import { $, api, btn, check, dialog, esc, icon, input, notice, plural, segmented, select, tick, val } from "./ui.js";
import { s } from "./state.js";
import { applyTheme, device, theme } from "./shell.js";
import { group, inkBars, title } from "./home.js";
import { loading as load, paperNotice } from "./panel.js";
import { USES, describe, mountSetup } from "./setup.js";
import { fields, formatFields } from "./editor.js";
import { simple } from "./runs.js";

const scenarios = {
  normal: "Normal",
  desconexion: "Sin conexión",
  papel_distinto: "Papel distinto en el panel",
  reinicio: "Reinicio en la hoja 4",
  papel: "Papel agotado",
  cancelacion: "Cancelación",
  incompleta: "Hoja incompleta",
  comunicacion: "Pérdida de comunicación",
  sin_avance: "Sin avance",
};
export async function printerPage() {
  const [rear, tray] = await Promise.all([api("printer/status"), api("printer/status?use=documents")]);
  if (s.section !== "Impresora") return;
  device(rear);
  if (rear.setup) {
    $("main").innerHTML = title("Conectar la Epson L8180") + setup();
    return void look();
  }
  const welcome = s.connected
    ? `<div class="box stack welcome"><div><h2>${icon("check")} Impresora conectada</h2><p>No hay que repetirlo. Para comprobar que todo sale a tamaño real, carga una hoja Carta normal en la bandeja 2 e imprime la regla de prueba.</p></div><div class="actions">${btn("calibrate", "Preparar la prueba", "", "primary")}${btn("nav:Cartas", "Ir a mis cartas")}</div></div>`
    : "";
  s.connected = false;
  const card = (info, use) =>
    `<section class="box stack">${load(info.profile, info.tray.needs)}<div><h2>${esc(info.tray.name)}</h2><p>${use}</p></div>${paperNotice(info)}</section>`;
  $("main").innerHTML = `${title("Epson L8180", "", btn("nav:Impresora", "Comprobar otra vez", "refresh"))}${welcome}
    <div class="box between"><span class="flex"><i class="dot ${rear.ready ? "" : "off"}"></i><b>${esc(rear.simulated && rear.ready ? "Simulador activo. No sale papel." : rear.message)}</b></span><small>${s.dash.idle == null ? "" : s.dash.idle ? "Último uso hace " + plural(s.dash.idle, "día") : "Usada hoy"}</small></div>
    ${group("Papel")}<div class="pair wideonly">${card(rear, "Cartas")}${card(tray, "Documentos")}</div>
    ${group("Qué papel usa cada cosa")}<div class="box rows" id="uses">${Object.entries(USES).map(([use, label]) => `<div class="listrow"><span class="grow"><b>${label}</b><small>${esc(describe(use))}</small></span>${btn("setup:" + use, "Cambiar")}</div>`).join("")}</div>
    ${rear.markers.length ? group("Tinta") + `<div class="box">${inkBars(rear.markers)}</div>` : ""}
    ${group("Cuidado")}<div class="box rows"><div class="listrow"><span class="grow"><b>Hoja de mantenimiento</b><small>Una hoja a color cada semana evita que se seque la tinta.</small></span>${btn("maintenance", "Preparar")}</div>
      <div class="listrow"><span class="grow"><b>Calibrar medidas</b><small>Imprime una regla de 100 mm y corrige escala o desplazamiento.</small></span>${btn("calibrate", "Calibrar")}</div>${rear.direct ? `<div class="listrow"><span class="grow"><b>Cambiar de impresora</b><small>Buscarla otra vez si cambió de red o de dirección.</small></span>${btn("connect", "Buscar")}</div>` : ""}</div>
    ${rear.simulated ? group("Simulador") + `<div class="box flex end narrow">${select("scenario", "Situación que se simula", scenarios, rear.scenario)}${btn("scenario", "Aplicar")}</div>` : ""}`;
}
const setup = () => `<div class="box stack narrow" id="setup"><div><h2>1. El mismo WiFi</h2><p>Conecta este equipo al WiFi de la impresora. No sirve una red de invitados ni una VPN activa.</p></div>
  <div><h2>2. La impresora encendida</h2><p>Espera a que muestre su pantalla de inicio.</p></div>
  <div class="stack"><h2>3. Elígela aquí</h2><div id="foundprinters"></div></div>
  <details data-key="manual"><summary>Escribir la dirección a mano</summary><div class="stack"><p>En la pantalla de la impresora toca el icono de red o abre <b>Configuración → Estado de la red</b> y copia la <b>dirección IP</b>: cuatro números separados por puntos.</p>${input("printerhost", "Dirección de la impresora", "", "text", 'placeholder="192.168.…" inputmode="decimal"')}${btn("usehost", "Conectar")}</div></details><small>Conectar no imprime nada. La dirección se guarda solo en este equipo.</small></div>`;
/** Empieza sola al abrir la guía: la persona solo elige. */
async function look() {
  const box = $("#foundprinters");
  box.innerHTML = '<div class="flex" role="status"><i class="spinner"></i><p>Buscando en tu red. Tarda unos segundos…</p></div>';
  let printers = [];
  try {
    printers = (await api("printer/search")).printers;
  } catch {
    // Sin respuesta se muestra la misma ayuda que cuando no hay ninguna.
  }
  if (!box.isConnected) return;
  const row = (p) =>
    `<div class="listrow"><span class="grow"><b>${esc(p.name)}</b><small>${esc(p.host)}${p.ready ? "" : " · no acepta impresión directa"}</small></span>${p.ready ? btn("useprinter:" + p.host, "Conectar", "", "primary") : ""}</div>`;
  box.innerHTML = printers.length
    ? `<div class="rows">${printers.map(row).join("")}</div>${btn("lookprinter", "Buscar otra vez", "refresh", "small")}`
    : `<div class="warning"><b>${icon("warn")} No encontré impresoras</b><p>Comprueba los pasos 1 y 2. En Mac, acepta el permiso para acceder a la red local. En Windows, la red debe estar marcada como privada.</p>${btn("lookprinter", "Buscar otra vez", "refresh", "small")}</div>`;
}
async function choose(host) {
  const found = await api("printer/connect", { host });
  $("dialog").close();
  notice(`Conectada: ${found.name}`);
  s.connected = !s.snap;
  if (s.snap) return document.dispatchEvent(new CustomEvent("recheck"));
  return printerPage();
}
export function settings() {
  const { rates, favorite } = s.prefs;
  const prices = { pack: "Paquete de papel brillante", count: "Hojas por paquete", ink: "Tinta por carta", bond: "Hoja Carta", document: "Tinta por página", waste: "Reserva por merma (%)", cut: "Corte por carta", price: "Precio de venta" };
  $("main").innerHTML = `${title("Ajustes")}
    <div class="narrow"><div class="box stack">${segmented("theme", "Apariencia", { system: "Como el sistema", light: "Clara", dark: "Oscura" }, theme())}</div>
    ${group("Formato de los proyectos nuevos")}<div class="box stack">${formatFields(favorite)}</div>
    ${group("Precios en pesos")}<div class="box stack"><div class="pair">${Object.entries(prices)
      .map(([k, label]) => input(k, label, rates[k], "number", 'min="0" step="any"'))
      .join("")}</div><p>Cero significa que falta ese precio. Última actualización: ${esc(rates.date)}.</p></div>
    <div class="actions end savebar">${btn("preferences", "Guardar ajustes", "", "primary")}</div>
    <p class="muted">Impresión ${esc(s.dash.version)} · Todo se guarda en este equipo.</p></div>`;
  $(".segmented").onchange = () => {
    localStorage.theme = val("theme");
    applyTheme();
  };
}
function calibrate() {
  dialog(
    "Calibrar medidas",
    `${select("paper", "Papel", Object.fromEntries(Object.entries(USES).map(([use, label]) => [use, `${label} · ${describe(use)}`])), "plain")}${check("duplex", "Dos caras automáticas")}
    <div class="step"><b>1. Imprime la regla y mídela</b>${btn("ruler", "Preparar regla de 100 mm", "", "primary")}</div>
    <div class="step"><b>2. Escribe lo que mediste</b><p>Hasta 0,5 mm de diferencia es normal. En dos caras la corrección se aplica al dorso.</p>${input("measure", "Longitud medida (mm)", 100, "number", 'step=".1"')}<div class="pair">${input("dx", "Mover a la derecha (mm)", 0, "number", 'step=".1"')}${input("dy", "Mover hacia abajo (mm)", 0, "number", 'step=".1"')}</div>${btn("correction", "Guardar y verificar")}</div>`,
  );
  const read = () => {
    const chosen = s.prefs.setups[val("paper")];
    const single = chosen.kind === "glossy" || chosen.page === "Legal";
    const duplex = $("[name=duplex]");
    duplex.disabled = single;
    if (single) duplex.checked = false;
    const current = s.prefs.calibrations.find((c) => c.key.startsWith(chosen.page + "-") && c.key.endsWith(duplex.checked ? "-doble" : "-simple"));
    $("[name=measure]").value = current?.measured ?? 100;
    $("[name=dx]").value = current?.x ?? 0;
    $("[name=dy]").value = current?.y ?? 0;
  };
  $("#modal").onchange = (e) => ["paper", "duplex"].includes(e.target.name) && read();
  read();
}
const ruler = async (correction) => simple(await api("calibration", { use: val("paper"), duplex: tick("duplex"), correction }));
export const actions = {
  connect: () => {
    dialog("Conectar la impresora", setup());
    look();
  },
  lookprinter: look,
  useprinter: (...host) => choose(host.join(":")),
  usehost: () => choose(val("printerhost")),
  setup: (use) => {
    dialog(USES[use], `<div id="setup"></div><div class="actions end">${btn("setupdone", "Listo", "", "primary")}</div>`);
    mountSetup($("#modal #setup"), use, () => {});
  },
  setupdone: () => {
    $("dialog").close();
    return printerPage();
  },
  maintenance: async () => simple(await api("maintenance", {})),
  calibrate,
  ruler: () => ruler(null),
  correction: () => ruler({ measured: +val("measure"), x: +val("dx"), y: +val("dy") }),
  scenario: async () => {
    await api("simulator", { name: val("scenario") });
    await printerPage();
    notice("Simulación actualizada");
  },
  preferences: async () => {
    const next = structuredClone(s.prefs);
    for (const k of Object.keys(next.rates)) if (k !== "date") next.rates[k] = +val(k);
    if (JSON.stringify(next.rates) !== JSON.stringify(s.prefs.rates)) next.rates.date = new Date().toISOString().slice(0, 10);
    next.favorite = fields();
    s.prefs = await api("profiles", next, "PUT");
    settings();
    notice("Ajustes guardados");
  },
};
