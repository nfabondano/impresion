// Funciones puras del frontend (sin DOM). `make jscheck` → node --test tests/js/
import assert from "node:assert/strict";
import { test } from "node:test";

import { isExternalDrag, isHttpUrl, parseUriList, pickUrl } from "../../src/proxies/web/static/dnd.js";
import {
  candidateImages,
  controlLine,
  formatCOP,
  frontFaceName,
  isStale,
  moveId,
  pageLabel,
  pushSnapshot,
  quoteText,
  sheetsOf,
  shiftId,
  totalCards,
} from "../../src/proxies/web/static/state.js";

const ref = (sha) => ({ sha256: sha.repeat(64).slice(0, 64), ext: "png", width: 1, height: 1, source_url: null });

test("parseUriList ignora comentarios y líneas vacías", () => {
  assert.deepEqual(parseUriList("# comentario\r\nhttps://a/x.png\n\n https://b/y.jpg \n"), [
    "https://a/x.png",
    "https://b/y.jpg",
  ]);
});

test("pickUrl prefiere uri-list http y descarta file://", () => {
  assert.equal(pickUrl("file:///home/u/a.png\nhttps://cards.scryfall.io/png/front/a.png", ""), "https://cards.scryfall.io/png/front/a.png");
  assert.equal(pickUrl("file:///home/u/a.png", ""), null);
  assert.equal(pickUrl("", "  https://x.test/i.png "), "https://x.test/i.png");
  assert.equal(pickUrl("", "1 Lightning Bolt\nhttps://x.test/i.png"), null);
  assert.equal(pickUrl("", "javascript:alert(1)"), null);
  assert.equal(isHttpUrl("ftp://x"), false);
});

test("isExternalDrag ignora el reordenado interno", () => {
  assert.equal(isExternalDrag(["application/x-proxies-item", "text/plain"]), false);
  assert.equal(isExternalDrag(["Files"]), true);
  assert.equal(isExternalDrag(["text/uri-list", "text/html", "Files"]), true);
  assert.equal(isExternalDrag([]), false);
});

test("pageLabel y sheetsOf según dorsos", () => {
  assert.deepEqual([1, 2, 3, 4].map((n) => pageLabel(n, "auto")), ["FRENTE", "DORSO", "FRENTE", "DORSO"]);
  assert.equal(pageLabel(2, "none"), "FRENTE");
  assert.equal(sheetsOf({ pages: 4 }, "auto"), 2);
  assert.equal(sheetsOf({ pages: 3 }, "none"), 3);
});

test("moveId y shiftId", () => {
  assert.deepEqual(moveId(["a", "b", "c", "d"], "a", "c"), ["b", "c", "a", "d"]);
  assert.deepEqual(moveId(["a", "b", "c", "d"], "d", "b"), ["a", "d", "b", "c"]);
  assert.deepEqual(moveId(["a", "b"], "x", "a"), ["a", "b"]);
  assert.deepEqual(shiftId(["a", "b", "c"], "a", -1), ["a", "b", "c"]);
  assert.deepEqual(shiftId(["a", "b", "c"], "a", 1), ["b", "a", "c"]);
  assert.deepEqual(shiftId(["a", "b", "c"], "c", 5), ["a", "b", "c"]);
});

test("candidateImages: sueltas, dorsos y frentes sin duplicados", () => {
  const project = {
    items: [
      { front: ref("1"), back: ref("2"), qty: 2 },
      { front: ref("2"), back: null, qty: 3 },
    ],
  };
  const shas = candidateImages(project, [ref("3"), ref("1")]).map((r) => r.sha256[0]);
  assert.deepEqual(shas, ["3", "1", "2"]);
  assert.equal(totalCards(project), 5);
  assert.equal(totalCards(null), 0);
});

test("frontFaceName", () => {
  assert.equal(frontFaceName("Fable of the Mirror-Breaker // Reflection of Kiki-Jiki"), "Fable of the Mirror-Breaker");
  assert.equal(frontFaceName("Counterspell"), "Counterspell");
});

test("walkEntry recorre carpetas por lotes y conserva la ruta relativa", async () => {
  const { walkEntry } = await import("../../src/proxies/web/static/dnd.js");
  const file = (fullPath) => ({ isFile: true, isDirectory: false, fullPath, file: (ok) => ok({ path: fullPath }) });
  const dir = (fullPath, children, batch = 2) => ({
    isFile: false,
    isDirectory: true,
    fullPath,
    createReader() {
      let i = 0;
      return {
        readEntries(ok) {
          ok(children.slice(i, i + batch)); // readEntries real devuelve lotes; vacío al terminar
          i += batch;
        },
      };
    },
  });
  const root = dir("/sample", [
    file("/sample/cards.txt"),
    dir("/sample/front", [file("/sample/front/alpha.png"), file("/sample/front/beta.png"), file("/sample/front/gamma.png")]),
    dir("/sample/back", [file("/sample/back/alpha.png")]),
  ]);
  const names = (await walkEntry(root)).map((f) => f.name).sort();
  assert.deepEqual(names, [
    "sample/back/alpha.png",
    "sample/cards.txt",
    "sample/front/alpha.png",
    "sample/front/beta.png",
    "sample/front/gamma.png",
  ]);
  assert.deepEqual(await walkEntry({ isFile: false, isDirectory: false }), []);
});

test("isStale compara updated_at del proyecto con la hora del PDF", () => {
  const output = { generatedAt: "2026-09-15T16:48:12.500Z" };
  assert.equal(isStale(output, { updated_at: "2026-09-15T16:48:12.123456Z" }), false);
  assert.equal(isStale(output, { updated_at: "2026-09-15T16:50:00+00:00" }), true);
  assert.equal(isStale(null, { updated_at: "2026-09-15T16:50:00+00:00" }), false);
});

test("pushSnapshot ignora snapshots sin cambios y acota la pila", () => {
  const p = (name, qty) => ({ id: "p", name, items: [{ id: "a", qty }], settings: {} });
  assert.deepEqual(pushSnapshot([], p("x", 1), p("x", 1)), []);
  assert.deepEqual(pushSnapshot([], p("x", 1), { ...p("x", 1), settings: { page: "carta" } }), []);
  assert.equal(pushSnapshot([], p("x", 1), p("x", 2)).length, 1);
  assert.equal(pushSnapshot([], p("x", 1), p("y", 1)).length, 1);
  const full = Array.from({ length: 3 }, (_, i) => p("x", i));
  assert.deepEqual(pushSnapshot(full, p("x", 9), p("x", 1), 3).map((s) => s.items[0].qty), [1, 2, 9]);
});

test("formatCOP y quoteText escriben igual que pricing.cop y pricing.describe", () => {
  assert.deepEqual([0, 999, 1000, 16100, 1234567.4].map(formatCOP), ["$0", "$999", "$1.000", "$16.100", "$1.234.567"]);
  const tier = (key, label, per_card, cards) => ({ key, label, per_card, total: per_card * cards });
  const prices = (n) => [
    tier("hermano", "Hermano", 350, n),
    tier("amigos", "Amigos y familiares", 600, n),
    tier("desconocidos", "Desconocidos", 1500, n),
  ];
  assert.equal(
    quoteText({ cards: 95, unpriced: 7, cost: 28595, prices: prices(95) }),
    "Precio de 95 cartas normales (7 cartas con dorso u oversized, sin precio): " +
      "Hermano $33.250 · Amigos y familiares $57.000 · Desconocidos $142.500 · costo aprox. $28.595",
  );
  assert.equal(
    quoteText({ cards: 1, unpriced: 0, cost: 301, prices: prices(1) }),
    "Precio de 1 carta normal: Hermano $350 · Amigos y familiares $600 · Desconocidos $1.500 · costo aprox. $301",
  );
});

test("controlLine nombra la hoja y el comando exacto", () => {
  assert.equal(
    controlLine({ kind: "mantenimiento", reason: "9 días sin imprimir (umbral 7)", command: "impresora maintenance" }),
    "Hoja de mantenimiento: 9 días sin imprimir (umbral 7) → impresora maintenance",
  );
  assert.equal(
    controlLine({ kind: "calibracion", reason: "perfil bond sin calibrar", command: "proxies calib --profile bond --print" }),
    "Hoja de calibración: perfil bond sin calibrar → proxies calib --profile bond --print",
  );
});
