// Arranque, rutas y eventos. Cada vista registra sus propias acciones.
import { $, api, notice, noticeActions, reply, val } from "./ui.js";
import { s } from "./state.js";
import { address, device, frame, isSection, refresh } from "./shell.js";
import { draw, preview } from "./panel.js";
import { ZOOMS } from "./preview.js";
import { history as runList, group, home, newProject, projects, title } from "./home.js";
import * as editor from "./editor.js";
import * as board from "./board.js";
import * as editions from "./editions.js";
import { bring, homeBring } from "./bring.js";
import * as design from "./design.js";
import * as paper from "./paper.js";
import * as runs from "./runs.js";
import * as printer from "./printer.js";
import { btn, loading } from "./ui.js";

async function navigate(name) {
  await refresh();
  frame(name);
  address(name);
  Object.assign(s, { project: null, snap: null, run: null });
  if (name === "Inicio") return home();
  if (name === "Documentos" || name === "Fotos") return paper.desk(name);
  if (name === "Ajustes") return printer.settings();
  if (name === "Cartas")
    $("main").innerHTML = title("Cartas", "Cada proyecto guarda sus cartas y su formato.", btn("new", "Nuevo proyecto", "plus", "primary")) + projects(s.dash.projects);
  if (name === "Historial") $("main").innerHTML = title("Historial", "Repite una tirada o repón una carta que salió mal.") + runList(s.dash.runs);
  if (name === "Impresora") {
    $("main").innerHTML = title("Epson L8180") + loading("Consultando la impresora…");
    return printer.printerPage();
  }
}
async function route() {
  const [kind, id, tab] = location.hash.slice(1).split("/").map(decodeURIComponent);
  try {
    if (kind === "proyecto" && id) {
      await refresh();
      return await editor.openProject(id, ["glossy", "plain"].includes(tab) ? tab : "board");
    }
    if (kind === "tirada" && id) return await runs.open(id);
  } catch (e) {
    notice(e.message, { error: true });
    return navigate("Inicio");
  }
  return navigate(isSection(kind) ? kind : "Inicio");
}
const actions = {
  ...noticeActions,
  ...editor.actions,
  ...board.actions,
  ...editions.actions,
  ...design.actions,
  ...paper.actions,
  ...printer.actions,
  ...runs.actions,
  nav: async (name) => {
    $("dialog").close();
    return navigate(name);
  },
  dismiss: () => {
    s.target = s.wanted = null;
    $("dialog").close();
  },
  project: (id) => editor.openProject(id),
  betterlow: () => editions.actions.better("ids", s.lowIds),
  homefiles: () => {
    const el = Object.assign(document.createElement("input"), { type: "file", multiple: true });
    el.onchange = () => work(() => homeBring({ files: [...el.files] }), "homefiles");
    el.click();
  },
  homebring: () => homeBring({ text: $("#deck").value }),
  new: newProject,
  create: async () => {
    const name = val("name").trim();
    if (!name) throw Error("Escribe el nombre del proyecto.");
    const kind = val("kind");
    const p = await api("projects", { name });
    if (kind !== "fav") {
      Object.assign(p.settings, { default_card: kind, gap_mm: kind === "mtg" ? 4 : 10, bleed_mm: 0.5 });
      await api("projects/" + p.id, p, "PUT");
    }
    $("dialog").close();
    return editor.openProject(p.id);
  },
  page: (n) => {
    s.number = +n;
    s.face = 1;
    return draw();
  },
  zoom: (z) => {
    s.zoom = +z;
    return draw();
  },
  face: () => {
    s.face = 3 - s.face;
    return draw();
  },
  compare: () => {
    const after = $("#print").classList.toggle("compare");
    $("[data-action=compare]").textContent = after ? "Ver antes" : "Ver después";
  },
  recheck: () => (s.snap ? preview(s.snap, true) : printer.printerPage()),
  print: async () => {
    if (!$(".sheet[data-ready=true]")) throw Error("Espera a que termine la vista previa.");
    const result = await api("runs", { snapshot: s.snap.id, approved: true, checked: !!$("[name=checked]")?.checked, repeat: s.run?.id });
    return runs.open(result.id);
  },
};

// Una operación a la vez. Lo último que se pulsa durante una carga espera su turno.
let current, waiting;
async function work(fn, key) {
  if (s.busy) {
    if (key !== current) waiting = [fn, key];
    return;
  }
  s.busy = true;
  current = key;
  const slow = setTimeout(() => ($("#progress").hidden = false), 150);
  try {
    await fn();
  } catch (e) {
    notice(e.message, { error: true });
    console.warn(e);
  } finally {
    clearTimeout(slow);
    s.busy = false;
    $("#progress").hidden = true;
    if (waiting) {
      const next = waiting;
      waiting = null;
      work(...next);
    }
  }
}
const quick = new Set(["pickall", "pickshown", "clearfilter", "assign", "drop", "unpick", "part", "step", "amount", "fit", "fitall", "trim", "reeditions", "pending", "answer", "dismiss", "noticeclose", "copies", "filecopies", "upload", "write", "sample", "piece", "turnsample", "newgame", "cutboard"]);
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-action]");
  if (!el || el.disabled) return;
  const [key, ...args] = el.dataset.action.split(":");
  if (key === "answer") {
    reply(args[0] === "yes");
    return $("dialog").close();
  }
  if (key === "qty") return editor.quantity(args[0], args[1], $("output", el.parentElement));
  if (quick.has(key)) return actions[key](...args);
  work(async () => {
    // La pantalla pudo cambiar mientras esperaba. Un botón que ya no existe no debe actuar.
    if (!el.isConnected) return;
    if ((await editor.flush()) && !["nav", "undo", "project", "add", "edit", "page"].includes(key)) return;
    return actions[key](...args);
  }, el.dataset.action);
});
document.addEventListener("work", (e) => work(typeof e.detail === "string" ? actions[e.detail] : e.detail, "work"));
document.addEventListener("board", () => (s.tab === "board" ? (board.refresh(), board.history(), board.measure()) : editor.editor()));
document.addEventListener("recheck", () => s.snap && preview(s.snap, true));
document.addEventListener("leave", (e) => {
  history.replaceState(null, "", e.detail || "#Inicio");
  waiting = [route, "leave"];
});
document.addEventListener("change", (e) => {
  if (e.target.name === "format") {
    $("#custom").hidden = e.target.value !== "custom";
    if ($("[name=gap]")) $("[name=gap]").value = e.target.value === "oversized" ? 10 : 4;
  }
});
document.addEventListener("keydown", (e) => {
  const typing = e.target.matches("input,textarea,select");
  if (e.key === "Enter" && typing && $("dialog").open && e.target.type !== "checkbox" && !e.target.matches("textarea")) {
    e.preventDefault();
    return $("#modal .primary")?.click();
  }
  if ($("dialog").open || typing) return;
  if (e.ctrlKey && s.project && ["z", "y"].includes(e.key.toLowerCase())) {
    e.preventDefault();
    return work(async () => {
      await editor.flush();
      return actions[e.key.toLowerCase() === "y" || e.shiftKey ? "redo" : "undo"]();
    }, e.key);
  }
  if (s.project && board.key(e)) return;
  if (!s.snap) return;
  const step = { ArrowLeft: -1, PageUp: -1, ArrowRight: 1, PageDown: 1 }[e.key];
  if (step && s.snap.sheets[s.number + step - 1]) {
    e.preventDefault();
    return work(() => actions.page(s.number + step), "page");
  }
});
document.addEventListener("paste", (e) => {
  if (e.target.matches("input,textarea,select") || $("dialog").open || s.busy) return;
  const files = [...e.clipboardData.files],
    text = e.clipboardData.getData("text/plain");
  if (!files.length && !text.trim()) return;
  e.preventDefault();
  work(async () => {
    if (!s.project) return homeBring({ files, text });
    await editor.flush();
    return bring({ files, text });
  }, "paste");
});
document.addEventListener(
  "wheel",
  (e) => {
    if (!e.ctrlKey || !s.snap || !e.target.closest(".sheetspace")) return;
    e.preventDefault();
    const next = ZOOMS[ZOOMS.indexOf(s.zoom) + (e.deltaY < 0 ? 1 : -1)];
    if (next && !s.busy) work(() => actions.zoom(next), "zoom");
  },
  { passive: false },
);
$("dialog").addEventListener("close", () => (s.target = s.wanted = null));
let depth = 0;
const dragging = (on) => document.body.classList.toggle("dropping", on);
const external = (e) => !["application/x-orden", board.TYPE].some((t) => e.dataTransfer.types.includes(t));
document.addEventListener("dragenter", (e) => external(e) && ++depth && dragging(true));
document.addEventListener("dragleave", (e) => external(e) && --depth <= 0 && dragging(false));
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => {
  e.preventDefault();
  depth = 0;
  dragging(false);
  if (!external(e)) return;
  const files = [...e.dataTransfer.files],
    text = e.dataTransfer.getData("text/uri-list").split("\n")[0].trim() || e.dataTransfer.getData("text/plain"),
    paper = e.target.closest?.(".column")?.dataset.paper;
  if (!files.length && !text.trim()) return;
  work(async () => {
    if (s.project) {
      await editor.flush();
      return bring({ files, text, paper });
    }
    if (!files.length) return homeBring({ text });
    const pdf = /\.pdf$/i.test(files[0].name),
      image = /\.(jpe?g|png|webp)$/i.test(files[0].name);
    if (pdf || image) {
      const place = pdf ? "Documentos" : "Fotos";
      if (s.section !== place) await navigate(place);
      return paper.addFiles(files);
    }
    return homeBring({ files });
  }, "drop");
});
addEventListener("popstate", () => work(route, location.hash));

// Mientras esta conexión siga abierta, el servidor sabe que hay una ventana en uso.
let lost;
const session = new EventSource("/api/session");
session.onopen = () => {
  clearTimeout(lost);
  $("#offline").hidden = true;
};
session.onerror = () => {
  clearTimeout(lost);
  lost = setTimeout(() => ($("#offline").hidden = false), 4000);
};
work(async () => {
  await refresh();
  if (s.dash.active && !location.hash) await runs.open(s.dash.active.id);
  else await route();
  if (!$("#device").innerHTML) api("printer/status").then(device).catch(() => {});
}, "start");
