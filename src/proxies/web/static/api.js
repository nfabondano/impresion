// Cliente del API local (/api). Contrato en docs/handoff-ui.md; errores {"error": {code, message, details}}.

/**
 * @typedef {{sha256: string, ext: "png"|"jpg"|"webp", width: number, height: number, source_url: string|null}} ImageRef
 * @typedef {{id: string, name: string, qty: number, front: ImageRef, back: ImageRef|null, card: string,
 *   oversized: boolean, source: Record<string, any>}} Item
 * @typedef {{page: string, quality: "normal"|"premium", bleed_mm: number|null, gap_mm: number, backs: string,
 *   offset_back_mm: [number, number], cut_lines: "marks"|"full"|"none", margin_mm: number,
 *   jpeg_quality: number|null, resample_dpi: number, sharpen: number,
 *   oversized_backs: string, fill_mixed: boolean}} RenderSettings
 * @typedef {{id: string, name: string, created_at: string, updated_at: string, items: Item[],
 *   settings: RenderSettings}} Project
 * @typedef {{id: string, name: string, created_at: string, updated_at: string, items: number, cards: number}} ProjectSummary
 * @typedef {{line: number|null, ref: string|null, message: string}} ImportIssue
 * @typedef {{added: Item[], images: ImageRef[], errors: ImportIssue[]}} ImportResponse
 * @typedef {{kind: "standard"|"oversized", pages: number, cols: number, rows: number, rotated: boolean,
 *   per_page: number, min_dpi: number, warnings: string[], cards: number, card: string, bleed_mm: number,
 *   url: string|null, duplex: boolean|null, filler_cards: number, mixed_sheets?: number}} RenderedGroup
 * @typedef {{key: string, label: string, per_card: number, total: number}} TierPrice
 * @typedef {{cards: number, unpriced: number, cost: number, prices: TierPrice[]}} Quote
 * @typedef {{name: string, width_mm: number, height_mm: number, corner_mm: number, note: string}} CardPreset
 * @typedef {{name: string, width_mm: number, height_mm: number, margin_mm: number}} PagePreset
 * @typedef {{cards: CardPreset[], pages: PagePreset[]}} Presets
 * @typedef {{id: string, name: string, set: string, set_name: string, collector_number: string,
 *   released_at: string|null, lang: string, layout: string, oversized: boolean, digital: boolean,
 *   two_faced: boolean, preview: string|null}} Print
 * @typedef {{label: string, printer: string|null, page: string, duplex: "auto"|"manual"|"none",
 *   quality: "draft"|"normal"|"high", media_type: string|null, media_source: string|null,
 *   offset_back_mm: [number, number], reverse_backs: boolean, calibrated_on?: string|null}} PaperProfile
 * @typedef {{kind: "mantenimiento"|"calibracion", reason: string, command: string}} ControlNeed
 * @typedef {{printers: string[], default_printer: string|null, cups_error: string|null, default_profile: string,
 *   profiles: Record<string, PaperProfile>}} PrintSetup
 */

export class ApiError extends Error {
  /**
   * @param {number} status
   * @param {string} code
   * @param {string} message
   * @param {any} [details]
   */
  constructor(status, code, message, details) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

/**
 * @param {string} path
 * @param {RequestInit & {json?: any}} [opts]
 * @returns {Promise<any>} JSON de la respuesta, o null en 204
 */
async function request(path, opts = {}) {
  const { json, ...init } = opts;
  if (json !== undefined) {
    init.body = JSON.stringify(json);
    init.headers = { "Content-Type": "application/json", ...init.headers };
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(0, "network_error", `sin conexión con el servidor local: ${e instanceof Error ? e.message : e}`);
  }
  if (res.status === 204) return null;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const err = body?.error;
    throw new ApiError(res.status, err?.code ?? "http_error", err?.message ?? `HTTP ${res.status}`, err?.details);
  }
  return body;
}

/** Texto legible de un error del API (incluye los `loc` de validation_error). */
export function describeError(e) {
  if (!(e instanceof ApiError)) return e instanceof Error ? e.message : String(e);
  if (e.code === "validation_error" && Array.isArray(e.details)) {
    const parts = e.details.map((d) => `${(d.loc ?? []).filter((l) => l !== "body").join(".")}: ${d.msg}`);
    return `${e.message}: ${parts.join("; ")}`;
  }
  return e.message;
}

const enc = encodeURIComponent;
const projectPath = (/** @type {string} */ id) => `/api/projects/${enc(id)}`;

export const api = {
  /** @returns {Promise<Presets>} */
  presets: () => request("/api/presets"),

  /** @returns {Promise<ProjectSummary[]>} */
  listProjects: () => request("/api/projects"),
  /** @returns {Promise<Project>} */
  createProject: (/** @type {string} */ name) => request("/api/projects", { method: "POST", json: { name } }),
  /** @returns {Promise<Project>} */
  getProject: (/** @type {string} */ id) => request(projectPath(id)),
  /** @returns {Promise<Project>} */
  putProject: (/** @type {Project} */ project) => request(projectPath(project.id), { method: "PUT", json: project }),
  /** @returns {Promise<null>} */
  deleteProject: (/** @type {string} */ id) => request(projectPath(id), { method: "DELETE" }),
  /** @returns {Promise<Project>} */
  duplicateProject: (/** @type {string} */ id) => request(`${projectPath(id)}/duplicate`, { method: "POST" }),

  /** @returns {Promise<ImportResponse>} */
  importText: (/** @type {string} */ id, /** @type {string} */ text) =>
    request(`${projectPath(id)}/import/text`, { method: "POST", json: { text } }),
  /**
   * Mazo de un sitio con API pública (archidekt, moxfield).
   * @param {string} id
   * @param {"archidekt"|"moxfield"} importer
   * @param {{ref: string, include_maybeboard?: boolean, include_sideboard?: boolean}} body
   * @returns {Promise<ImportResponse>}
   */
  importDeck: (id, importer, body) => request(`${projectPath(id)}/import/${importer}`, { method: "POST", json: body }),
  /**
   * XML de pedido de MPC Autofill (las imágenes salen de Google Drive).
   * @param {string} id
   * @param {{xml: string, card?: string}} body
   * @returns {Promise<ImportResponse>}
   */
  importMpcfill: (id, body) => request(`${projectPath(id)}/import/mpcfill`, { method: "POST", json: body }),
  /** @returns {Promise<ImportResponse>} */
  importUrl: (/** @type {string} */ id, /** @type {{url: string, html?: string, card?: string}} */ body) =>
    request(`${projectPath(id)}/import/url`, { method: "POST", json: body }),
  /**
   * @param {string} id
   * @param {{file: Blob, name: string}[]} files  `name` puede llevar ruta relativa (front/…, back/…, cards.txt)
   * @param {"front"|"back"|"auto"} role
   * @param {string} card
   * @returns {Promise<ImportResponse>}
   */
  importFiles: (id, files, role, card) => {
    const fd = new FormData();
    for (const f of files) fd.append("files", f.file, f.name);
    fd.append("role", role);
    fd.append("card", card);
    return request(`${projectPath(id)}/import/files`, { method: "POST", body: fd });
  },

  /** @returns {Promise<Item>} */
  patchItem: (
    /** @type {string} */ id,
    /** @type {string} */ itemId,
    /** @type {{qty?: number, name?: string, card?: string, back?: string|null}} */ patch,
  ) => request(`${projectPath(id)}/items/${enc(itemId)}`, { method: "PATCH", json: patch }),
  deleteItem: (/** @type {string} */ id, /** @type {string} */ itemId) =>
    request(`${projectPath(id)}/items/${enc(itemId)}`, { method: "DELETE" }),
  clearItems: (/** @type {string} */ id) => request(`${projectPath(id)}/items`, { method: "DELETE" }),
  reorderItems: (/** @type {string} */ id, /** @type {string[]} */ ids) =>
    request(`${projectPath(id)}/items/reorder`, { method: "POST", json: { ids } }),

  /**
   * Con `settings` el servidor las guarda en el proyecto. `dry` → solo grid/páginas, sin PDF.
   * `quote`: precios de las cartas normales (pricing.quote).
   * @param {string} id
   * @param {RenderSettings|null} settings
   * @param {boolean} [dry]
   * @returns {Promise<{results: RenderedGroup[], quote: Quote}>}
   */
  render: (id, settings, dry = false) =>
    request(`${projectPath(id)}/render${dry ? "?dry=1" : ""}`, {
      method: "POST",
      ...(settings ? { json: settings } : {}),
    }),

  /**
   * Último PDF generado que sigue en disco; 404 `render_not_found` si no hay.
   * @returns {Promise<{generated_at: string, backs: string, results: RenderedGroup[], stale: boolean}>}
   */
  lastRender: (/** @type {string} */ id) => request(`${projectPath(id)}/render/last`),

  /**
   * Impresiones de una carta por nombre exacto, de la más reciente a la más antigua.
   * @returns {Promise<{prints: Print[]}>}
   */
  prints: (/** @type {string} */ name) => request(`/api/scryfall/prints?name=${enc(name)}`),

  /** @returns {Promise<Item>} */
  setItemArt: (/** @type {string} */ id, /** @type {string} */ itemId, /** @type {string} */ scryfallId) =>
    request(`${projectPath(id)}/items/${enc(itemId)}/art`, { method: "POST", json: { scryfall_id: scryfallId } }),

  /** @returns {Promise<PrintSetup>} */
  printSetup: () => request("/api/print/setup"),
  /**
   * Trabajos que se enviarían para el último PDF de `kind` con ese perfil (dúplex manual → frentes, dorsos),
   * y hojas de control pendientes antes de imprimir (mantenimiento, calibración).
   * @returns {Promise<{profile: string, steps: string[], control?: ControlNeed[]}>}
   */
  printPlan: (/** @type {string} */ id, /** @type {string} */ kind, /** @type {string} */ profile) =>
    request(`${projectPath(id)}/print/${kind}?profile=${enc(profile)}`),
  /** @returns {Promise<{job: string, label: string}>} */
  printStep: (/** @type {string} */ id, /** @type {string} */ kind, /** @type {string} */ profile, /** @type {number} */ step) =>
    request(`${projectPath(id)}/print/${kind}`, { method: "POST", json: { profile, step } }),

  /** @returns {Promise<{names: string[]}>} */
  autocomplete: (/** @type {string} */ q, /** @type {AbortSignal} */ signal) =>
    request(`/api/scryfall/autocomplete?q=${enc(q)}`, { signal }),
};

export const urls = {
  image: (/** @type {string} */ sha) => `/api/images/${sha}`,
  thumb: (/** @type {string} */ sha) => `/api/images/${sha}/thumb`,
  /** @param {{page: string, card: string, dx: number, dy: number, margin: number}} p */
  calibration: (p) =>
    `/api/calibration.pdf?${new URLSearchParams({
      page: p.page,
      card: p.card,
      dx: String(p.dx),
      dy: String(p.dy),
      margin: String(p.margin),
    })}`,
};
