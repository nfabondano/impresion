// Drop global y pegado. Orden de lectura del drop (Chrome): text/uri-list → text/html (src del <img>) → files.
// Los datos solo son legibles durante `drop`: todo se copia de forma síncrona antes de cualquier `await`.

/** Tipo MIME de los arrastres internos (reordenar cartas): el drop global los ignora. */
export const INTERNAL_TYPE = "application/x-proxies-item";

/**
 * @typedef {{file: Blob, name: string}} NamedFile  `name` = ruta relativa si viene de una carpeta
 * @typedef {{url: string|null, html: string|null, text: string|null, files: NamedFile[]}} DropPayload
 */

/** URLs de un text/uri-list (RFC 2483: una por línea, `#` comenta). */
export function parseUriList(/** @type {string} */ text) {
  return text
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith("#"));
}

export function isHttpUrl(/** @type {string} */ s) {
  try {
    const u = new URL(s);
    return u.protocol === "http:" || u.protocol === "https:";
  } catch {
    return false;
  }
}

/** Primera URL http(s) entre uri-list y texto plano; `file://` (arrastre desde el gestor de archivos) no cuenta. */
export function pickUrl(/** @type {string} */ uriList, /** @type {string} */ plain) {
  const fromList = parseUriList(uriList).find(isHttpUrl);
  if (fromList) return fromList;
  const p = plain.trim();
  return !p.includes("\n") && isHttpUrl(p) ? p : null;
}

/** ¿Es un arrastre externo que la página debe aceptar? (se puede consultar `types` en dragover). */
export function isExternalDrag(/** @type {readonly string[]} */ types) {
  if (types.includes(INTERNAL_TYPE)) return false;
  return types.includes("Files") || types.includes("text/uri-list") || types.includes("text/plain");
}

/**
 * Recorre un FileSystemEntry (carpeta soltada) y devuelve sus archivos con ruta relativa a la carpeta padre.
 * @param {any} entry FileSystemEntry
 * @returns {Promise<NamedFile[]>}
 */
export async function walkEntry(entry) {
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
    return [{ file, name: entry.fullPath.replace(/^\//, "") }];
  }
  if (!entry.isDirectory) return [];
  const reader = entry.createReader();
  /** @type {any[]} */
  const children = [];
  for (;;) {
    // readEntries devuelve lotes (≈100); hay que llamar hasta que venga vacío
    const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
    if (!batch.length) break;
    children.push(...batch);
  }
  const nested = await Promise.all(children.map(walkEntry));
  return nested.flat();
}

/**
 * Copia síncrona del DataTransfer y lectura asíncrona de carpetas.
 * @param {DataTransfer} dt
 * @returns {Promise<DropPayload>}
 */
export async function readDataTransfer(dt) {
  const uriList = dt.getData("text/uri-list");
  const html = dt.getData("text/html") || null;
  const plain = dt.getData("text/plain");
  const entries = [];
  const looseFiles = [];
  for (const item of Array.from(dt.items ?? [])) {
    if (item.kind !== "file") continue;
    const entry = typeof item.webkitGetAsEntry === "function" ? item.webkitGetAsEntry() : null;
    if (entry) entries.push(entry);
    else {
      const f = item.getAsFile();
      if (f) looseFiles.push({ file: f, name: f.name });
    }
  }
  if (!entries.length && !looseFiles.length) {
    for (const f of Array.from(dt.files ?? [])) looseFiles.push({ file: f, name: f.name });
  }
  const walked = (await Promise.all(entries.map(walkEntry))).flat();
  const url = pickUrl(uriList, plain);
  return { url, html, text: url ? null : plain || null, files: [...walked, ...looseFiles] };
}

/**
 * Instala el drop en todo el documento. `onDrop` recibe lo que trajo el arrastre.
 * @param {{onDrop: (p: DropPayload) => void, overlay: HTMLElement}} opts
 */
export function installGlobalDrop({ onDrop, overlay }) {
  let depth = 0;
  const show = (/** @type {boolean} */ on) => overlay.classList.toggle("visible", on);
  const editable = (/** @type {EventTarget|null} */ t) =>
    t instanceof HTMLElement && (t.tagName === "TEXTAREA" || (t.tagName === "INPUT" && t.getAttribute("type") !== "file"));
  const textOnly = (/** @type {DataTransfer} */ dt) => !dt.types.includes("Files") && !dt.types.includes("text/uri-list");

  document.addEventListener("dragenter", (e) => {
    if (!e.dataTransfer || !isExternalDrag(e.dataTransfer.types)) return;
    depth++;
    show(true);
  });
  document.addEventListener("dragleave", (e) => {
    if (!e.dataTransfer || !isExternalDrag(e.dataTransfer.types)) return;
    depth = Math.max(0, depth - 1);
    if (depth === 0) show(false);
  });
  document.addEventListener("dragover", (e) => {
    if (!e.dataTransfer || !isExternalDrag(e.dataTransfer.types)) return;
    if (editable(e.target) && textOnly(e.dataTransfer)) return; // soltar texto dentro de un campo: nativo
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  });
  document.addEventListener("drop", (e) => {
    depth = 0;
    show(false);
    const dt = e.dataTransfer;
    if (!dt || !isExternalDrag(dt.types)) return;
    if (editable(e.target) && textOnly(dt)) return;
    e.preventDefault();
    readDataTransfer(dt).then(onDrop, (err) => console.error("drop ilegible", err));
  });
  // Soltar fuera de la ventana o cancelar con Esc no dispara drop en el documento.
  window.addEventListener("dragend", () => {
    depth = 0;
    show(false);
  });
}

/**
 * Ctrl+V fuera de campos de texto: imágenes → archivos; URL http(s) → importar URL; resto → texto.
 * @param {{onFiles: (f: NamedFile[]) => void, onUrl: (url: string) => void, onText: (t: string) => void}} handlers
 */
export function installPaste({ onFiles, onUrl, onText }) {
  document.addEventListener("paste", (e) => {
    const t = e.target;
    if (t instanceof HTMLElement && (t.isContentEditable || t.tagName === "TEXTAREA" || t.tagName === "INPUT")) return;
    const cd = e.clipboardData;
    if (!cd) return;
    const files = Array.from(cd.files).filter((f) => f.type.startsWith("image/"));
    if (files.length) {
      e.preventDefault();
      onFiles(files.map((f, i) => ({ file: f, name: f.name || `pegado-${i + 1}.png` })));
      return;
    }
    const text = cd.getData("text/plain");
    if (!text.trim()) return;
    e.preventDefault();
    const url = pickUrl("", text);
    if (url) onUrl(url);
    else onText(text);
  });
}
