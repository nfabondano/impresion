// Juegos de mesa: escribir cartas, ayudas y tableros con vista previa, y partir un tablero grande en hojas.
import { $, $$, api, btn, check, dialog, esc, icon, input, loading, notice, plural, segmented, select, tick, val } from "./ui.js";
import { formats, s } from "./state.js";
import { mutation, openProject } from "./editor.js";
import { persist } from "./board.js";

export const written = (item) => item.source.type === "design";
export const own = (item) => ["design", "split"].includes(item.source.type);

const THEMES = { neutro: "Oscuro", azul: "Azul", rojo: "Rojo", verde: "Verde", claro: "Claro, gasta menos tinta" };
const START = { kind: "carta", title: "", subtitle: "", mark: "", theme: "neutro", text: "", foot: "", size: 11 };
const PIECES = { box: ["Recuadro", "# Título"], point: ["Punto", "- "], tick: ["Casilla", "[ ] "], line: ["Línea para escribir", "___ "], track: ["Tira de números", "| 1 | 2 | 3 | 4 | 5 |"], row: ["Otra fila", "---"] };
const SAMPLE = "# Al empezar\nRoba **2 cartas**.\n\n# En tu turno\n- Mueve una vez.\n- Ataca o descansa.";
const draftKey = () => "borrador:" + s.project.id;

let editing, // carta que se rehace, o nada si es nueva
  behind = false, // la vista previa muestra el dorso
  version = 0,
  delay,
  file; // tablero que se va a partir

const paper = () => (editing ? editing.paper : s.tab === "plain" ? "plain" : "glossy");

/** Abrir el editor. Una carta nueva recupera el borrador que quedó sin guardar. */
export function writer(item, base) {
  editing = item || null;
  behind = false;
  let saved = base;
  if (!item && !base)
    try {
      saved = JSON.parse(localStorage[draftKey()] || "null");
    } catch {
      // Un borrador ilegible se descarta.
    }
  const d = item ? item.source.design : saved?.design || START,
    back = item ? item.source.back : saved?.back,
    card = item ? item.card : saved?.card || (formats[s.project.settings.default_card] ? s.project.settings.default_card : "mtg");
  const { custom, ...known } = formats;
  if (!known[card] && d.kind !== "tablero") known[card] = card.replace("x", " × ") + " mm";
  dialog(
    item ? "Editar carta" : "Escribir una carta",
    `<div class="writer"><div class="stack">
      ${segmented("kind", "Qué es", { carta: "Carta o ayuda", tablero: "Tablero de una hoja" }, d.kind)}
      <div class="pair"><div id="cardsize">${select("cardsize", "Tamaño", known, card)}</div>${select("theme", "Fondo", THEMES, d.theme)}</div>
      ${input("title", "Título", d.title, "text", 'maxlength="200" autofocus')}
      <div class="pair">${input("subtitle", "Subtítulo", d.subtitle, "text", 'maxlength="200"')}${input("mark", "Marca (hasta 4 letras)", d.mark, "text", 'maxlength="4"')}</div>
      <div><div class="between"><span class="label">Texto</span>${d.text ? "" : btn("sample", "Poner un ejemplo", "", "link")}</div>
      <div class="flex wrap pieces">${Object.entries(PIECES).map(([k, [name]]) => btn("piece:" + k, name, "", "small")).join("")}</div>
      <textarea name="text" rows="10" aria-label="Texto de la carta" placeholder="# Título del recuadro&#10;Lo que dice. Con **negrita** si quieres.&#10;- Un punto">${esc(d.text)}</textarea></div>
      <details ${back ? "open" : ""}><summary>Dorso</summary><div class="stack">${check("hasback", "Esta carta lleva dorso", !!back)}<div class="pair">${input("backtitle", "Título del dorso", back?.title || "", "text", 'maxlength="200"')}${input("backmark", "Marca", back?.mark || "", "text", 'maxlength="4"')}</div>${input("backsub", "Subtítulo", back?.subtitle || "", "text", 'maxlength="200"')}${select("backtheme", "Fondo del dorso", THEMES, back?.theme || d.theme)}<small>Se imprime si eliges dos caras en el papel.</small></div></details>
      <details><summary>Pie, letra y copias</summary><div class="stack">${input("foot", "Pie de la carta", d.foot, "text", 'maxlength="200"')}<div class="pair">${input("size", "Letra más grande (puntos)", d.size, "number", 'min="5.5" max="24" step=".1"')}${input("copies", "Copias", item?.qty || saved?.qty || 1, "number", 'min="1" max="99"')}</div><small>Si el texto no cabe, la letra se reduce sola.</small></div></details>
    </div>
    <div class="stack sample"><div id="look">${loading("Dibujando…")}</div><div class="between"><small id="fitnote" role="status"></small><span id="turn"></span></div></div></div>
    <div class="actions end">${item ? "" : btn("saveanother", "Guardar y escribir otra", "plus")}${btn("savedesign", item ? "Guardar cambios" : "Añadir al proyecto", "check", "primary")}</div>`,
  );
  const form = $(".writer");
  form.oninput = () => {
    if (!editing) localStorage[draftKey()] = JSON.stringify(read());
    look();
  };
  // Al tocar el dorso se muestra el dorso, y al volver al frente, el frente.
  form.onfocusin = (e) => {
    const now = /^(hasback|back)/.test(e.target.name || "");
    if (!e.target.name || now === behind || (now && !tick("hasback"))) return;
    behind = now;
    look(0);
  };
  look(0);
}
function read() {
  const design = Object.fromEntries(["kind", "title", "subtitle", "mark", "theme", "text", "foot"].map((k) => [k, val(k)]));
  design.size = Math.min(24, Math.max(5.5, +val("size") || START.size));
  const back = tick("hasback") ? { kind: "dorso", title: val("backtitle"), subtitle: val("backsub"), mark: val("backmark"), theme: val("backtheme") } : null;
  // Un tablero ya creado conserva su medida: la hoja pudo cambiar después.
  const board = design.kind === "tablero";
  const kept = board && editing?.source.design.kind === "tablero";
  return { design, back, card: kept ? editing.card : board ? "hoja" : val("cardsize"), qty: Math.min(99, Math.max(1, Math.round(+val("copies")) || 1)) };
}
function look(wait = 250) {
  const id = ++version;
  clearTimeout(delay);
  $("#cardsize").hidden = val("kind") === "tablero";
  $('[data-action="piece:row"]').hidden = val("kind") !== "tablero";
  const { back } = read();
  if (!back) behind = false;
  $("#turn").innerHTML = back ? btn("turnsample", behind ? "Ver el frente" : "Ver el dorso", "refresh", "small") : "";
  delay = setTimeout(async () => {
    if (id !== version || !$("#look")) return;
    const now = read();
    try {
      const r = await api("designs/preview", { design: behind ? now.back : now.design, card: now.card, paper: paper() });
      if (id !== version || !$("#look")) return;
      $("#look").innerHTML = `<img alt="Vista previa" src="data:image/jpeg;base64,${r.image}">`;
      $("#fitnote").className = r.size < 6.5 && !behind ? "bad" : "";
      $("#fitnote").textContent = behind || !now.design.text.trim() ? "" : `Letra de ${String(r.size).replace(".", ",")} puntos${r.size < 6.5 ? ". Es muy pequeña: acorta el texto" : r.size < now.design.size ? ", ajustada para que quepa" : ""}`;
    } catch (e) {
      if (id !== version || !$("#fitnote")) return;
      $("#fitnote").className = "bad";
      $("#fitnote").textContent = e.message;
    }
  }, wait);
}
async function store() {
  const body = read();
  if (!body.design.title.trim() && !body.design.text.trim()) throw Error("Escribe un título o un texto.");
  await persist();
  await mutation("/designs", { ...body, paper: paper(), item: editing?.id });
  localStorage.removeItem(draftKey());
  return body;
}

// ------------------------------------------------------------------ partir un tablero

export function cutter(chosen) {
  file = chosen;
  dialog(
    "Partir un tablero en hojas",
    `<div class="writer"><div class="stack">${segmented("sheets", "Repartir en", { 2: "2 hojas", 3: "3 hojas", 4: "4 hojas", 0: "Tamaño real" }, "2")}
      <p id="cutnote" role="status"></p>
      ${input("overlap", "Solape para pegar (mm)", 10, "number", 'min="0" max="40" step="1"')}${input("cutname", "Nombre", chosen.name.replace(/\.[^.]+$/, ""), "text", 'maxlength="150"')}${input("credit", "Autoría, escrita bajo cada hoja (opcional)", "", "text", 'maxlength="120"')}</div>
    <div class="stack sample"><div id="look">${loading("Leyendo el tablero…")}</div><small>Los marcos naranjas son las hojas. Donde se cruzan está el solape.</small></div></div>
    <div class="actions end">${btn("savecut", "Añadir al proyecto", "check", "primary")}</div>`,
  );
  $(".writer").oninput = () => cut(300);
  return cut(0);
}
function slices(look) {
  const form = new FormData();
  form.append("file", file);
  for (const [k, v] of Object.entries({ sheets: val("sheets"), overlap: val("overlap") || 0, credit: val("credit"), name: val("cutname"), paper: s.tab === "plain" ? "plain" : "glossy", look })) form.append(k, v);
  return api(`projects/${s.project.id}/split`, form);
}
function cut(wait) {
  const id = ++version;
  clearTimeout(delay);
  return new Promise((done) => {
    delay = setTimeout(async () => {
      try {
        const r = await slices(true);
        if (id !== version || !$("#look")) return;
        $("#look").innerHTML = `<div class="cutpic"><img alt="Tablero completo" src="data:image/jpeg;base64,${r.image}">${r.boxes.map(([a, b, c, d], n) => `<div style="left:${a}%;top:${b}%;width:${c - a}%;height:${d - b}%"><b>${n + 1}</b></div>`).join("")}</div>`;
        $("#cutnote").textContent = `${plural(r.sheets, "hoja")}, ${r.scale === 100 ? "a tamaño real" : `al ${String(r.scale).replace(".", ",")} % del original`}. El tablero mide ${r.size.join(" × ")} mm.`;
      } catch (e) {
        if (id === version && $("#cutnote")) {
          $("#cutnote").textContent = e.message;
          $("#look").innerHTML = "";
        }
      } finally {
        done();
      }
    }, wait);
  });
}
/** Elegir el archivo y abrir el diálogo. */
function pickBoard() {
  const el = Object.assign(document.createElement("input"), { type: "file", accept: "image/*,.pdf" });
  el.onchange = () => el.files[0] && document.dispatchEvent(new CustomEvent("work", { detail: () => cutter(el.files[0]) }));
  el.click();
}
export const actions = {
  write: () => writer(),
  rewrite: async (id) => {
    await persist();
    return writer(s.project.items.find((i) => i.id === id));
  },
  sample: () => {
    const box = $("[name=text]");
    box.value = SAMPLE;
    $("[data-action=sample]")?.remove();
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.focus();
  },
  piece: (kind) => {
    const box = $("[name=text]"),
      at = box.selectionStart;
    const before = box.value.slice(0, at);
    // Cada marca va al principio de una línea.
    box.setRangeText((before && !before.endsWith("\n") ? "\n" : "") + PIECES[kind][1], at, box.selectionEnd, "end");
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.focus();
  },
  turnsample: () => {
    behind = !behind;
    look(0);
  },
  savedesign: async () => {
    const was = editing;
    await store();
    notice(was ? "Carta actualizada" : "Carta añadida");
  },
  saveanother: async () => {
    const { design, ...rest } = await store();
    notice("Carta añadida. Escribe la siguiente.");
    // La siguiente del mismo mazo: igual formato, texto en blanco.
    writer(null, { ...rest, qty: 1, design: { ...design, title: "", subtitle: "", text: "" } });
  },
  cutboard: pickBoard,
  cutgrid: () => cutter(s.gridFile),
  savecut: async () => {
    await persist();
    const before = structuredClone(s.project);
    const r = await slices(false);
    s.undo.push(before);
    s.redo = [];
    s.project = r.project;
    s.selection = new Set(r.added);
    $("dialog").close();
    document.dispatchEvent(new CustomEvent("board"));
    notice(`${plural(r.sheets, "hoja añadida", "hojas añadidas")}`);
  },
  newgame: () =>
    dialog(
      "Juego de mesa",
      `<p>Un proyecto para las cartas, ayudas y tableros de un juego. Se reparten e imprimen como cualquier mazo.</p>${input("name", "Nombre del juego", "", "text", 'autofocus maxlength="200"')}
      <div class="choices">${btn("creategame:write", "Escribir cartas", "edit")}${btn("creategame:cutboard", "Partir un tablero", "grid")}${btn("creategame:add", "Traer archivos", "folder")}</div>`,
    ),
  creategame: async (next) => {
    const name = val("name").trim();
    if (!name) throw Error("Escribe el nombre del juego.");
    const project = await api("projects", { name });
    Object.assign(project.settings, { default_card: "65x100", back_mode: "front" });
    await api("projects/" + project.id, project, "PUT");
    $("dialog").close();
    await openProject(project.id);
    return next === "write" ? writer() : document.dispatchEvent(new CustomEvent("work", { detail: next }));
  },
};
