// Papel, color y caras de cada uso. Se guarda al elegir y se recuerda para la próxima vez.
import { $, api, btn, esc, segmented, select, thumb, val } from "./ui.js";
import { s } from "./state.js";

export const USES = { glossy: "Cartas · Papel brillante", plain: "Cartas · Papel normal", documents: "Documentos", photos: "Fotos" };
const PAGES = { Letter: "Carta", A4: "A4", Legal: "Oficio" };
const KINDS = { plain: "Papel normal", glossy: "Fotográfico brillante", matte: "Fotográfico mate" };
const SLOTS = { Cassette2: "Bandeja 2", RearPaperFeed: "Entrada posterior" };
const allowed = (use) => ({ glossy: ["glossy", "matte"], plain: ["plain"] })[use] || Object.keys(KINDS);
const pick = (all, keys) => Object.fromEntries(keys.map((k) => [k, all[k]]));

export const describe = (use) => {
  const c = s.prefs.setups[use];
  return `${PAGES[c.page]} · ${SLOTS[c.slot].toLowerCase()}${c.color ? "" : " · gris"}${c.sides === "two" ? " · dos caras" : ""}`;
};
/** Si la impresora voltea sola la hoja. Las reglas completas están en domain/profiles.py. */
const manual = (c) => c.sides === "two" && (c.kind === "glossy" || c.page === "Legal");

export function setupForm(use) {
  const c = s.prefs.setups[use],
    kinds = allowed(use);
  const own = s.project?.settings.backs,
    common = own?.length === 64;
  return `<div class="stack setup" data-use="${use}">
    ${c.kind === "glossy" ? "" : segmented("color", "Color", { true: "Color", false: "Gris" }, c.color)}
    ${use === "photos" ? "" : segmented("sides", "Caras", { one: "Una cara", two: "Dos caras" }, c.sides)}
    ${manual(c) ? `<p class="muted">La impresora no voltea este papel. Salen los frentes, volteas las hojas y salen los dorsos.</p>` : ""}
    ${s.project && c.sides === "two" ? `<div class="flex">${common ? `<img class="backthumb" alt="Dorso común" src="${thumb(own)}">` : ""}<div class="grow"><b>Dorso común</b><small>${common ? "Va detrás de las cartas sin dorso propio." : "Sin elegir. Solo tendrán dorso las cartas de dos caras."}</small></div></div>
      <div class="actions">${btn("commonback", common ? "Cambiar" : "Elegir imagen", "Fotos", "small")}${common ? btn("nocommonback", "Quitar", "", "small") : ""}</div>` : ""}
    <details data-key="paper"><summary><b>Papel</b><small>${esc(PAGES[c.page])} · ${esc(KINDS[c.kind])} · ${esc(SLOTS[c.slot])}</small></summary><div class="stack">
      ${kinds.length > 1 ? select("kind", "Tipo de papel", pick(KINDS, kinds), c.kind) : ""}
      ${select("page", "Tamaño", PAGES, c.page)}
      ${c.page === "Legal" ? "" : select("slot", "Dónde está cargado", SLOTS, c.slot)}
      ${segmented("quality", "Calidad", { normal: "Normal", high: "Alta, más lenta" }, c.quality)}</div></details></div>`;
}
/** Dibuja las opciones en `box` y avisa con `done` cuando el servidor guarda un cambio. */
export function mountSetup(box, use, done) {
  const draw = () => {
    const open = $("details", box)?.open;
    box.innerHTML = setupForm(use);
    $("details", box).open = !!open;
  };
  draw();
  box.onchange = (e) => {
    const { name } = e.target;
    const old = s.prefs.setups[use];
    if (!(name in old)) return;
    e.stopPropagation();
    const next = { ...old, [name]: name === "color" ? val("color") === "true" : e.target.value };
    if (next.kind === "glossy") next.color = true;
    if (next.page === "Legal") next.slot = "RearPaperFeed";
    if (name === "kind") Object.assign(next, { quality: next.kind === "plain" ? "normal" : "high", slot: next.kind === "plain" && next.page !== "Legal" ? "Cassette2" : "RearPaperFeed" });
    document.dispatchEvent(
      new CustomEvent("work", {
        detail: async () => {
          s.prefs.setups = await api("setups/" + use, next, "PUT");
          if (box.isConnected) draw();
          return done();
        },
      }),
    );
  };
}
