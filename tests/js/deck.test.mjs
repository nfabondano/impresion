// Reglas del tablero sin navegador.
import assert from "node:assert/strict";
import { test } from "node:test";
import { assign, filters, matches, move, places, split } from "../../src/impresion/web/deck.js";

const card = (id, paper = "glossy", extra = {}) => ({ id, name: "Carta " + id, qty: 1, paper, target: null, source: {}, ...extra });
const ids = (items) => items.map((i) => i.id + i.paper[0]).join(" ");
const list = () => [card("a"), card("b"), card("c", "plain"), card("d", "plain"), card("e")];

test("mover entre papeles respeta el punto donde se suelta", () => {
  assert.equal(ids(move(list(), ["a"], "plain", "d")), "bg cp ap dp eg");
  assert.equal(ids(move(list(), ["a", "e"], "plain")), "bg cp dp ap ep");
  assert.equal(ids(move(list(), ["b"], "none")), "ag cp dp eg bn");
  assert.equal(ids(move(list(), ["e"], "glossy", "a")), "eg ag bg cp dp");
  assert.equal(ids(move(list(), ["a", "b"], "glossy", "a")), "cp dp ag bg eg");
});
test("cambiar de papel olvida la casilla fijada; el mismo papel la conserva", () => {
  const items = [card("a", "glossy", { target: [1, 2] })];
  assert.equal(assign(items, ["a"], "plain")[0].target, null);
  assert.deepEqual(assign(items, ["a"], "glossy")[0].target, [1, 2]);
});
test("separar copias conserva el total", () => {
  const items = [card("a", "glossy", { qty: 4 }), card("b")];
  const out = split(items, "a", 1, "plain", "z");
  assert.equal(ids(out), "ag zp bg");
  assert.deepEqual(out.map((i) => i.qty), [3, 1, 1]);
  assert.equal(ids(split(items, "a", 4, "none", "z")), "an bg");
  assert.equal(items[0].qty, 4);
});
test("filtros", () => {
  const items = [
    card("isla", "glossy", { qty: 9, source: { type_line: "Basic Land — Island", categories: ["Tierras"] } }),
    card("sol", "glossy", { name: "Ánillo", source: { type_line: "Artifact", label: "Have" } }),
  ];
  const quality = { sol: { level: "baja" } };
  const keys = filters(items, quality).flatMap(([, l]) => l.map((o) => [o.key, o.n]));
  assert.deepEqual(keys, [["basicas", 9], ["baja", 1], ["justa", 1], ["tengo", 1], ["tipo:Artifact", 1], ["tipo:Land", 9], ["categoria:Tierras", 9], ["etiqueta:Have", 1]]);
  assert.ok(matches(items[1], "anillo", "tipo:Artifact") && !matches(items[0], "", "baja", quality));
  assert.ok(matches(items[0], "", "categoria:Tierras") && matches(items[1], "", "etiqueta:Have"));
});
test("posición de cada carta en las hojas", () => {
  assert.deepEqual(places([[{ id: "a" }, { id: null }], [{ id: "a" }, { id: "b" }]]), { a: ["1-1", "2-1"], b: ["2-2"] });
});
