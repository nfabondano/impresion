"""Comando para agentes y scripts: consultar, preparar y exportar. Responde JSON y nunca imprime.

Usa la sesión que ya está abierta. Si no hay ninguna, levanta un servidor temporal sin ventana.
"""

import argparse
import json
import sys
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from socket import AF_INET, SOCK_STREAM, socket
from typing import Any
from urllib.parse import quote

import requests
import uvicorn

from impresion import system
from impresion.desktop import HOST, acquire
from proxies.store import atomic_write


class AgentError(RuntimeError):
    """Fallo que el agente puede leer y corregir."""


class Studio:
    def __init__(self, port: int) -> None:
        self.base = f"http://{HOST}:{port}/api/"
        self.http = requests.Session()
        self.http.trust_env = False  # nunca enviar el tráfico local a un proxy
        self.http.headers["X-Estudio"] = "1"

    def call(self, path: str, method: str = "GET", **kwargs: Any) -> requests.Response:
        try:
            response = self.http.request(method, self.base + path, timeout=600, **kwargs)
        except requests.RequestException as exc:
            raise AgentError("La sesión de Impresión no responde.") from exc
        if not response.ok:
            try:
                message = response.json()["error"]["message"]
            except ValueError, KeyError, TypeError:
                message = f"Respuesta {response.status_code}"
            raise AgentError(message)
        return response

    def json(self, path: str, method: str = "GET", **kwargs: Any) -> Any:
        return self.call(path, method, **kwargs).json()


@contextmanager
def connect(root: Path, simulate: bool) -> Iterator[Studio]:
    root.mkdir(parents=True, exist_ok=True)
    with (root / f"servidor-{'simulado' if simulate else 'epson'}.lock").open("a+") as lock:
        if port := acquire(lock):
            yield Studio(port)
            return
        from impresion.api.app import create_app

        lock.truncate(0)
        with socket(AF_INET, SOCK_STREAM) as listener:
            listener.bind((HOST, 0))
            # Sin trabajador: una tirada pendiente no avanza por culpa de una consulta.
            app = create_app(root, simulated=simulate, worker=False)
            config = uvicorn.Config(app, log_level="error", access_log=False, timeout_graceful_shutdown=1)
            server = uvicorn.Server(config)
            thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
            try:
                while not server.started:
                    if not thread.is_alive():
                        raise AgentError("No se pudo iniciar el servidor temporal.")
                    time.sleep(0.02)
                yield Studio(listener.getsockname()[1])
            finally:
                server.should_exit = True
                thread.join(5)
        system.release(lock)


PAPERS = {"brillante": "glossy", "normal": "plain", "tengo": "none"}
NAMES = {v: k for k, v in PAPERS.items()}


def summary(project: dict[str, Any], quality: dict[str, Any] | None = None) -> dict[str, Any]:
    def row(i: dict[str, Any]) -> dict[str, Any]:
        source = i["source"]
        out = dict(id=i["id"], name=i["name"], qty=i["qty"], paper=NAMES[i["paper"]], two_sided=bool(i["back"]))
        if source.get("set"):
            out["edition"] = f"{source['set'].upper()} {source.get('collector_number', '')}".strip()
        if quality:
            out |= dict(dpi=quality[i["id"]]["dpi"], quality=quality[i["id"]]["level"])
        return out

    items = project["items"]
    return dict(
        id=project["id"],
        name=project["name"],
        format=project["settings"]["default_card"],
        cards=sum(i["qty"] for i in items),
        papers={name: sum(i["qty"] for i in items if i["paper"] == key) for name, key in PAPERS.items()},
        items=[row(i) for i in items],
    )


def status(studio: Studio, args: argparse.Namespace) -> Any:
    board = studio.json("dashboard")
    keys = ("ready", "message", "paper", "tray", "markers")
    printers = {
        name: studio.json(f"printer/status?use={use}")
        for name, use in (("cartas", "glossy"), ("cartas_normal", "plain"), ("documentos", "documents"))
    }
    return dict(
        version=board["version"],
        simulated=board["simulated"],
        projects=len(board["projects"]),
        active_run=board["active"] and {k: board["active"][k] for k in ("id", "title", "state")},
        idle_days=board["idle"],
        printer={name: {k: info[k] for k in keys} for name, info in printers.items()},
    )


def listing(studio: Studio, args: argparse.Namespace) -> Any:
    if args.project:
        base = f"projects/{args.project}"
        return summary(studio.json(base), studio.json(f"{base}/layout")["quality"])
    return [{k: p[k] for k in ("id", "name", "count", "card")} for p in studio.json("dashboard")["projects"]]


def create(studio: Studio, args: argparse.Namespace) -> Any:
    project = studio.json("projects", "POST", json={"name": args.name})
    if args.format:
        project["settings"] |= {
            "default_card": args.format,
            "gap_mm": 10 if args.format == "oversized" else 4,
            "bleed_mm": 0.5,
        }
        project = studio.json(f"projects/{project['id']}", "PUT", json=project)
    return summary(project)


def load(studio: Studio, args: argparse.Namespace) -> Any:
    """Enlace, lista o archivos: el formato se reconoce por el contenido."""
    data = {"paper": PAPERS[args.paper], "columns": args.columns or "", "outside": str(args.outside).lower()}
    files = [("files", (p.name, p.read_bytes())) for p in args.files or []]
    if args.url:
        data["text"] = args.url
    elif args.list and str(args.list) == "-":
        data["text"] = sys.stdin.read()
    elif args.list:
        files.append(("files", (args.list.name, args.list.read_bytes())))
    if not files and not data["text"].strip():
        raise AgentError("La lista está vacía.")
    base = f"projects/{args.project}"
    result = studio.json(f"{base}/import/any", "POST", files=files or {"text": (None, data["text"])}, data=data)
    added = set(result["added"])
    for name in result["grids"]:
        # PDF en cuadrícula: la ventana deja ajustar el corte; aquí se usa el que se detecta.
        source = next(p for p in [*(args.files or []), args.list] if p and p.name == name)
        form = {"project": args.project, "paper": PAPERS[args.paper]}
        before = {i["id"] for i in result["project"]["items"]}
        project = studio.json("import/grid", "POST", files={"file": (name, source.read_bytes())}, data=form)
        added |= {i["id"] for i in project["items"]} - before
        result["project"] = project
    out = dict(
        added=[i for i in summary(result["project"])["items"] if i["id"] in added],
        errors=[" · ".join(v for v in (e.get("name"), e["message"]) if v) for e in result["problems"]],
        notes=[f"{n['name']} · {n['message']}" for n in result["notes"]],
        outside=result["outside"],
    )
    if result["table"]:
        out["table"] = result["table"]
        out["errors"].append("No reconozco las columnas. Indícalas en orden con --columnas.")
    return out


def write(studio: Studio, args: argparse.Namespace) -> Any:
    """Carta, ayuda o tablero a partir de un texto. Con --carta rehace una que ya existe."""
    source = sys.stdin.read() if str(args.file) == "-" else args.file.read_text("utf-8")
    design: dict[str, Any] = dict(kind="tablero" if args.size == "hoja" else "carta", text=source)
    body: dict[str, Any] = dict(card=args.size or "mtg", paper=PAPERS[args.paper], qty=args.qty or 1)
    if args.card:
        _, item = one(studio, args)
        if item["source"].get("type") != "design":
            raise AgentError("Esa carta no se escribió aquí: no tiene texto que cambiar.")
        design = item["source"]["design"] | {"text": source} | ({"kind": design["kind"]} if args.size else {})
        body = dict(card=args.size or item["card"], item=item["id"], qty=args.qty or item["qty"])
        body["back"] = item["source"]["back"]
    for key in ("title", "subtitle", "mark", "theme", "foot"):
        if getattr(args, key) is not None:
            design[key] = getattr(args, key)
    if args.back:
        body["back"] = dict(kind="dorso", title=args.back, theme=design.get("theme", "neutro"))
    before = {i["id"] for i in studio.json(f"projects/{args.project}")["items"]}
    project = studio.json(f"projects/{args.project}/designs", "POST", json=body | {"design": design})
    return next(i for i in summary(project)["items"] if i["id"] == body.get("item") or i["id"] not in before)


def divide(studio: Studio, args: argparse.Namespace) -> Any:
    """Tablero o póster en varias hojas con solape."""
    form = dict(sheets=args.sheets, overlap=args.overlap, credit=args.credit, name=args.name, paper=PAPERS[args.paper])
    files = {"file": (args.file.name, args.file.read_bytes())}
    result = studio.json(f"projects/{args.project}/split", "POST", files=files, data=form)
    added = set(result["added"])
    return dict(
        added=[i for i in summary(result["project"])["items"] if i["id"] in added],
        **{k: result[k] for k in ("sheets", "scale", "piece")},
    )


def lines(studio: Studio, args: argparse.Namespace) -> Any:
    paper = f"&paper={PAPERS[args.paper]}" if args.paper else ""
    result = studio.json(f"projects/{args.project}/list?kind={args.format}{paper}")
    if not args.output:
        return result
    if args.output.exists():
        raise AgentError(f"Ya existe {args.output}.")
    atomic_write(args.output.resolve(), result["text"].encode())
    return dict(file=str(args.output.resolve()), count=result["count"])


def fold(text: Any) -> str:
    raw = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return "".join(c for c in raw if not unicodedata.combining(c)).strip()


FILTERS: dict[str, Callable[[dict[str, Any], Any], list[str]]] = {
    "tipo": lambda i, q: [i["source"].get("type_line", "").split(" // ")[0]],
    "categoria": lambda i, q: i["source"].get("categories", []),
    "etiqueta": lambda i, q: [i["source"].get("label", "")],
    "seccion": lambda i, q: [i["source"].get("section", "")],
    "calidad": lambda i, q: [q[i["id"]]["level"]],
    "papel": lambda i, q: [NAMES[i["paper"]]],
}


def choose(items: list[dict[str, Any]], quality: Any, selector: str) -> list[dict[str, Any]]:
    """Cartas por id, por nombre exacto o por filtro (`tipo:land`). Si no coincide ninguna, es un error."""
    kind, _, value = selector.partition(":")
    if value and (read := FILTERS.get(fold(kind))):
        wanted = fold(value)
        partial = fold(kind) == "tipo"
        found = [i for i in items if any(wanted in fold(v) if partial else wanted == fold(v) for v in read(i, quality))]
    else:
        found = [i for i in items if i["id"] == selector or fold(i["name"]) == fold(selector)]
    if not found:
        raise AgentError(f"Ninguna carta coincide con «{selector}».")
    return found


def share(studio: Studio, args: argparse.Namespace) -> Any:
    base = f"projects/{args.project}"
    project, quality = studio.json(base), studio.json(f"{base}/layout")["quality"]
    orders = {name: getattr(args, name) or [] for name in PAPERS}
    if not any(orders.values()):
        raise AgentError("Indica --brillante, --normal o --tengo.")
    assigned: dict[str, str] = {}
    for name, selectors in orders.items():
        for item in [i for s in selectors for i in choose(project["items"], quality, s)]:
            if assigned.setdefault(item["id"], name) != name:
                raise AgentError(f"«{item['name']}» aparece en dos papeles.")
    for item in project["items"]:
        paper = PAPERS.get(assigned.get(item["id"], ""))
        if paper and item["paper"] != paper:
            item |= dict(paper=paper, target=None, back_target=None)
    return summary(studio.json(base, "PUT", json=project), quality)


def editions(studio: Studio, args: argparse.Namespace) -> Any:
    found = studio.json(f"editions?name={quote(args.name)}&lang={args.lang}")["prints"]
    keys = ("id", "set", "set_name", "collector_number", "lang", "highres", "style")
    return [{k: p.get(k) for k in keys} for p in found]


def one(studio: Studio, args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    project = studio.json(f"projects/{args.project}")
    found = choose(project["items"], {}, args.card) if ":" not in args.card else []
    if len(found) != 1:
        raise AgentError("Indica una sola carta, por nombre exacto o id.")
    return project, found[0]


def change(studio: Studio, args: argparse.Namespace) -> Any:
    project, item = one(studio, args)
    wanted = args.edition.lower().replace("/", " ").split()
    prints = studio.json(f"editions?name={quote(item['name'])}&lang={args.lang}")["prints"]
    match = next((p for p in prints if wanted in ([p["id"]], [p["set"].lower(), p["collector_number"].lower()])), None)
    if not match:
        raise AgentError(f"«{item['name']}» no tiene esa edición. Mira `ediciones`.")
    project = studio.json(f"projects/{args.project}/art", "POST", json={"choices": {item["id"]: match["id"]}})
    return next(i for i in summary(project)["items"] if i["id"] == item["id"])


def name_card(studio: Studio, args: argparse.Namespace) -> Any:
    project, item = one(studio, args)
    item["name"] = args.name
    project = studio.json(f"projects/{args.project}", "PUT", json=project)
    return next(i for i in summary(project)["items"] if i["id"] == item["id"])


USES = {"brillante": "glossy", "normal": "plain", "documentos": "documents", "fotos": "photos"}
WORDS: dict[str, tuple[str, dict[str, Any]]] = {
    "size": ("page", {"carta": "Letter", "a4": "A4", "oficio": "Legal"}),
    "kind": ("kind", {"normal": "plain", "brillante": "glossy", "mate": "matte"}),
    "slot": ("slot", {"bandeja2": "Cassette2", "posterior": "RearPaperFeed"}),
    "color": ("color", {"color": True, "gris": False}),
    "sides": ("sides", {"una": "one", "dos": "two"}),
    "quality": ("quality", {"normal": "normal", "alta": "high"}),
}


def papers(studio: Studio, args: argparse.Namespace) -> Any:
    """Papel, color y caras de cada uso. Sin opciones, solo consulta."""
    setups = studio.json("profiles")["setups"]
    new = {WORDS[k][0]: WORDS[k][1][getattr(args, k)] for k in WORDS if getattr(args, k)}
    if new and not args.use:
        raise AgentError("Indica qué uso quieres cambiar: " + ", ".join(USES))
    if new:
        setups = studio.json(f"setups/{USES[args.use]}", "PUT", json=setups[USES[args.use]] | new)
    return {name: setups[key] for name, key in USES.items() if not args.use or name == args.use}


def prepare(studio: Studio, args: argparse.Namespace) -> Any:
    """Un resultado por papel: cada uno es una tirada distinta."""
    used = {i["paper"] for i in studio.json(f"projects/{args.project}")["items"]}
    wanted = [args.paper] if args.paper else [n for n, key in PAPERS.items() if key in used and key != "none"]
    if not wanted or PAPERS[wanted[0]] not in used:
        raise AgentError("No hay cartas para imprimir en ese papel.")
    return {name: sheets(studio, args.project, PAPERS[name]) for name in wanted}


def sheets(studio: Studio, project: str, paper: str) -> dict[str, Any]:
    snap = studio.json(f"projects/{project}/prepare?paper={paper}", "POST")
    cost = studio.json(f"costs/{snap['id']}")["budget"]
    return dict(
        snapshot=snap["id"],
        paper=snap["profile"]["label"],
        color=snap["profile"]["color"],
        sides="dos" if snap["profile"]["duplex"] or snap.get("other") else "una",
        backs=snap.get("other"),
        sheets=[
            dict(
                n=s["n"],
                cards=[c["name"] for c in s["slots"] if "sha" in c],
                free=sum("sha" not in c for c in s["slots"]),
            )
            for s in snap["sheets"]
        ],
        warnings=snap["warnings"],
        review=snap["review"],
        cost_cop=cost["total"],
    )


def export(studio: Studio, args: argparse.Namespace) -> Any:
    """Un PDF por papel. Con dos papeles se añade su nombre al del archivo."""
    result = prepare(studio, args)
    target: Path = args.output.resolve()
    files = {
        name: target if len(result) == 1 else target.with_name(f"{target.stem}-{name}{target.suffix}")
        for name in result
    }
    if not args.overwrite and (taken := next((f for f in files.values() if f.exists()), None)):
        raise AgentError(f"Ya existe {taken}. Usa --sobrescribir para reemplazarlo.")
    for name, file in files.items():
        data = studio.call(f"snapshots/{result[name]['snapshot']}/pdf").content
        atomic_write(file, data)
        result[name] |= dict(file=str(file), bytes=len(data))
        if behind := result[name]["backs"]:  # papel que se voltea a mano: los dorsos van en otro archivo
            other = file.with_name(f"{file.stem}-dorsos{file.suffix}")
            if other.exists() and not args.overwrite:
                raise AgentError(f"Ya existe {other}. Usa --sobrescribir para reemplazarlo.")
            atomic_write(other, studio.call(f"snapshots/{behind}/pdf").content)
            result[name]["backs_file"] = str(other)
    return result


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="impresion agente", description=__doc__)
    root.add_argument("--data", type=Path, default=system.data_dir())
    root.add_argument("--simulate", action="store_true", help="Usar la sesión del simulador")
    commands = root.add_subparsers(dest="command", required=True)

    def add(name: str, run: Any, text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(run=run)
        return sub

    add("estado", status, "Impresora, papel, tinta y tirada activa")
    add("proyectos", listing, "Lista de proyectos, o el detalle de uno").add_argument("project", nargs="?")
    new = add("crear", create, "Crear un proyecto")
    new.add_argument("name")
    new.add_argument("--formato", dest="format", choices=("mtg", "oversized", "poker", "tarot", "euro", "bridge"))
    source = add("importar", load, "Añadir cartas a un proyecto")
    source.add_argument("project")
    kind = source.add_mutually_exclusive_group(required=True)
    kind.add_argument("--lista", dest="list", type=Path, help="Archivo de mazo en cualquier formato; - para la entrada")
    kind.add_argument("--enlace", dest="url", help="Página del mazo o imagen")
    kind.add_argument("--archivos", dest="files", type=Path, nargs="+", help="Imágenes, Word, PDF o listas")
    source.add_argument("--papel", dest="paper", choices=PAPERS, default="brillante")
    source.add_argument("--columnas", dest="columns", help="Orden de las columnas de una tabla sin encabezado")
    source.add_argument("--fuera", dest="outside", action="store_true", help="Traer solo lo marcado fuera del mazo")
    pen = add("escribir", write, "Escribir una carta, ayuda o tablero desde un texto")
    pen.add_argument("project")
    pen.add_argument("file", type=Path, help="Texto con # Título, - punto, [ ] casilla, | 1 | 2 |; - para la entrada")
    pen.add_argument("--carta", dest="card", help="Rehacer esta carta escrita, por nombre exacto o id")
    pen.add_argument("--titulo", dest="title")
    pen.add_argument("--subtitulo", dest="subtitle")
    pen.add_argument("--marca", dest="mark", help="Hasta 4 letras dentro del hexágono")
    pen.add_argument("--fondo", dest="theme", choices=("neutro", "azul", "rojo", "verde", "claro"))
    pen.add_argument("--pie", dest="foot")
    pen.add_argument("--dorso", dest="back", help="Título del dorso")
    pen.add_argument("--tamano", dest="size", help="mtg, 65x100, 103x128 o «hoja» para un tablero")
    pen.add_argument("--cantidad", dest="qty", type=int)
    pen.add_argument("--papel", dest="paper", choices=PAPERS, default="brillante")
    knife = add("partir", divide, "Partir un tablero grande (PDF o imagen) en hojas para pegar")
    knife.add_argument("project")
    knife.add_argument("file", type=Path)
    knife.add_argument("--hojas", dest="sheets", type=int, default=2, help="0 para tamaño real")
    knife.add_argument("--solape", dest="overlap", type=float, default=10, help="mm que comparten dos hojas")
    knife.add_argument("--credito", dest="credit", default="", help="Autoría que se escribe bajo cada hoja")
    knife.add_argument("--nombre", dest="name", default="")
    knife.add_argument("--papel", dest="paper", choices=PAPERS, default="brillante")
    text = add("lista", lines, "Escribir la lista para otra aplicación")
    text.add_argument("project")
    text.add_argument("--formato", dest="format", choices=("texto", "csv", "arena", "dek"), default="texto")
    text.add_argument("--papel", dest="paper", choices=PAPERS)
    text.add_argument("--salida", dest="output", type=Path)
    split = add("repartir", share, "Elegir el papel de cada carta: id, nombre o filtro (tipo:land, categoria:Ramp)")
    split.add_argument("project")
    for name in PAPERS:
        split.add_argument(f"--{name}", nargs="+", metavar="CARTA")
    prints = add("ediciones", editions, "Ediciones de una carta")
    prints.add_argument("name")
    prints.add_argument("--idioma", dest="lang", default="en")
    swap = add("cambiar", change, "Cambiar la edición de una carta")
    swap.add_argument("project")
    swap.add_argument("card")
    swap.add_argument("edition", help="Id de Scryfall o «edición número», por ejemplo «mh3 247»")
    swap.add_argument("--idioma", dest="lang", default="any")
    label = add("nombrar", name_card, "Poner nombre a una carta")
    label.add_argument("project")
    label.add_argument("card")
    label.add_argument("name")
    how = add("papel", papers, "Ver o cambiar papel, color y caras de cada uso")
    how.add_argument("use", nargs="?", choices=USES)
    for flag, key in (
        ("tamano", "size"),
        ("tipo", "kind"),
        ("bandeja", "slot"),
        ("color", "color"),
        ("caras", "sides"),
        ("calidad", "quality"),
    ):
        how.add_argument(f"--{flag}", dest=key, choices=WORDS[key][1])
    ready = add("preparar", prepare, "Distribuir las hojas de cada papel y revisar avisos")
    ready.add_argument("project")
    ready.add_argument("--papel", dest="paper", choices=("brillante", "normal"))
    out = add("exportar", export, "Guardar el PDF listo para imprimir")
    out.add_argument("project")
    out.add_argument("output", type=Path)
    out.add_argument("--papel", dest="paper", choices=("brillante", "normal"))
    out.add_argument("--sobrescribir", dest="overwrite", action="store_true")
    return root


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        with connect(args.data.resolve(), args.simulate) as studio:
            result = args.run(studio, args)
    except (AgentError, OSError, UnicodeError, SystemExit) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
