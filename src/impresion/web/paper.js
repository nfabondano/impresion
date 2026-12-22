// Documentos y fotos: elegir archivos, ordenar y ajustar. La vista previa se actualiza sola.
import { $, $$, api, btn, empty, esc, icon, iconBtn, input, loading, notice, plural, segmented, select, stepper, val } from "./ui.js";
import { s } from "./state.js";
import { address, frame } from "./shell.js";
import { preview } from "./panel.js";
import { mountSetup } from "./setup.js";

const SIZES = { "100x150": "10 × 15 cm", "130x180": "13 × 18 cm", "150x200": "15 × 20 cm", full: "Hoja completa", custom: "Otro tamaño" };
let jobs = [],
  today = [],
  photo = false,
  version = 0,
  delay;

export async function desk(name) {
  photo = name === "Fotos";
  jobs = [];
  version++;
  clearTimeout(delay);
  today = photo ? [] : await api("documents/today");
  frame(name, { wide: true });
  address(name);
  $("main").innerHTML = `<div class="edithead"><h1 class="grow">${name}</h1><div id="download"></div></div>
    <div class="editorgrid"><section class="panel left" aria-label="Archivos">
      <input type="file" hidden id="upload" multiple accept="${photo ? "image/png,image/jpeg,image/webp" : "application/pdf"}">
      ${btn("upload", photo ? "Añadir fotos" : "Añadir PDF", "plus", "primary wide")}
      <ol id="filelist" aria-label="Archivos que se imprimirán"></ol><div id="today"></div></section>
    <section class="stage" aria-label="Hojas"></section>
    <section class="panel right" aria-label="Impresión"><div class="stack" id="options">${
      photo
        ? select("size", "Tamaño de la foto", SIZES, "100x150") +
          `<div class="pair" id="customphoto" hidden>${input("w", "Ancho (mm)", 100, "number", "min=5 max=205")}${input("h", "Alto (mm)", 150, "number", "min=5 max=345")}</div>` +
          segmented("turn", "Orientación", { v: "Vertical", h: "Horizontal" }, "v") +
          segmented("mode", "Encuadre", { fit: "Foto completa", crop: "Llenar", real: "Tamaño real" }, "fit") +
          `<div class="between"><span class="label">Copias de cada una</span>${stepper("copies", 1, "Copias")}</div>`
        : segmented("real", "Escala", { false: "Ajustar al papel", true: "Tamaño real" }, "false")
    }</div><div id="setup"></div><div id="print"></div></section></div>`;
  $("#upload").onchange = (e) => {
    addFiles([...e.target.files]);
    e.target.value = "";
  };
  $("#options").oninput = () => {
    if (photo) {
      $("#customphoto").hidden = val("size") !== "custom";
      $("[name=turn]").closest("fieldset").hidden = ["custom", "full"].includes(val("size")) || val("mode") === "real";
      $("[name=size]").disabled = val("mode") === "real";
    }
    schedule();
  };
  mountSetup($("#setup"), photo ? "photos" : "documents", () => jobs.length && schedule(0));
  sortable();
  render();
}
export function addFiles(list) {
  const valid = list.filter((f) => (photo ? /\.(jpe?g|png|webp)$/i : /\.pdf$/i).test(f.name));
  if (valid.length < list.length) notice(photo ? "Solo se añadieron JPG, PNG o WebP." : "Solo se añadieron archivos PDF.", { error: true });
  jobs.push(...valid.map((file) => ({ name: file.name, file, copies: 1, url: photo ? URL.createObjectURL(file) : "" })));
  if (valid.length) render();
}
function render() {
  $("#filelist").innerHTML = jobs
    .map(
      (d, i) =>
        `<li draggable="true" data-i="${i}"><span class="handle">${d.url ? `<img alt="" src="${d.url}">` : icon("drag")}</span><div class="grow"><b class="clip" title="${esc(d.name)}">${esc(d.name)}</b>${d.pages ? `<small>${plural(d.pages, "página")}</small>` : ""}
        <div class="between">${photo ? "<span></span>" : stepper("filecopies:" + i, d.copies, "Copias de " + d.name)}<span class="flex">${i ? iconBtn("up:" + i, "Subir", "up") : ""}${iconBtn("removefile:" + i, "Quitar", "trash")}</span></div></div></li>`,
    )
    .join("");
  const rest = today.filter((t) => !jobs.some((d) => !d.file && d.name === t.name));
  $("#today").innerHTML = rest.length
    ? `<h2>Descargas de hoy</h2><div class="stack tight">${[...rest]
        .reverse()
        .map(
          (t) =>
            `<button type="button" class="pickfile" data-action="pickfile:${encodeURIComponent(t.name)}">${icon("Documentos")}<span class="grow"><span class="clip">${esc(t.name)}</span><small>${plural(t.pages, "página")} · ${t.width} × ${t.height} mm</small></span>${icon("plus")}</button>`,
        )
        .join("")}</div>`
    : "";
  schedule(0);
}
function schedule(wait = 400) {
  version++;
  clearTimeout(delay);
  s.snap = null;
  $("#print").innerHTML = jobs.length ? '<p class="muted">Actualizando la vista previa…</p>' : "";
  $("#download").innerHTML = "";
  if (!jobs.length) {
    $(".stage").innerHTML = photo
      ? empty("Fotos", "Elige tus fotos", "Suéltalas aquí o usa el botón. JPG, PNG o WebP.", btn("upload", "Añadir fotos", "plus", "primary"))
      : empty("Documentos", "Elige qué imprimir", today.length ? "Selecciona un PDF de hoy en la lista o suelta otro aquí." : "Suelta un PDF aquí o usa el botón. No se guardan copias.", btn("upload", "Añadir PDF", "plus", "primary"));
    return;
  }
  if (!$(".sheetspace")) $(".stage").innerHTML = loading("Preparando la vista previa…");
  const id = version;
  delay = setTimeout(() => update(id), wait);
}
async function update(id) {
  const form = new FormData();
  if (photo) {
    for (const d of jobs) form.append("files", d.file);
    const size = val("size");
    const sheet = { A4: [200, 287], Letter: [205, 269], Legal: [205, 345] }[s.prefs.setups.photos.page];
    let [w, h] = size === "custom" ? [+val("w"), +val("h")] : size === "full" ? sheet : size.split("x").map(Number);
    if (val("turn") === "h" && !["custom", "full"].includes(size)) [w, h] = [h, w];
    for (const [k, v] of Object.entries({ mode: val("mode"), width: w, height: h, copies: $("#options output").textContent })) form.append(k, v);
  } else {
    const order = [],
      files = [];
    for (const d of jobs) {
      let entry = d.name;
      if (d.file) {
        entry = files.length;
        files.push(d.file);
      }
      order.push(...Array(d.copies).fill(entry));
    }
    files.forEach((f) => form.append("files", f));
    form.append("order", JSON.stringify(order));
    form.append("real", val("real"));
  }
  try {
    const result = await api(photo ? "photos" : "documents", form);
    if (id === version && $("#filelist")) await preview(result);
  } catch (e) {
    if (id !== version || !$("#filelist")) return;
    $("#print").innerHTML = "";
    $(".stage").innerHTML = `<div class="empty-state">${icon("warn")}<b>No se pudo preparar</b><p>${esc(e.message)}</p></div>`;
  }
}
function sortable() {
  const list = $("#filelist");
  let from;
  list.ondragstart = (e) => {
    from = +e.target.closest("li").dataset.i;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("application/x-orden", from);
  };
  list.ondragover = (e) => {
    const li = e.target.closest("li");
    $$("li", list).forEach((el) => el.classList.toggle("over", el === li && from != null));
  };
  list.ondragend = () => {
    from = null;
    $$(".over", list).forEach((el) => el.classList.remove("over"));
  };
  list.ondrop = (e) => {
    const li = e.target.closest("li");
    if (from == null) return;
    e.preventDefault();
    e.stopPropagation();
    if (li && +li.dataset.i !== from) {
      jobs.splice(+li.dataset.i, 0, ...jobs.splice(from, 1));
      render();
    }
    from = null;
  };
}
const clamp = (n) => Math.min(99, Math.max(1, n));
export const actions = {
  upload: () => $("#upload").click(),
  pickfile: (name) => {
    const found = today.find((t) => t.name === decodeURIComponent(name));
    if (found) jobs.push({ ...found, copies: 1 });
    render();
  },
  removefile: (i) => {
    const [gone] = jobs.splice(+i, 1);
    render();
    notice(`Quitaste ${gone.name}`, {
      label: "Deshacer",
      run: () => {
        if (!$("#filelist")) return;
        jobs.splice(+i, 0, gone);
        render();
      },
    });
  },
  up: (i) => {
    jobs.splice(+i - 1, 0, ...jobs.splice(+i, 1));
    render();
  },
  filecopies: (i, d) => {
    jobs[+i].copies = clamp(jobs[+i].copies + +d);
    $(`#filelist li[data-i="${i}"] output`).textContent = jobs[+i].copies;
    schedule();
  },
  copies: (d) => {
    const out = $("#options output");
    out.textContent = clamp(+out.textContent + +d);
    schedule();
  },
};
