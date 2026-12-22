// Previsualización con pdf.js (vendorizado) del mismo PDF que se imprime: páginas en columna, zoom, salto a
// página, etiqueta FRENTE/DORSO y pestañas estándar/oversized. Las páginas se pintan al entrar en pantalla.

import { pageLabel } from "./state.js";

/** @typedef {import("./api.js").RenderedGroup} RenderedGroup */

const PDFJS = "/vendor/pdfjs/pdf.min.mjs";
const WORKER = "/vendor/pdfjs/pdf.worker.min.mjs";
const KIND_LABEL = { standard: "Estándar", oversized: "Oversized" };

/** @type {Promise<any>|null} */
let pdfjsPromise = null;
function loadPdfjs() {
  pdfjsPromise ??= import(PDFJS).then((mod) => {
    mod.GlobalWorkerOptions.workerSrc = WORKER;
    return mod;
  });
  return pdfjsPromise;
}

/**
 * @param {{root: HTMLElement, tabs: HTMLElement, pages: HTMLElement, zoom: HTMLInputElement, zoomLabel: HTMLElement,
 *   jump: HTMLInputElement, total: HTMLElement, open: HTMLAnchorElement,
 *   onKind?: (kind: "standard"|"oversized"|null) => void}} el  onKind: grupo visible (null sin PDF)
 */
export function createPreview(el) {
  /** @type {{results: RenderedGroup[], backs: string}|null} */
  let output = null;
  let kind = /** @type {"standard"|"oversized"} */ ("standard");
  /** @type {any} PDFDocumentProxy */
  let doc = null;
  /** @type {any} PDFDocumentLoadingTask: en pdf.js 6 solo la tarea tiene destroy() */
  let loadingTask = null;
  let loadSeq = 0;
  /** @type {IntersectionObserver|null} */
  let observer = null;
  /** @type {Map<number, {fig: HTMLElement, canvas: HTMLCanvasElement, task: any, scale: number}>} */
  const slots = new Map();
  /** @type {{width: number, height: number}} tamaño en puntos de la página 1 (todas iguales en un PDF de proxies) */
  let base = { width: 595, height: 842 };

  const zoom = () => Number(el.zoom.value) / 100;

  function reset() {
    observer?.disconnect();
    observer = null;
    for (const s of slots.values()) s.task?.cancel();
    slots.clear();
    el.pages.replaceChildren();
    loadingTask?.destroy();
    loadingTask = null;
    doc = null;
  }

  function renderTabs() {
    const results = output?.results ?? [];
    el.tabs.replaceChildren();
    el.tabs.hidden = results.length < 2;
    for (const r of results) {
      const b = document.createElement("button");
      b.type = "button";
      b.role = "tab";
      b.textContent = `${KIND_LABEL[r.kind]} · ${r.pages} págs`;
      b.setAttribute("aria-selected", String(r.kind === kind));
      b.addEventListener("click", () => {
        if (kind === r.kind) return;
        kind = r.kind;
        load();
        el.onKind?.(kind);
      });
      el.tabs.append(b);
    }
  }

  /** Escala pdf.js para que la página ocupe `zoom` del ancho disponible. */
  function scaleFor() {
    const width = Math.max(200, el.pages.clientWidth - 24);
    return (width * zoom()) / base.width;
  }

  function sizeFigures() {
    const scale = scaleFor();
    for (const s of slots.values()) {
      s.fig.style.width = `${Math.floor(base.width * scale)}px`;
      s.canvas.style.aspectRatio = `${base.width} / ${base.height}`;
    }
  }

  /** @param {number} n */
  async function paint(n) {
    const s = slots.get(n);
    if (!s || !doc) return;
    const scale = scaleFor();
    if (s.scale === scale) return;
    s.task?.cancel();
    s.task = null;
    s.scale = scale; // antes del await: otra llamada con la misma escala no repinta
    const page = await doc.getPage(n);
    if (s.scale !== scale || !doc) return;
    const dpr = window.devicePixelRatio || 1;
    const viewport = page.getViewport({ scale });
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(viewport.width * dpr);
    canvas.height = Math.floor(viewport.height * dpr);
    canvas.style.aspectRatio = `${viewport.width} / ${viewport.height}`;
    canvas.setAttribute("aria-label", s.canvas.getAttribute("aria-label") ?? "");
    const task = page.render({ canvas, viewport, transform: dpr === 1 ? null : [dpr, 0, 0, dpr, 0, 0] });
    s.task = task;
    try {
      await task.promise;
    } catch (e) {
      if (e?.name !== "RenderingCancelledException") console.error(`página ${n}`, e);
      if (s.task === task) s.scale = 0;
      return;
    }
    if (s.task !== task) return;
    s.task = null;
    s.canvas.replaceWith(canvas);
    s.canvas = canvas;
  }

  /** @param {number} n */
  function release(n) {
    const s = slots.get(n);
    if (!s || !s.scale) return;
    s.task?.cancel();
    s.task = null;
    s.scale = 0;
    const blank = document.createElement("canvas");
    blank.width = blank.height = 1;
    blank.style.aspectRatio = `${base.width} / ${base.height}`;
    blank.setAttribute("aria-label", s.canvas.getAttribute("aria-label") ?? "");
    s.canvas.replaceWith(blank);
    s.canvas = blank;
  }

  async function load() {
    renderTabs();
    reset();
    const result = output?.results.find((r) => r.kind === kind);
    el.root.dataset.state = result ? "loading" : "empty";
    el.open.hidden = !result?.url;
    el.total.textContent = "";
    if (!result?.url || !output) return;
    el.open.href = result.url;
    const seq = ++loadSeq;
    // cada grupo tiene su dorso (planos: oversized_backs); renders antiguos sin `duplex` → el común
    const backs = result.duplex == null ? output.backs : result.duplex ? "auto" : "none";
    try {
      const pdfjs = await loadPdfjs();
      if (seq !== loadSeq) return;
      loadingTask = pdfjs.getDocument({ url: result.url });
      const loaded = await loadingTask.promise;
      if (seq !== loadSeq) return; // reset() ya destruyó esa tarea
      doc = loaded;
      const first = await doc.getPage(1);
      const vp = first.getViewport({ scale: 1 });
      base = { width: vp.width, height: vp.height };
    } catch (e) {
      if (seq !== loadSeq) return;
      el.root.dataset.state = "error";
      el.total.textContent = `No se pudo abrir el PDF: ${e instanceof Error ? e.message : e}`;
      return;
    }
    if (seq !== loadSeq) return;
    el.root.dataset.state = "ready";
    el.total.textContent = `de ${doc.numPages}`;
    el.jump.max = String(doc.numPages);
    el.jump.value = "1";
    observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const n = Number(/** @type {HTMLElement} */ (entry.target).dataset.page);
          if (entry.isIntersecting) paint(n);
          else release(n);
        }
      },
      { root: el.pages, rootMargin: "150% 0px" },
    );
    for (let n = 1; n <= doc.numPages; n++) {
      const fig = document.createElement("figure");
      fig.className = "pdf-page";
      fig.dataset.page = String(n);
      const label = pageLabel(n, backs);
      const cap = document.createElement("figcaption");
      cap.innerHTML = `<span class="side side-${label === "FRENTE" ? "front" : "back"}">${label}</span> <span>${n} / ${doc.numPages}</span>`;
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 1;
      canvas.setAttribute("aria-label", `Página ${n}, ${label.toLowerCase()}`);
      fig.append(cap, canvas);
      el.pages.append(fig);
      slots.set(n, { fig, canvas, task: null, scale: 0 });
      observer.observe(fig);
    }
    sizeFigures();
  }

  function rescale() {
    el.zoomLabel.textContent = `${el.zoom.value} %`;
    if (!doc) return;
    sizeFigures();
    for (const [n, s] of slots) {
      const r = s.fig.getBoundingClientRect();
      const view = el.pages.getBoundingClientRect();
      if (r.bottom > view.top - view.height && r.top < view.bottom + view.height) paint(n);
      else release(n);
    }
  }

  el.zoom.addEventListener("input", rescale);
  el.jump.addEventListener("change", () => {
    const n = Math.max(1, Math.min(Number(el.jump.value) || 1, doc?.numPages ?? 1));
    el.jump.value = String(n);
    slots.get(n)?.fig.scrollIntoView({ block: "start" });
  });
  el.pages.addEventListener(
    "scroll",
    () => {
      const top = el.pages.getBoundingClientRect().top;
      for (const [n, s] of slots) {
        const r = s.fig.getBoundingClientRect();
        if (r.bottom > top + 40) {
          if (document.activeElement !== el.jump) el.jump.value = String(n);
          break;
        }
      }
    },
    { passive: true },
  );
  let resizeTimer = 0;
  new ResizeObserver(() => {
    clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(rescale, 150);
  }).observe(el.pages);

  return {
    /** @param {{results: RenderedGroup[], backs: string}|null} next */
    show(next) {
      if (next === output) return;
      output = next;
      if (!output?.results.some((r) => r.kind === kind)) kind = output?.results[0]?.kind ?? "standard";
      load();
      el.onKind?.(output ? kind : null);
    },
  };
}
