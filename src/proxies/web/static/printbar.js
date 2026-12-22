// Barra de impresión bajo la previsualización: perfil de papel → botones con los trabajos `lp` del PDF visible.
// El servidor decide los pasos (una cara, dúplex automático, o frentes + dorsos en dúplex manual).

import { api, describeError, urls } from "./api.js";
import { controlLine } from "./state.js";

/** @typedef {import("./api.js").PrintSetup} PrintSetup */

const PROFILE_KEY = "proxies.printProfile";

/**
 * @param {{root: HTMLElement, profile: HTMLSelectElement, steps: HTMLElement, offset: HTMLButtonElement,
 *   note: HTMLElement, control: HTMLElement}} el
 * @param {{projectId: () => string|null, offset: () => [number, number],
 *   applyOffset: (o: [number, number]) => void, notify: (msg: string, kind?: string) => void}} deps
 */
export function createPrintBar(el, deps) {
  /** @type {PrintSetup|null} */
  let setup = null;
  /** @type {"standard"|"oversized"|null} */
  let kind = null;
  let seq = 0;

  const profile = () => (setup ? setup.profiles[el.profile.value] : undefined);

  async function loadSetup() {
    try {
      setup = await api.printSetup();
    } catch (e) {
      el.note.textContent = `Impresión no disponible: ${describeError(e)}`;
      return;
    }
    let saved = null;
    try {
      saved = localStorage.getItem(PROFILE_KEY);
    } catch {}
    const names = Object.keys(setup.profiles);
    const current = saved && names.includes(saved) ? saved : setup.default_profile;
    el.profile.replaceChildren(
      ...names.map((n) => {
        const o = document.createElement("option");
        o.value = n;
        o.textContent = n;
        o.title = /** @type {PrintSetup} */ (setup).profiles[n].label;
        o.selected = n === current;
        return o;
      }),
    );
    refresh();
  }

  /** Pide los pasos al servidor y pinta un botón por paso. */
  async function refresh() {
    const id = deps.projectId();
    el.root.hidden = !setup || !kind || !id;
    if (el.root.hidden || !setup || !kind || !id) return;
    const prof = profile();
    renderNote();
    const mine = ++seq;
    el.steps.replaceChildren();
    el.control.replaceChildren();
    el.control.hidden = true;
    if (setup.cups_error || !setup.printers.length) return;
    let plan;
    try {
      plan = await api.printPlan(id, kind, el.profile.value);
    } catch (e) {
      if (mine === seq) el.note.textContent = describeError(e);
      return;
    }
    if (mine !== seq) return;
    renderControl(plan.control ?? [], prof);
    el.steps.replaceChildren(
      ...plan.steps.map((label, i) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = i === 0 ? "primary" : "";
        b.textContent = plan.steps.length > 1 ? label.split(":")[0] : "Imprimir";
        b.title = `${label} · ${prof?.label ?? ""}`;
        b.addEventListener("click", () => send(id, /** @type {"standard"|"oversized"} */ (kind), i, label, b));
        return b;
      }),
    );
  }

  /**
   * @param {string} id @param {"standard"|"oversized"} k @param {number} step @param {string} label
   * @param {HTMLButtonElement} button
   */
  async function send(id, k, step, label, button) {
    button.disabled = true;
    try {
      const res = await api.printStep(id, k, el.profile.value, step);
      deps.notify(`Enviado a la impresora: ${label} (trabajo ${res.job})`);
    } catch (e) {
      deps.notify(describeError(e), "error");
    } finally {
      button.disabled = false;
    }
  }

  /**
   * Hojas de control pendientes encima de los botones; la de calibración enlaza la hoja con la página y offset
   * del perfil (la misma que `proxies calib --profile X`).
   * @param {import("./api.js").ControlNeed[]} needs @param {import("./api.js").PaperProfile|undefined} prof
   */
  function renderControl(needs, prof) {
    el.control.hidden = !needs.length;
    el.control.replaceChildren(
      ...needs.map((need) => {
        const p = document.createElement("p");
        p.textContent = controlLine(need);
        if (need.kind === "calibracion" && prof) {
          const [dx, dy] = prof.offset_back_mm;
          const a = document.createElement("a");
          a.href = urls.calibration({ page: prof.page, card: "mtg", dx, dy, margin: 5 });
          a.target = "_blank";
          a.rel = "noopener";
          a.textContent = "Abrir hoja de calibración";
          p.append(" · ", a);
        }
        return p;
      }),
    );
  }

  function renderNote() {
    const prof = profile();
    if (!setup) return;
    if (setup.cups_error) {
      el.note.textContent = `CUPS: ${setup.cups_error}`;
    } else if (!setup.printers.length) {
      el.note.textContent = "No hay impresoras en CUPS: añade la L8180 (docs/impresion-l8180.md).";
    } else if (prof) {
      const [dx, dy] = deps.offset();
      const [pdx, pdy] = prof.offset_back_mm;
      const differs = dx !== pdx || dy !== pdy;
      el.offset.hidden = !differs;
      el.note.textContent =
        `${prof.label} · página ${prof.page}` +
        (differs ? ` · offset del perfil ${pdx},${pdy} ≠ el del proyecto ${dx},${dy}` : "");
      return;
    }
    el.offset.hidden = true;
  }

  el.profile.addEventListener("change", () => {
    try {
      localStorage.setItem(PROFILE_KEY, el.profile.value);
    } catch {}
    refresh();
  });
  el.offset.addEventListener("click", () => {
    const prof = profile();
    if (!prof) return;
    deps.applyOffset(prof.offset_back_mm);
    deps.notify("Offset del perfil aplicado: vuelve a generar el PDF antes de imprimir");
    renderNote();
  });

  loadSetup();

  return {
    /** Grupo visible en la preview (null si no hay PDF). */
    setKind(/** @type {"standard"|"oversized"|null} */ k) {
      kind = k;
      refresh();
    },
    /** El formulario cambió (offset): recalcula el aviso sin volver a pedir los pasos. */
    settingsChanged() {
      renderNote();
    },
  };
}
