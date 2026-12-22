// Panel de impresión: resumen, papel, avisos y un único botón principal.
import { $, api, btn, check, drawing, esc, icon, money, plural } from "./ui.js";
import { s } from "./state.js";
import { orientation, pdfUrl, show } from "./preview.js";
import { device } from "./shell.js";

export const draw = () => show(s.snap, s.number, s.face, !!s.project, s.zoom);

/** Dibujo de la entrada con el papel que necesita el trabajo. */
export const loading = (p, needs) => drawing(p.slot === "RearPaperFeed", needs.split(" · ")[0].toUpperCase() + (p.media.startsWith("PMPHOTO") ? " · BRILLO ARRIBA" : p.slot === "RearPaperFeed" ? "" : " · BANDEJA 2"));

const panelSteps = `<ol><li>En la pantalla de la Epson abre <b>Configuración → Config. de la impresora → Configuración de fuente de papel → Configuración de papel</b>.</li>
  <li>Elige la bandeja y registra el tamaño y el tipo del papel que cargaste.</li></ol>`;

export function paperNotice(info) {
  const { tray } = info;
  if (info.paper) return `<div class="tip">${icon("check")}<span>${esc(tray.needs)} en ${esc(tray.name.toLowerCase())}</span>${info.confirmed ? btn("otherpaper", "Cambié el papel", "", "link") : ""}</div>`;
  return `<div class="warning"><b>${icon("warn")} Comprueba el papel</b>
    <p>${tray.panel ? `La impresora tiene registrado <b>${esc(tray.panel)}</b> en ${esc(tray.name.toLowerCase())}.` : "La impresora no informa qué papel tiene."} Este trabajo necesita <b>${esc(tray.needs)}</b>.</p>
    <details data-key="panel"><summary>Corregirlo en la impresora</summary>${panelSteps}</details>
    ${btn("recheck", "Comprobar otra vez", "refresh", "small")}</div>`;
}

export const turning = "Voltea la pila por el lado largo, sin girarla: el borde superior sigue siendo el mismo. Pausa tras la primera hoja y comprueba que los dorsos coinciden.";

export async function preview(data, keep = false) {
  s.snap = data;
  s.face = 1;
  if (!keep) s.zoom = 1;
  s.number = keep ? Math.min(s.number, data.sheets.length) : 1;
  const p = data.profile,
    rear = p.slot === "RearPaperFeed",
    count = data.sheets.length;
  const free = data.sheets.flatMap((x) => x.slots).filter((x) => !x.sha).length;
  const drawn = draw();
  const [info, cost] = await Promise.all([api("printer/status?snapshot=" + data.id), api("costs/" + data.id)]).catch(
    async (e) => {
      await drawn.catch(() => {});
      throw e;
    },
  );
  if (s.snap !== data || !$("#print")) return;
  device(info);
  const download = $("#download");
  if (download)
    download.innerHTML = `<a class="button" href="${pdfUrl(data)}" download="${esc(data.title)}.pdf">${icon("save")}<span>Guardar PDF</span></a>`;
  const review = data.review?.length || data.replacement;
  const confirm = [
    !info.paper && `Ya cargué ${info.tray.needs} en ${info.tray.name.toLowerCase()}`,
    review && "Revisé las esquinas y la orientación",
  ].filter(Boolean);
  const plain = s.project?.settings.back_mode === "plain" && !p.duplex && !data.side ? s.project.items.filter((i) => i.back) : [];
  $("#print").innerHTML = `<div class="stack">
    <dl class="summary"><div><dt>Papel</dt><dd>${esc(p.label)}</dd></div>
      <div><dt>Hojas</dt><dd>${count}${p.duplex ? " · dos caras" : ""}</dd></div>
      <div><dt>Calidad</dt><dd>${p.color ? "Color" : "Gris"} · ${info.dpi || p.dpi} ppp</dd></div>
      <div><dt>Costo estimado</dt><dd>${btn("cost:" + data.id, cost.budget.total ? money(cost.budget.total) : "Sin precios", "", "link")}</dd></div></dl>
    ${data.other ? `<div class="tip"><span><b>Paso 1 de 2: los frentes.</b> Al terminar te digo cómo voltear las hojas.</span>${btn("behind:" + data.other, "Ver dorsos", "", "link")}</div>` : ""}
    ${data.side === "back" ? `<div class="warning"><b>Paso 2 de 2: los dorsos</b><p>${turning}</p></div>` : ""}
    ${free && data.side !== "back" ? btn("free", plural(free, "espacio libre", "espacios libres") + " para aprovechar", "plus", "small wide") : ""}
    ${data.warnings.length ? `<details class="warning"><summary>${plural(data.warnings.length, "aviso")} de calidad o ajuste</summary><ul>${data.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></details>` : ""}
    ${data.review?.length ? `<div class="warning"><b>Mira bien estas esquinas</b><p>${esc(data.review.join(", "))}</p></div>` : ""}
    ${data.replacement ? orientation(data) : ""}
    ${plain.map((i) => btn("plainback:" + i.id, "Imprimir dorso en papel normal · " + i.name, "", "small wide")).join("")}
    ${paperNotice(info)}
    <details><summary>Cómo cargar ${plural(count, "hoja")}</summary>${loading(p, info.tray.needs)}<p>${rear ? "Hasta cinco hojas por tanda, con la cara que se imprime hacia ti." : "Cajón inferior, con la cara que se imprime hacia abajo."}</p></details>
    ${info.rotation && !info.simulated ? `<details><summary>Mantenimiento del sistema programado</summary><p>El registro de CUPS rota en esta fecha y puede interrumpir una hoja: ${esc(info.rotation)}</p></details>` : ""}
  </div>
  <div class="printbar">
    ${info.ready ? "" : `<div class="warning"><b>${icon("warn")} ${esc(info.message)}</b>${info.setup || info.direct ? btn("connect", info.setup ? "Conectar la impresora" : "Buscarla otra vez", "search", "small") : ""}${btn("recheck", "Comprobar otra vez", "refresh", "small")}</div>`}
    ${confirm.length ? check("checked", confirm.join(". ") + ".") : ""}
    <button type="button" class="primary wide" data-action="print" aria-describedby="why">${icon("Impresora")}<span>${s.dash.simulated ? "Simular" : "Imprimir"} ${plural(count, "hoja")}</span></button>
    <small id="why"></small></div>`;
  const update = () => {
    const pending = confirm.length && !$("[name=checked]").checked;
    $("[data-action=print]").disabled = !info.ready || pending;
    $("#why").textContent = !info.ready ? "Resuelve el aviso para continuar." : pending ? "Marca la casilla para continuar." : "";
  };
  if (confirm.length) $("[name=checked]").onchange = update;
  update();
  await drawn;
}
export async function costs(key) {
  const c = await api("costs/" + key);
  const names = { papel: "Papel", tinta: "Tinta", corte: "Corte", merma: "Merma", total: "Total", precio: "Precio acordado", utilidad: "Utilidad" };
  const table = (title, values) =>
    `<h3>${title}</h3><dl class="summary">${Object.entries(values)
      .map(([k, v]) => `<div class="${k === "total" ? "total" : ""}"><dt>${esc(names[k] || k)}</dt><dd>${money(v)}</dd></div>`)
      .join("")}</dl>`;
  return `${table("Presupuesto", c.budget)}${c.actual ? table("Consumo estimado por intentos", c.actual) : ""}
    <p>Precios de ${esc(c.rates.date)}. La tinta es una estimación.</p>${btn("nav:Ajustes", "Editar precios", "edit")}`;
}
