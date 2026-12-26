// Juegos de mesa: escribir cartas, editarlas y partir un tablero.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const file = { name: "mapa.png", mimeType: "image/png", buffer: fs.readFileSync(path.resolve(__dirname, "../fixtures/plane.png")) };

const toml = `[mazo]
nombre = "Eventos de prueba"
tamano = "normal"
[mazo.dorso]
titulo = "Evento"
[[carta]]
id = "E1"
titulo = "Niebla"
amenaza = "Algo malo."
fortuna = "Algo bueno."
cantidad = 2
`;
const drawn = (p) => p.waitForSelector("#look img");

module.exports = {
  "Juego nuevo: escribir una carta con vista previa, editarla y deshacer": async ({ p, click, ready, printable, text }) => {
    if (process.env.CAPTURES) await p.screenshot({ path: path.join(process.env.CAPTURES, "inicio.png") });
    await click("newgame");
    await p.fill("[name=name]", "Juego de prueba");
    await click("creategame:write");
    await drawn(p);
    await p.fill("[name=title]", "Tu turno");
    await p.fill("[name=text]", "# Fase I\n- Mueve **una** vez.");
    if (process.env.CAPTURES) await p.waitForTimeout(900), await p.screenshot({ path: path.join(process.env.CAPTURES, "escribir.png") });
    await click("piece:tick");
    assert.match(await p.inputValue("[name=text]"), /\n\[ \] $/);
    await p.keyboard.type("Descansa");
    await p.waitForFunction(() => /Letra de/.test(document.querySelector("#fitnote").textContent));
    await click("saveanother");
    await p.waitForFunction(() => document.querySelector("[name=title]")?.value === "" && document.querySelectorAll(".card").length === 1);
    assert.equal(await p.inputValue("[name=cardsize]"), "65x100");
    await p.fill("[name=title]", "Sin guardar");
    await p.keyboard.press("Escape");
    await click("add");
    await click("write");
    assert.equal(await p.inputValue("[name=title]"), "Sin guardar", "El borrador se conserva");
    await p.fill("[name=text]", "Ataca ⚔");
    await p.waitForFunction(() => /símbolos: ⚔/.test(document.querySelector("#fitnote").textContent));
    await p.keyboard.press("Escape");
    // La carta recién añadida queda elegida: su detalle ya está abierto.
    await p.locator('[data-action^="rewrite:"]').click();
    await drawn(p);
    assert.equal(await p.inputValue("[name=title]"), "Tu turno");
    await p.fill("[name=title]", "Tu ronda");
    await click("savedesign");
    await p.waitForFunction(() => document.querySelector(".card .name")?.textContent === "Tu ronda");
    await click("undo");
    await p.waitForFunction(() => document.querySelector(".card .name")?.textContent === "Tu turno");
    await click("tab:glossy");
    await ready();
    await printable();
    assert.match(await text(".pagetools b"), /Hoja 1 de 1/);
  },
  "Mazo .toml con dorso y tablero grande partido en hojas": async ({ p, click }) => {
    const chooser = p.waitForEvent("filechooser");
    await click("homefiles");
    await (await chooser).setFiles([{ name: "eventos.toml", mimeType: "text/plain", buffer: Buffer.from(toml) }]);
    await p.waitForSelector(".card.double");
    assert.equal(await p.locator(".edithead h1").innerText(), "Eventos de prueba");
    await click("add");
    const board = p.waitForEvent("filechooser");
    await click("cutboard");
    await (await board).setFiles([file]);
    await p.waitForFunction(() => document.querySelectorAll(".cutpic div").length === 2);
    await p.locator("#modal .segmented label", { hasText: "3 hojas" }).click();
    await p.waitForFunction(() => document.querySelectorAll(".cutpic div").length === 3);
    await p.waitForFunction(() => /3 hojas/.test(document.querySelector("#cutnote").textContent));
    if (process.env.CAPTURES) await p.screenshot({ path: path.join(process.env.CAPTURES, "partir.png") });
    await click("savecut");
    await p.waitForFunction(() => document.querySelectorAll(".card").length === 4);
    await click("undo");
    await p.waitForFunction(() => document.querySelectorAll(".card").length === 1);
  },
  "Escribir en ventana estrecha": async ({ p, click }) => {
    await p.setViewportSize({ width: 420, height: 860 });
    await click("newgame");
    await p.fill("[name=name]", "Estrecho");
    await click("creategame:write");
    await drawn(p);
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 420);
    assert.ok(await p.evaluate(() => document.querySelector("dialog").scrollWidth <= document.querySelector("dialog").clientWidth));
    await p.keyboard.press("Escape");
  },
};
