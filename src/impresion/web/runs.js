// Tirada: avance por hoja, decisiones y reposición.
import { $, api, ask, btn, dialog, esc, icon, iconBtn, notice, patch, plural, select, val } from "./ui.js";
import { s } from "./state.js";
import { address, device, frame, refresh } from "./shell.js";
import { mini } from "./preview.js";
import { costs, preview, turning } from "./panel.js";
import { pill } from "./home.js";

const DOUBT = ["Revisar", "Cancelada", "Incompleta", "Sin comunicación", "Sin avance"];
const DONE = ["Confirmada", "Terminada", "Cerrada"];
let snapshot;

/** Vista previa de una hoja suelta: repetición, reposición, calibración o mantenimiento. */
export async function simple(data, repeat = null) {
  Object.assign(s, { project: null, run: repeat, zoom: 1 });
  $("dialog").close();
  frame("Historial", { wide: true, title: data.title });
  $("main").innerHTML = `<div class="edithead"><div class="flex grow">${iconBtn(repeat ? "run:" + repeat.id : "nav:Inicio", "Volver", "prev")}<h1>${esc(data.title)}</h1></div><div id="download"></div></div>
    <div class="editorgrid two"><section class="stage" aria-label="Hojas"></section><section class="panel right" id="print" aria-label="Impresión"></section></div>`;
  return preview(data);
}
export async function open(id) {
  Object.assign(s, { project: null, snap: null });
  const run = await api("runs/" + id);
  snapshot = await api("snapshots/" + run.snapshot).catch(() => null);
  await refresh();
  frame("Historial", { title: run.title });
  address("tirada/" + id);
  $("main").innerHTML = '<div id="runhead"></div><div id="runmain"></div><div id="runsheets"></div>';
  render(run);
  api("printer/status?snapshot=" + run.snapshot)
    .then(device)
    .catch(() => {});
}
function render(run) {
  s.run = run;
  const photo = !run.profile.media.startsWith("PLAIN");
  const next = run.sheets.find((x) => x.state !== "Terminada");
  const completed = run.sheets.filter((x) => x.state === "Terminada").length;
  const left = run.sheets.length - completed;
  const done = DONE.includes(run.state);
  const doubt = DOUBT.includes(next?.state);
  const place = run.profile.slot === "RearPaperFeed" ? "el alimentador posterior" : "la bandeja 2";
  const behind = done && run.state !== "Cerrada" && !left ? snapshot?.other : null;
  const minutes = Math.ceil(((photo ? 265 : 25) * left) / 60);
  let headline, detail;
  if (behind) [headline, detail] = ["Ahora los dorsos", turning];
  else if (run.state === "Terminada") [headline, detail] = ["¿Salió todo bien?", "Mira las hojas. Si alguna salió mal, márcala abajo antes de confirmar."];
  else if (run.state === "Confirmada") [headline, detail] = ["Impresión terminada", plural(run.sheets.length, "hoja confirmada", "hojas confirmadas") + "."];
  else if (run.state === "Cerrada") [headline, detail] = ["Tirada cerrada", `Salieron ${completed} de ${run.sheets.length} hojas.`];
  else if (doubt) [headline, detail] = [`La hoja ${next.n} necesita tu decisión`, "Mira la impresora y la hoja física. El estudio no repite nada sin que lo decidas."];
  else if (next?.state === "Esperando papel") [headline, detail] = ["Carga papel", `Faltan ${plural(left, "hoja")} en ${place}.`];
  else if (run.paused) [headline, detail] = ["En pausa", "Lo que ya se envió termina. Las hojas siguientes esperan."];
  else if (!["En curso", "Pausada"].includes(run.state)) [headline, detail] = ["Esperando a la impresora", run.state];
  else [headline, detail] = [`Imprimiendo la hoja ${next?.n || run.sheets.length} de ${run.sheets.length}`, run.simulated ? "Simulación: no sale papel." : `Quedan unos ${minutes} min. Puedes cerrar la ventana.`];
  patch(
    $("#runhead"),
    `<div class="between pagehead"><div><h1>${esc(run.title)}</h1><p>${run.simulated ? "Simulación · " : ""}${esc(run.profile.label)}${run.profile.duplex ? " · Dos caras" : ""}</p></div><div class="actions">${btn("cost:" + run.id, "Costos", "money")}${done && run.title !== "Documentos" ? btn("reprint", "Repetir", "refresh") : ""}</div></div>`,
  );
  const controls = behind
    ? btn("behind:" + behind, "Preparar los dorsos", "arrow", "primary") + (run.state === "Terminada" ? btn("confirm", "Solo quería los frentes") : "")
    : done
    ? run.state === "Terminada"
      ? btn("confirm", "Sí, salió bien", "check", "primary")
      : ""
    : `${doubt ? btn("accept:" + next.n, "Salió completa", "check", "primary") + btn("retry:" + next.n, "Repetir esta hoja", "refresh") : btn(run.paused ? "resume" : "pause", run.paused ? "Reanudar" : "Pausar tras esta hoja", run.paused ? "play" : "pause", run.paused ? "primary" : "")}${btn("close", "Terminar aquí", "", "danger")}`;
  patch(
    $("#runmain"),
    `<div class="box stack runstate ${doubt ? "attention" : ""}"><div class="between"><h2>${esc(headline)}</h2>${pill(run.state)}</div><progress value="${completed}" max="${run.sheets.length}" aria-label="Hojas terminadas"></progress><p>${esc(detail)}</p><div class="actions">${controls}</div></div>`,
  );
  patch(
    $("#runsheets"),
    `<div class="section-title"><h2>Hojas</h2></div><div class="sheets">${run.sheets
      .map((x) => {
        const sheet = snapshot?.sheets[x.n - 1];
        const tone = x.state === "Terminada" ? "ok" : DOUBT.includes(x.state) ? "warn" : x.state === "Preparada" ? "quiet" : "live";
        return `<article class="sheetcard ${tone}">${sheet?.slots.length ? mini(sheet, run.profile) : `<span class="minisheet plain" style="aspect-ratio:${run.profile.width}/${run.profile.height}">${icon("Documentos")}</span>`}
          <div><b>Hoja ${x.n}</b><small>${esc(x.state === "Preparada" ? "En espera" : x.state)}</small></div>
          ${x.state === "Terminada" && run.state === "Terminada" ? btn("incomplete:" + x.n, "Salió mal", "", "small") : ""}
          ${done && run.state !== "Cerrada" && photo && !run.target && !run.profile.duplex && !snapshot?.side && sheet?.slots.some((t) => !t.sha) ? btn("replace:" + x.n, "Reponer carta", "", "small") : ""}
          ${x.attempts.length ? `<details data-key="h${x.n}"><summary>Detalles</summary>${x.attempts.map((a) => `<p>Intento ${a.index}<br>CUPS ${a.cups ?? "pendiente"}<br>Epson ${esc(a.epson.join(", ")) || "pendiente"}</p>`).join("")}</details>` : ""}</article>`;
      })
      .join("")}</div>`,
  );
  clearTimeout(s.timer);
  if (!done) s.timer = setTimeout(() => poll(run.id), 1500);
}
async function poll(id) {
  if (!$("#runmain") || s.run?.id !== id) return;
  try {
    const run = await api("runs/" + id);
    if ($("#runmain") && s.run?.id === id) {
      if (DONE.includes(run.state)) s.dash.active = null;
      render(run);
    }
  } catch {
    if ($("#runmain")) s.timer = setTimeout(() => poll(id), 3000);
  }
}
async function change(route, body = {}) {
  render(await api("runs/" + s.run.id + "/" + route, body));
}
export const actions = {
  run: open,
  behind: async (id) => simple(await api("snapshots/" + id)),
  otherpaper: async () => {
    await api("printer/paper", null, "DELETE");
    document.dispatchEvent(new CustomEvent("recheck"));
  },
  reprint: async () => simple(await api("snapshots/" + s.run.snapshot), s.run),
  cost: async (id) => dialog("Costos", await costs(id)),
  pause: () => change("pause"),
  resume: () => change("resume"),
  confirm: async () => {
    await change("confirm");
    notice("Impresión confirmada");
  },
  close: async () => {
    if (await ask("¿Terminar la tirada?", "Las hojas que faltan no se imprimirán y no podrás reanudarla.", "Terminar aquí")) {
      $("dialog").close();
      await change("close");
    }
  },
  incomplete: (n) => change("recover", { n: +n, decision: "incomplete" }),
  retry: (n) => change("recover", { n: +n, decision: "retry" }),
  accept: (n) => change("recover", { n: +n, decision: "accept" }),
  replace: (n) => {
    const options = {},
      holes = {};
    for (const sheet of snapshot.sheets)
      sheet.slots.forEach((x, i) => {
        if (x.sha) options[sheet.n + "-" + i] = `Hoja ${sheet.n} · ${x.name}`;
      });
    snapshot.sheets[n - 1].slots.forEach((x, i) => {
      if (!x.sha) holes[i] = "Casilla " + (i + 1);
    });
    dialog(
      "Reponer una carta",
      `<p>Usa el espacio libre de la hoja ${n}, ya impresa, para volver a sacar una carta.</p>${select("source", "Carta que quieres repetir", options)}${select("dest", "Casilla libre", holes)}<div class="actions end">${btn("build:" + n, "Ver cómo colocarla", "", "primary")}</div>`,
    );
  },
  build: async (n) => {
    const [origin, source] = val("source").split("-").map(Number);
    return simple(await api("runs/" + s.run.id + "/replace", { n: +n, origin, source, dest: +val("dest") }));
  },
};
