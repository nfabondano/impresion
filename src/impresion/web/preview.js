// Vista previa: el mismo PDF que recibe la impresora, con las casillas encima.
import { $, $$, btn, esc, icon, iconBtn, thumb } from "./ui.js";
import * as pdfjs from "/pdfjs/pdf.min.mjs";
pdfjs.GlobalWorkerOptions.workerSrc = "/pdfjs/pdf.worker.min.mjs";
export const pdfUrl = (snap, n) => "/api/snapshots/" + snap.id + "/pdf" + (n ? "?n=" + n : "");
export const ZOOMS = [1, 1.5, 2, 3];
let task,
  observer,
  revision = 0,
  strip;

export const position = (s, p) =>
  `left:${(s.x / p.width) * 100}%;top:${(s.y / p.height) * 100}%;width:${(s.w / p.width) * 100}%;height:${(s.h / p.height) * 100}%`;
/** Hoja en miniatura a partir de las casillas. Los documentos dibujan su propio PDF. */
export const mini = (sheet, profile) =>
  `<span class="minisheet" style="aspect-ratio:${profile.width}/${profile.height}">${sheet.slots
    .map((s) =>
      s.sha
        ? `<img loading="lazy" alt="" src="${thumb(s.sha)}" style="${position(s, profile)}">`
        : `<i style="${position(s, profile)}"></i>`,
    )
    .join("")}</span>`;

async function drawStrip(snap) {
  const canvases = $$(".thumbs canvas").slice(0, 40);
  for (const canvas of canvases) {
    if (strip !== snap.id) return;
    const job = pdfjs.getDocument({ url: pdfUrl(snap, +canvas.dataset.n), isEvalSupported: false });
    try {
      const page = await (await job.promise).getPage(1);
      const viewport = page.getViewport({ scale: 0.22 });
      Object.assign(canvas, { width: viewport.width, height: viewport.height });
      await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
    } catch {
      // La miniatura es una ayuda. La hoja grande informa el error.
    } finally {
      await job.destroy();
    }
  }
}
function buildStrip(snap) {
  if (strip === snap.id && $(".thumbs")) return;
  strip = snap.id;
  const { sheets, profile } = snap;
  $(".thumbs").innerHTML = sheets
    .map(
      (sheet) =>
        `<button type="button" data-action="page:${sheet.n}" aria-label="Hoja ${sheet.n}">${
          sheet.slots.length
            ? mini(sheet, profile)
            : `<canvas data-n="${sheet.n}" style="aspect-ratio:${profile.width}/${profile.height}"></canvas>`
        }<small>${sheet.n}</small></button>`,
    )
    .join("");
  drawStrip(snap);
}

export async function show(snap, n, face = 1, interactive = false, zoom = 1) {
  const seq = ++revision;
  const stage = $(".stage");
  const { sheets, profile } = snap;
  const sheet = sheets[n - 1];
  if (!$(".sheetspace", stage)) {
    strip = null;
    stage.innerHTML = '<div class="pagetools"></div><div class="sheetspace"></div><div class="thumbs"></div>';
  }
  const pager = (d, label, symbol) =>
    iconBtn("page:" + (n + d), label, symbol).replace("<button", sheets[n + d - 1] ? "<button" : "<button disabled");
  const level = ZOOMS.indexOf(zoom);
  const zoomer = (i, label, symbol) =>
    iconBtn("zoom:" + ZOOMS[i], label, symbol).replace("<button", ZOOMS[i] ? "<button" : "<button disabled");
  $(".pagetools").innerHTML =
    `<div class="flex">${pager(-1, "Hoja anterior", "prev")}<b>Hoja ${n} de ${sheets.length}</b>${pager(1, "Hoja siguiente", "next")}</div>
    ${sheet.pages === 2 ? btn("face", face === 1 ? "Ver dorso" : "Ver frente", "refresh", "small") : ""}
    <div class="flex">${zoomer(level - 1, "Alejar", "minus")}<small>${Math.round(zoom * 100)} %</small>${zoomer(level + 1, "Acercar", "plus")}</div>`;
  $(".thumbs").hidden = sheets.length < 2;
  buildStrip(snap);
  $$(".thumbs button").forEach((b, i) => b.toggleAttribute("aria-current", i === n - 1));
  $(".thumbs [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });
  const space = $(".sheetspace");
  space.innerHTML = '<div class="sheet"><canvas aria-label="Vista previa de la hoja"></canvas><i class="spinner"></i></div>';
  const box = $(".sheet"),
    canvas = $("canvas", box);
  const resize = () => {
    const w =
      Math.max(120, Math.min(space.clientWidth - 40, ((space.clientHeight - 40) * profile.width) / profile.height)) * zoom;
    box.style.width = w + "px";
    box.style.height = (w * profile.height) / profile.width + "px";
  };
  observer?.disconnect();
  observer = new ResizeObserver(resize);
  observer.observe(space);
  resize();
  if (task) await task.destroy();
  if (seq !== revision) return;
  task = pdfjs.getDocument({ url: pdfUrl(snap, n), isEvalSupported: false });
  try {
    const page = await (await task.promise).getPage(face);
    if (seq !== revision) return;
    const viewport = page.getViewport({ scale: Math.min(4, Math.max(1.8, (box.clientWidth * devicePixelRatio) / 600)) });
    canvas.width = viewport.width;
    canvas.height = viewport.height;
    await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
    if (seq !== revision) return;
    $(".spinner", box).remove();
    if (interactive)
      sheet.slots.forEach((s, i) => {
        const el = document.createElement("button");
        el.type = "button";
        el.className = "overlay" + (s.sha ? "" : " free");
        el.dataset.action = s.sha ? "edit:" + s.id : "empty:" + i;
        el.title = s.sha ? "Editar " + s.name : "Añadir una carta aquí";
        el.setAttribute("aria-label", el.title);
        el.innerHTML = s.sha ? `<b class="spot">${n}-${i + 1}</b>` : icon("plus") + "<span>Espacio libre</span>";
        el.style.cssText = position(s, profile);
        box.append(el);
      });
    box.dataset.ready = "true";
  } catch (e) {
    if (seq === revision) throw e;
  }
}
export function orientation(snap) {
  const target = snap.replacement[2];
  const piece = snap.sheets[0].slots[0];
  const neighbor = snap.before[target - 1]?.name || snap.before[target + 1]?.name;
  const table = (turn) =>
    `<div class="mini" style="transform:rotate(${turn}deg)">${snap.before
      .map(
        (s, i) =>
          `<div style="position:absolute;${position(s, snap.profile)}">${
            s.sha
              ? `<img alt="${esc(s.name)}" src="${thumb(s.sha)}">`
              : i === target
                ? `<b>AQUÍ</b><img class="after" alt="${esc(piece.name)}" src="${thumb(piece.sha)}">`
                : ""
          }</div>`,
      )
      .join("")}</div>`;
  return `<div class="between"><b>En la mesa</b><b>En la entrada</b></div><div class="between">${table(0)}${table(180)}</div>
    ${btn("compare", "Ver después", "", "small")}
    <p>Hoja ${snap.replacement[1]} · Casilla ${target + 1}${neighbor ? " · Junto a " + esc(neighbor) : ""}</p>
    <p>Gira la hoja media vuelta sobre la mesa. Brillo hacia ti, texto de cabeza y borde superior hacia los rodillos ↓</p>`;
}
