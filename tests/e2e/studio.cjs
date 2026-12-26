// Recorridos completos con el simulador y datos sintéticos.
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const { chromium } = require("playwright");
const fixtures = path.resolve(__dirname, "../fixtures");
const image = (file) => ({ name: path.basename(file), mimeType: "image/png", buffer: fs.readFileSync(path.join(fixtures, file)) });

async function session(browser, url, name, steps) {
  const page = await browser.newPage({ viewport: { width: 1360, height: 880 } });
  page.setDefaultTimeout(process.env.CI ? 60000 : 15000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => ["error", "warning"].includes(m.type()) && !/TappedOut|422 \(/.test(m.text()) && errors.push(m.text()));
  const h = {
    p: page,
    click: (a) => page.locator(`[data-action="${a}"]:visible`).first().click(),
    ready: () => page.waitForSelector(".sheet[data-ready=true]"),
    printable: () => page.waitForSelector("[data-action=print]:enabled"),
    text: (s) => page.locator(s).first().innerText(),
    clean: () => errors.splice(0),
  };
  try {
    await page.goto(url);
    await page.waitForSelector("#device button");
    await steps(h);
    assert.deepEqual(errors, [], name + ": errores de consola");
    console.log("✓", name);
  } catch (e) {
    const file = path.join(process.env.CAPTURES || require("node:os").tmpdir(), `fallo-${name.split(/[: ]/)[0]}.png`);
    await page.screenshot({ path: file });
    console.error("✗", name, "·", file, errors);
    throw e;
  } finally {
    await page.close();
  }
}

// Cada grupo usa su propio servidor: solo puede haber una tirada activa por sesión.
const groups = { mesa: {}, papel: {}, tiradas: {}, tablero: {}, fuentes: {}, conexion: {}, juegos: require("./juegos.cjs") };
groups.mesa["Inicio: bandejas, proyectos y navegación"] = async ({ p, click }) => {
    await p.waitForSelector("#homeprinter .tray");
    assert.equal(await p.locator("nav button").count(), 7);
    await click("nav:Cartas");
    await p.waitForURL(/#Cartas$/);
    await p.goBack();
    await p.waitForSelector(".tiles");
  };
groups.mesa["Editor: cantidad, quitar, deshacer, zoom y recarga"] = async ({ p, click, ready, printable, text }) => {
    await click("project:prueba");
    await click("tab:glossy");
    await ready();
    assert.match(await text(".pagetools b"), /Hoja 1 de 2/);
    await p.locator(".item .stepper button").nth(1).click();
    await p.locator(".item .stepper button").nth(1).click();
    await p.waitForFunction(() => document.querySelector(".panel.left h2")?.textContent === "13 cartas");
    await printable();
    assert.equal(await text(".item output"), "3");
    await click("undo");
    await p.waitForFunction(() => document.querySelector(".panel.left h2")?.textContent === "11 cartas");
    await printable();
    await p.locator(".item .open").first().click();
    await click("remove");
    await p.waitForFunction(() => document.querySelector(".panel.left h2")?.textContent === "10 cartas");
    await click("noticeaction");
    await p.waitForFunction(() => document.querySelector(".panel.left h2")?.textContent === "11 cartas");
    await ready();
    await click("zoom:1.5");
    await ready();
    assert.match(await text(".pagetools small"), /150/);
    await p.keyboard.press("ArrowRight");
    await p.waitForFunction(() => /Hoja 2/.test(document.querySelector(".pagetools b").textContent));
    await ready();
    await p.locator(".overlay.free").first().click();
    await p.waitForSelector("dialog[open]");
    await p.keyboard.press("Escape");
    await p.reload();
    await ready();
    assert.equal(await text(".edithead h1"), "Mazo de prueba");
  };
groups.papel["Papel distinto: avisa, exige confirmar e imprime"] = async ({ p, click, ready, text }) => {
    await click("nav:Impresora");
    await p.selectOption("[name=scenario]", "papel_distinto");
    await click("scenario");
    await p.waitForSelector("main .warning");
    await click("nav:Documentos");
    await click("pickfile:prueba-1.pdf");
    await ready();
    await p.waitForSelector("[data-action=print]");
    assert.match(await text("#print div.warning"), /A4 · papel normal.*Carta · papel normal/s);
    assert.ok(await p.locator("[data-action=print]").isDisabled());
    assert.match(await text("#why"), /Marca la casilla/);
    await p.check("[name=checked]");
    await click("print");
    await p.waitForSelector("[data-action=confirm]", { timeout: 20000 });
    await click("confirm");
    await p.waitForFunction(() => /Impresión terminada/.test(document.querySelector("#runmain").textContent));
    await click("nav:Impresora");
    await p.selectOption("[name=scenario]", "normal");
    await click("scenario");
    await p.waitForFunction(() => !document.querySelector("main .warning"));
  };
groups.papel["Papel: color, dos caras y dorso común en cartas"] = async ({ p, click, ready }) => {
    await click("project:prueba");
    await click("tab:glossy");
    await ready();
    assert.equal(await p.locator("#setup [name=color]").count(), 0);
    await p.locator("#setup label", { hasText: "Dos caras" }).click();
    await p.waitForSelector("#print [data-action^='behind:']");
    const chooser = p.waitForEvent("filechooser");
    await click("commonback");
    await (await chooser).setFiles(image("sample/front/alpha.png"));
    await p.waitForSelector(".backthumb");
    if (process.env.CAPTURES) (await ready(), await p.locator("#setup summary").click(), await p.screenshot({ path: process.env.CAPTURES + "/opciones.png" }));
    await p.waitForSelector("#print [data-action^='behind:']");
    await p.locator("#print [data-action^='behind:']").click();
    await p.getByText("Paso 2 de 2").waitFor();
    await ready();
    if (process.env.CAPTURES) await p.screenshot({ path: process.env.CAPTURES + "/dorsos.png" });
    await click("nav:Impresora");
    await p.waitForSelector("#uses");
    if (process.env.CAPTURES) await p.screenshot({ path: process.env.CAPTURES + "/usos.png", fullPage: true });
    await click("setup:glossy");
    await p.locator("dialog label", { hasText: "Una cara" }).click();
    await p.waitForFunction(async () => (await (await fetch("/api/profiles")).json()).setups.glossy.sides === "one");
    await click("setupdone");
    await p.waitForFunction(() => !/dos caras/.test(document.querySelector("#uses").textContent));
  };
groups.papel["Papel confirmado: no se vuelve a preguntar"] = async ({ p, click, ready }) => {
    await click("nav:Impresora");
    await p.selectOption("[name=scenario]", "papel_distinto");
    await click("scenario");
    await p.waitForSelector("main .warning, main [data-action=otherpaper]");
    await click("nav:Documentos");
    await click("pickfile:prueba-2.pdf");
    await ready();
    await p.waitForSelector("[data-action=print]:enabled");
    assert.equal(await p.locator("[name=checked]").count(), 0);
    await click("otherpaper");
    await p.waitForSelector("[name=checked]");
    assert.ok(await p.locator("[data-action=print]").isDisabled());
    await click("nav:Impresora");
    await p.selectOption("[name=scenario]", "normal");
    await click("scenario");
  };
groups.tiradas["Tirada: pausar, reanudar, confirmar y reponer"] = async ({ p, click, ready, printable }) => {
    await click("project:prueba");
    await click("tab:glossy");
    await ready();
    await printable();
    await click("print");
    await click("pause");
    await click("resume");
    await p.waitForSelector("[data-action=confirm]", { timeout: 25000 });
    await click("confirm");
    await click("replace:2");
    await p.selectOption("[name=source]", "1-0");
    await click("build:2");
    await ready();
    await click("compare");
    await p.waitForSelector(".mini .after:visible");
    assert.ok(await p.locator("[data-action=print]").isDisabled());
  };
groups.tiradas["Tirada: terminar antes pide confirmación"] = async ({ p, click, ready, printable }) => {
    await click("project:prueba");
    await click("tab:glossy");
    await ready();
    await printable();
    await p.locator(".item .stepper button").nth(1).click();
    await p.waitForFunction(() => document.querySelector(".panel.left h2")?.textContent === "12 cartas");
    await printable();
    await click("print");
    await p.waitForSelector(".sheetcard.live");
    await click("pause");
    await p.waitForSelector("[data-action=resume]");
    await click("close");
    await click("answer:no");
    assert.ok(await p.locator("[data-action=resume]").isVisible());
    await p.waitForSelector(".sheetcard.ok", { timeout: 15000 });
    await click("close");
    await click("answer:yes");
    await p.waitForFunction(() => /Tirada cerrada/.test(document.querySelector("#runmain").textContent));
  };
groups.mesa["Documentos: elegir, copias, dos caras y orden"] = async ({ p, click, ready, text }) => {
    await click("nav:Documentos");
    assert.equal(await p.locator("#filelist li").count(), 0);
    await click("pickfile:prueba-1.pdf");
    await click("pickfile:prueba-2.pdf");
    await p.waitForFunction(() => /de 3/.test(document.querySelector(".pagetools b")?.textContent));
    await click("filecopies:0:1");
    await p.waitForFunction(() => /de 4/.test(document.querySelector(".pagetools b")?.textContent));
    await p.locator(".segmented label", { hasText: "Dos caras" }).click();
    await p.waitForFunction(() => /de 2/.test(document.querySelector(".pagetools b")?.textContent));
    await ready();
    await click("face");
    await ready();
    await p.locator("#filelist li").nth(1).dragTo(p.locator("#filelist li").nth(0));
    assert.match(await text("#filelist li"), /prueba-2/);
    await click("removefile:0");
    await click("noticeaction");
    assert.equal(await p.locator("#filelist li").count(), 2);
  };
groups.papel["Fotos: tamaño, orientación y copias"] = async ({ p, click, ready }) => {
    await click("nav:Fotos");
    await p.setInputFiles("#upload", image("plane.png"));
    await ready();
    await p.selectOption("[name=size]", "130x180");
    await p.locator(".segmented label", { hasText: "Horizontal" }).click();
    await click("copies:1");
    await p.waitForFunction(() => /de 1|de 2/.test(document.querySelector(".pagetools b")?.textContent));
    await p.waitForSelector("[data-action=print]:enabled");
  };
groups.mesa["Proyecto nuevo desde archivos"] = async ({ p, click, ready }) => {
    await click("nav:Cartas");
    await click("new");
    await p.fill("[name=name]", "Nuevo sin conexión");
    await p.keyboard.press("Enter");
    await p.waitForSelector(".inspector [data-action=add]");
    await click("add");
    const chooser = p.waitForEvent("filechooser");
    await click("files");
    await (await chooser).setFiles([image("sample/front/alpha.png"), image("sample/front/beta.png")]);
    await p.waitForSelector(".column[data-paper=glossy] .card");
    assert.equal(await p.locator(".card").count(), 2);
    await click("tab:glossy");
    await ready();
  };
const column = (p, paper) => p.locator(`.column[data-paper=${paper}]`);
const names = (p, paper) => column(p, paper).locator(".card .name").allInnerTexts();
const card = (p, n) => p.locator(".card", { has: p.getByText("Carta " + n, { exact: true }) });
const saved = (p) => p.waitForFunction(async () => {
    const id = location.hash.split("/")[1];
    const r = await (await fetch("/api/projects/" + id)).json();
    const shown = ["glossy", "plain", "none"].map((k) => document.querySelectorAll(`.column[data-paper=${k}] .card`).length);
    return ["glossy", "plain", "none"].every((k, i) => r.items.filter((x) => x.paper === k).length === shown[i]);
  });
groups.tablero["Repartir: arrastrar, teclado, deshacer y separar copias"] = async ({ p, click, text }) => {
    await click("project:prueba");
    await p.waitForFunction(() => /2 hojas/.test(document.querySelector(".column[data-paper=glossy] small")?.textContent));
    await card(p, 1).dragTo(column(p, "plain").locator(".cards"));
    assert.deepEqual(await names(p, "plain"), ["Carta 1"]);
    await card(p, 2).click();
    await card(p, 4).click({ modifiers: ["Shift"] });
    assert.equal(await p.locator(".card.on").count(), 3);
    await card(p, 3).dragTo(card(p, 1), { targetPosition: { x: 8, y: 30 } });
    assert.deepEqual(await names(p, "plain"), ["Carta 2", "Carta 3", "Carta 4", "Carta 1"]);
    await p.keyboard.press("3");
    assert.deepEqual(await names(p, "none"), ["Carta 2", "Carta 3", "Carta 4"]);
    await saved(p);
    await p.keyboard.press("Control+z");
    await p.waitForFunction(() => document.querySelectorAll(".column[data-paper=plain] .card").length === 4);
    await card(p, 5).click();
    await click("amount:1");
    await click("amount:1");
    await click("part:-1");
    await click("assign:plain");
    await p.waitForFunction(() => document.querySelectorAll(".column[data-paper=plain] .card").length === 5);
    assert.match(await column(p, "plain").locator("small").innerText(), /6 cartas/);
    await p.fill("#filter", "carta 1");
    await click("pickshown");
    assert.equal(await p.locator(".card.on").count(), 3);
    await click("clearfilter");
    await p.locator(".columns").press("Delete");
    await p.waitForFunction(() => document.querySelectorAll(".card").length === 9);
    await click("noticeaction");
    await p.waitForFunction(() => document.querySelectorAll(".card").length === 12);
    await saved(p);
    await p.reload();
    await p.waitForFunction(() => document.querySelectorAll(".card").length === 12);
  };
groups.tablero["Dos papeles: cada uno con sus hojas, números y tirada"] = async ({ p, click, ready, printable, text }) => {
    await click("project:prueba");
    await card(p, 1).waitFor();
    await click("pickall:plain");
    await p.keyboard.press("2");
    await saved(p);
    await click("tab:plain");
    await ready();
    assert.match(await text("#print"), /Carta/);
    assert.match(await text(".overlay .spot"), /1-1/);
    await click("tab:glossy");
    await ready();
    await printable();
    await click("print");
    await p.waitForSelector("[data-action=confirm]", { timeout: 25000 });
    await click("confirm");
    await p.goto(p.url().split("#")[0] + "#proyecto/prueba/plain");
    await ready();
    await printable();
    await click("print");
    await p.waitForSelector("[data-action=confirm]", { timeout: 25000 });
    await click("confirm");
    await p.waitForFunction(() => /Impresión terminada/.test(document.querySelector("#runmain").textContent));
  };
const list = "1 Alfa (tst) 1 [Hechizos]\n2 Beta (tst) 2 [Tierras] ^Have,#37d67a^\n1 Gama (tst) 3 [Maybeboard{noDeck}]\n1 No Existe\n";
groups.fuentes["Traer un mazo pegado: pendientes, fuera del mazo y filtros"] = async ({ p, click, text }) => {
    await p.fill("#deck", list);
    await click("homebring");
    await p.waitForSelector("dialog[open] .findings");
    assert.match(await text("#modal"), /3 cartas añadidas[\s\S]*No Existe[\s\S]*1 carta fuera del mazo/);
    await click("bringoutside");
    await p.waitForFunction(() => document.querySelectorAll(".card").length === 3);
    await p.selectOption("#kind", "tengo");
    await click("pickshown");
    await p.keyboard.press("3");
    assert.deepEqual(await names(p, "none"), ["Beta"]);
    await click("clearfilter");
    await p.keyboard.press("Escape");
    assert.match(await text(".pendingnote"), /1 carta pendiente/);
    await saved(p);
  };
groups.fuentes["Cambiar de edición conserva papel y cantidad"] = async ({ p, click }) => {
    await p.fill("#deck", "3 Alfa (tst) 1\n");
    await click("homebring");
    await p.locator(".card").first().click();
    await p.keyboard.press("2");
    await saved(p);
    await p.waitForSelector("#editions .arts button");
    assert.equal(await p.locator("#editions .arts button").count(), 2);
    await p.locator("#editions .arts button").nth(1).click();
    await p.waitForFunction(() => document.querySelector("#editions .arts button.current:nth-child(2)"));
    assert.equal(await column(p, "plain").locator(".qty").innerText(), "×3");
    await click("undo");
    await p.waitForFunction(() => document.querySelectorAll(".column[data-paper=plain] .card").length === 1);
  };
groups.fuentes["Archivos mezclados, tabla sin títulos, copiar lista y error"] = async ({ p, click, text }) => {
    const file = (name, body) => ({ name, mimeType: "text/plain", buffer: Buffer.from(body) });
    await click("nav:Cartas");
    await click("new");
    await p.fill("[name=name]", "Mezcla");
    await p.keyboard.press("Enter");
    const send = async (files) => {
      await click("add");
      const chooser = p.waitForEvent("filechooser");
      await click("files");
      await (await chooser).setFiles(files);
    };
    await send([image("sample/front/alpha.png"), file("mazo.dek", '<Deck><Cards CatID="0" Quantity="2" Sideboard="false" Name="Alfa" /></Deck>'), file("b.csv", "Quantity,Name\n1,Beta\n")]);
    await p.waitForFunction(() => document.querySelectorAll(".card").length === 3);
    await send(file("raro.csv", "Gama,rojo,2\nBeta,azul,1\n"));
    await p.waitForSelector("[name=col0]");
    await p.selectOption("[name=col0]", "name");
    await p.selectOption("[name=col2]", "qty");
    await click("bringtable");
    await p.waitForFunction(() => document.querySelectorAll(".card").length === 5);
    await click("export");
    await p.waitForFunction(() => /2x Alfa \(tst\)/.test(document.querySelector("#listtext")?.value));
    await p.locator("#modal .segmented label", { hasText: "MTGO" }).click();
    await p.waitForFunction(() => /<Deck>/.test(document.querySelector("#listtext").value));
    await p.keyboard.press("Escape");
    await click("nav:Inicio");
    await p.fill("#deck", "https://tappedout.net/mtg-decks/x/");
    await click("homebring");
    await p.waitForSelector("#notice.error");
    assert.match(await text("#notice"), /TappedOut no permite/);
    await p.waitForSelector("#deck");
  };
groups.conexion["Equipo nuevo: buscar la impresora, conectar e imprimir por WiFi"] = async ({ p, click, ready, printable, text }) => {
    await p.click("#homeprinter [data-action='nav:Impresora']");
    await p.waitForSelector("#setup");
    await p.click('[data-action="useprinter:127.0.0.1"]');
    await p.waitForFunction(() => /EPSON L8180|Disponible/.test(document.querySelector("main").textContent) && !document.querySelector("#setup"));
    assert.match(await text("main"), /Tinta/);
    await p.screenshot({ path: path.join(process.env.CAPTURES || require("node:os").tmpdir(), "conectada.png") });
    assert.match(await text("main"), /Impresora conectada/);
    await p.goto(p.url().split("#")[0] + "#proyecto/prueba/glossy");
    await ready();
    assert.match(await p.locator("body").textContent(), /360 ppp/);
    await printable();
    await click("print");
    await p.waitForSelector("[data-action=confirm]", { timeout: 45000 });
    await click("confirm");
    await p.waitForFunction(() => /Impresión terminada/.test(document.querySelector("#runmain").textContent));
  };
groups.papel["Ajustes: tema, precios y formato"] = async ({ p, click }) => {
    await click("nav:Ajustes");
    await p.locator(".segmented label", { hasText: "Oscura" }).click();
    assert.ok(await p.evaluate(() => document.documentElement.classList.contains("dark")));
    await p.fill("[name=bond]", "80");
    await click("preferences");
    await p.waitForSelector("#notice:visible");
    assert.equal(await p.inputValue("[name=bond]"), "80");
  };
groups.papel["Ventana estrecha sin desbordes"] = async ({ p, click, ready }) => {
    await p.setViewportSize({ width: 420, height: 860 });
    for (const name of ["Inicio", "Cartas", "Historial", "Impresora", "Ajustes", "Documentos"]) {
      await click("nav:" + name);
      await p.waitForSelector(`nav [data-action="nav:${name}"][aria-current]`);
      await p.waitForTimeout(150);
      assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 420, name);
    }
    await click("nav:Cartas");
    await click("project:prueba");
    await click("tab:glossy");
    await ready();
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 420, "Editor");
    await click("tab:board");
    await p.waitForSelector(".card");
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 420, "Repartir");
  };

module.exports = async (url, group) => {
  const browser = await chromium.launch();
  try {
    for (const [name, steps] of Object.entries(groups[group])) await session(browser, url, name, steps);
  } finally {
    await browser.close();
  }
};
module.exports.groups = Object.keys(groups);
