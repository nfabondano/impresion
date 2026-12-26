"""API local del estudio. El servidor se inicia con un solo proceso."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal

import requests
from fastapi import Body, FastAPI, File, Form, Request, Response, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pypdf.errors import PdfReadError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from impresion.api.games import full, games
from impresion.domain.profiles import SETUPS, Correction, Favorite, Profile, Setup, Use
from impresion.domain.studio import calibration, plan_paper, prepare_project, setup
from impresion.images.quality import quality
from impresion.importers.catalog import Catalog
from impresion.importers.decks import COLUMNS, FORMATS, write
from impresion.importers.gather import gather
from impresion.importers.grid import extract
from impresion.importers.improve import edition, proposals
from impresion.importers.written import OWN, append
from impresion.layout.paper import documents, photos, recent, ruler
from impresion.maintenance.check import idle
from impresion.pricing.costs import Rates, quote
from impresion.printer.device import Cups, Simulator, cups_ready
from impresion.printer.direct import Direct, search
from impresion.printer.runs import Queue
from impresion.session import Presence
from impresion.storage.archive import Archive
from impresion.storage.repository import stores
from impresora.ipp import IppError
from impresora.maintenance import build_pdf
from proxies.importers.base import scryfall_card_to_draft
from proxies.models import Item, Paper, Project, RenderSettings
from proxies.presets import parse_card
from proxies.web import routes_items, routes_projects, routes_render, routes_scryfall
from proxies.web.app import _install_error_handlers
from proxies.web.deps import AppState, error_body

VERSION = "1.3.0"
WEB = Path(__file__).parents[1] / "web"
PDFJS = Path(routes_render.__file__).parent / "static" / "vendor" / "pdfjs"


def create_app(root: Path, *, simulated: bool = True, downloads: Path | None = None, worker: bool = True) -> FastAPI:
    db = Archive(root)
    downloads = downloads or Path.home() / "Downloads"
    store, repo = stores(root)
    chosen = db.get("settings", "printer", {})
    # Con las colas de CUPS ya configuradas se siguen usando. En cualquier otro equipo, conexión directa por WiFi.
    device = Simulator() if simulated else Cups() if not chosen and cups_ready() else Direct(db)
    queue = Queue(db, device, repo, store)
    stop = threading.Event()

    def work():
        while not stop.wait(1 if simulated else 4):
            try:
                db.expire()
                queue.tick()
            except Exception:
                logging.exception("No fue posible consultar la tirada")

    @asynccontextmanager
    async def lifespan(app):
        if worker:
            thread = threading.Thread(target=work, daemon=True)
            thread.start()
        yield
        stop.set()

    app = FastAPI(title="Impresión", version=VERSION, docs_url=None, redoc_url=None, lifespan=lifespan)
    state = AppState(root, store, repo, Catalog(db), requests.Session())
    app.state.proxies = state
    app.state.queue = queue
    app.state.presence = Presence()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local(request: Request, call_next):
        origin = request.headers.get("origin")
        if (
            (origin and origin != "http://" + request.headers.get("host", ""))
            or request.headers.get("sec-fetch-site") == "cross-site"
            or request.method not in ("HEAD", "GET")
            and request.headers.get("x-estudio") != "1"
        ):
            return JSONResponse(error_body("origin", "Abre la aplicación desde el escritorio."), 403)
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    _install_error_handlers(app)

    @app.exception_handler(ValueError)
    @app.exception_handler(PdfReadError)
    @app.exception_handler(IppError)
    @app.exception_handler(OSError)
    async def invalid(request, exc):
        return JSONResponse(
            error_body(
                "invalid",
                str(exc)
                if isinstance(exc, ValueError)
                else "No se pudo leer el archivo o consultar el dispositivo. Comprueba el origen.",
            ),
            422,
        )

    def fav():
        return Favorite(**db.get("settings", "favorite", {}))

    def rates():
        return Rates(**db.get("settings", "rates", {}))

    @app.get("/api/session")
    async def session():
        return StreamingResponse(app.state.presence.stream(), media_type="text/event-stream")

    @app.get("/api/dashboard")
    def dashboard():
        projects = []
        for p in repo.list():
            projects.append(
                dict(
                    id=p.id,
                    name=p.name,
                    count=sum(i.qty for i in p.items),
                    card=p.settings.default_card,
                    thumbs=[i.front.sha256 for i in p.items[:: max(1, len(p.items) // 3)][:3]],
                )
            )
        return dict(
            projects=projects,
            runs=db.all("run"),
            active=queue.current(),
            idle=idle(db),
            simulated=simulated,
            today=len(recent(downloads)),
            version=app.version,
        )

    @app.get("/api/printer/status")
    def status(use: Use = "glossy", snapshot: str | None = None):
        """Estado y papel para un trabajo concreto o para uno de los usos configurados."""
        profile = Profile(**db.get("snapshot", snapshot)["profile"]) if snapshot else setup(db, use).profile()
        return queue.inspect(profile) | dict(profile=profile)

    @app.delete("/api/printer/paper")
    def forget_paper():
        """Volver a preguntar qué papel hay cargado."""
        for slot in ("RearPaperFeed", "Cassette2"):
            db.save("settings", "paper-" + slot, {})
        return dict(ok=True)

    @app.get("/api/printer/search")
    def look():
        return dict(printers=[] if simulated else search())

    @app.post("/api/printer/connect")
    def connect(host: Annotated[str, Body(embed=True, max_length=200)]):
        if not isinstance(device, Direct):
            raise ValueError("Este equipo ya imprime con las colas de CUPS.")
        return device.connect(host)

    @app.post("/api/simulator")
    def scenario(name: str = Body(embed=True)):
        if not simulated or name not in device.scenarios:
            raise ValueError("Escenario no disponible.")
        device.scenario = name
        return status()

    def setups():
        return {use: setup(db, use) for use in SETUPS}

    @app.put("/api/setups/{use}")
    def change_setup(use: Use, body: Setup):
        db.save("settings", "setup-" + use, body.model_dump())
        return setups()

    @app.get("/api/profiles")
    def profiles():
        return dict(setups=setups(), favorite=fav(), rates=rates(), calibrations=db.all("calibration"))

    @app.put("/api/profiles")
    def preferences(favorite: Favorite, rates: Rates):
        parse_card(favorite.card)
        db.save("settings", "favorite", favorite.model_dump())
        db.save("settings", "rates", rates.model_dump())
        return profiles()

    @app.post("/api/projects", status_code=201)
    def create(body: routes_projects.ProjectCreate):
        f = fav()
        p = Project(
            name=body.name,
            settings=RenderSettings(
                backs="none", gap_mm=f.gap, bleed_mm=f.bleed, resample_dpi=720, back_mode=f.backs, default_card=f.card
            ),
        )
        repo.save(p)
        return p

    @app.post("/api/projects/{pid}/add")
    def add(pid: str, body: routes_items.ArtChoice):
        draft = scryfall_card_to_draft(state.scryfall.card(body.scryfall_id), state.import_context())
        return state.mutate(pid, lambda p: p.items.append(Item(**draft.model_dump())))

    progress: dict[str, tuple[int, int]] = {}

    @app.post("/api/projects/{pid}/import/any")
    def bring(
        pid: str,
        files: Annotated[list[UploadFile] | None, File()] = None,
        text: str = Form("", max_length=5_000_000),
        paper: Annotated[Paper, Form()] = "glossy",
        columns: str = Form(""),
        outside: bool = Form(False),
    ):
        project = state.load(pid)
        keys = [k if k in COLUMNS else "" for k in columns.split(",")] if columns else None
        uploads = [(f.filename or "archivo", f.file.read(200_000_001)) for f in files or []]
        if any(len(data) > 200_000_000 for _, data in uploads):
            raise ValueError("Cada archivo puede pesar hasta 200 MB.")

        def advance(done, total):
            progress[pid] = (done, total)

        try:
            result = gather(
                state.import_context(),
                project.settings.default_card,
                text,
                uploads,
                paper,
                keys,
                outside,
                advance,
                full(db, paper),
            )
        finally:
            progress.pop(pid, None)
        added = result.pop("items")
        if len(project.items) + len(added) > 2000:
            raise ValueError("Un proyecto admite hasta 2000 cartas distintas. Divídelo.")
        project = state.mutate(pid, lambda p: append(p, added)) if added else project
        return dict(project=project, added=[i.id for i in added], cards=sum(i.qty for i in added), **result)

    @app.get("/api/projects/{pid}/import/progress")
    def advancing(pid: str):
        done, total = progress.get(pid, (0, 0))
        return dict(done=done, total=total)

    @app.get("/api/projects/{pid}/layout")
    def layout(pid: str):
        """Hojas y huecos por papel, y calidad por carta. No crea imágenes: responde al instante."""
        project = state.load(pid)
        papers = {}
        for name in ("glossy", "plain"):
            try:
                sheets = plan_paper(db, project, name)
                fields = ("id", "face")
                papers[name] = dict(
                    sheets=[[{k: s.get(k) for k in fields} for s in sheet] for sheet in sheets],
                    free=sum("sha" not in s for sheet in sheets for s in sheet),
                )
            except ValueError as exc:
                papers[name] = dict(sheets=[], free=0, error=str(exc))
        return dict(papers=papers, quality={i.id: quality(i) for i in project.items})

    @app.get("/api/projects/{pid}/list")
    def listing(pid: str, kind: str = "texto", paper: str = "", ids: str = ""):
        if kind not in FORMATS:
            raise ValueError("Formato no disponible.")
        chosen = set(ids.split(",")) if ids else None
        items = [i for i in state.load(pid).items if (not paper or i.paper == paper) and (not chosen or i.id in chosen)]
        return dict(text=write(items, kind), extension=FORMATS[kind], count=sum(i.qty for i in items))

    @app.get("/api/editions")
    def editions(name: str, lang: str = "en"):
        if not lang.isalpha() or len(lang) > 3 or len(name) > 200:
            raise ValueError("Idioma o nombre no válido.")
        return dict(prints=[edition(c) for c in state.scryfall.prints(name, lang)])

    @app.post("/api/projects/{pid}/better")
    def better(pid: str, ids: Annotated[list[str], Body()], mode: Literal["same", "best"] = Body("same")):
        """Proponer imágenes más nítidas. No cambia nada."""
        items = [i for i in state.load(pid).items if i.id in set(ids) and i.source.get("type") not in OWN]
        return dict(proposals=proposals(state.scryfall, items, mode))

    @app.post("/api/projects/{pid}/art")
    def change_art(pid: str, choices: Annotated[dict[str, str], Body(embed=True)]):
        """Cambiar la edición de una o varias cartas. Conserva cantidad, papel, posición y categorías."""
        chosen = {key: routes_items.ArtChoice(scryfall_id=value).scryfall_id for key, value in choices.items()}
        cards = dict(zip(chosen.values(), state.scryfall.collection([{"id": v} for v in chosen.values()]), strict=True))
        if missing := [v for v, card in cards.items() if card is None]:
            raise ValueError(f"Scryfall ya no tiene {len(missing)} de las ediciones elegidas.")
        context = state.import_context()
        with ThreadPoolExecutor(6) as pool:
            made = pool.map(lambda v: (v, scryfall_card_to_draft(cards[v], context)), cards)
            drafts = dict(made)

        def apply(p: Project):
            for item in p.items:
                if item.id in chosen:
                    routes_items.adopt(item, drafts[chosen[item.id]])

        return state.mutate(pid, apply)

    @app.post("/api/projects/{pid}/preflight")
    def preflight(pid: str, paper: Literal["glossy", "plain"] = "glossy"):
        return prepare_project(db, store, state.load(pid), dry=True, paper=paper)

    @app.post("/api/projects/{pid}/prepare")
    def prepare(pid: str, back: str | None = None, paper: Literal["glossy", "plain"] = "glossy"):
        with state.lock(pid):
            return prepare_project(db, store, state.load(pid), back, paper=paper)

    @app.post("/api/projects/{pid}/backs")
    def common_back(pid: str, file: UploadFile | None = None):
        """Dorso común para las cartas que no tienen el suyo. Sin archivo, lo quita."""
        ref = store.put(file.file.read(50_000_001)) if file else None

        def apply(p: Project):
            p.settings = p.settings.model_copy(update={"backs": ref.sha256 if ref else "none"})

        return state.mutate(pid, apply)

    @app.post("/api/import/grid")
    def grid(
        file: UploadFile,
        project: str = Form(),
        cols: int = Form(0, ge=0, le=15),
        rows: int = Form(0, ge=0, le=15),
        margin_x: int = Form(0, ge=0),
        margin_y: int = Form(0, ge=0),
        gap: int = Form(0, ge=0),
        preview: bool = Form(False),
        paper: Annotated[Paper, Form()] = "glossy",
    ):
        project_obj = state.load(project)
        result = extract(
            file.file.read(),
            store,
            cols,
            rows,
            margin_x,
            margin_y,
            gap,
            project_obj.settings.default_card,
            preview,
            paper,
        )
        if preview:
            return result
        return state.mutate(project, lambda p: p.items.extend(result))

    @app.get("/api/documents/today")
    def today():
        return recent(downloads)

    @app.post("/api/documents")
    def docs(
        files: Annotated[list[UploadFile] | None, File()] = None,
        order: str = Form("[]"),
        real: bool = Form(False),
    ):
        import json

        files = files or []
        names = {f["name"] for f in recent(downloads)}
        data = []
        for entry in json.loads(order):
            if isinstance(entry, str) and entry in names:
                path = downloads / entry
                if path.is_symlink() or path.resolve().parent != downloads.resolve():
                    raise ValueError("Ruta inválida.")
                data.append(path.read_bytes())
            elif isinstance(entry, int) and 0 <= entry < len(files):
                files[entry].file.seek(0)
                data.append(files[entry].file.read())
            else:
                raise ValueError("Actualiza los PDF de hoy.")
        if not data:
            data = [f.file.read() for f in files]
        return documents(db, data, setup(db, "documents"), real)

    @app.post("/api/photos")
    def pictures(
        files: list[UploadFile],
        mode: Literal["fit", "real", "crop"] = Form("fit"),
        width: float = Form(100, gt=0),
        height: float = Form(150, gt=0),
        copies: int = Form(1, ge=1, le=99),
    ):
        return photos(db, [f.file.read() for f in files], mode, width, height, copies, setup(db, "photos"))

    @app.post("/api/calibration")
    def calibrate(
        use: Annotated[Use, Body()] = "plain",
        duplex: bool = Body(False),
        correction: Annotated[Correction | None, Body()] = None,
    ):
        p = setup(db, use).model_copy(update={"sides": "two" if duplex else "one"}).profile()
        if correction:
            correction.date = str(date.today())
            db.save("calibration", p.key, correction.model_dump() | {"key": p.key})
        current = calibration(db, p)
        return db.snapshot(p, "Calibración", [(ruler(p, current), [])], [], calibration=current.model_dump())

    @app.post("/api/maintenance")
    def maintenance():
        chosen = setup(db, "plain").model_copy(update={"kind": "plain", "color": True, "sides": "one"})
        if chosen.page == "Legal":
            chosen = SETUPS["plain"]
        page = "a4" if chosen.page == "A4" else "letter"
        return db.snapshot(chosen.profile(), "Mantenimiento", [(build_pdf(page, datetime.now()), [])], [])

    @app.get("/api/snapshots/{key}")
    def snapshot(key: str):
        return db.get("snapshot", key)

    @app.get("/api/snapshots/{key}/pdf")
    def pdf(key: str, n: int | None = None):
        s = snapshot(key)
        return Response(
            db.read(s, n) if n is not None else db.export(s),
            media_type="application/pdf",
            headers={"Content-Disposition": "inline; filename=impresion.pdf"},
        )

    @app.post("/api/runs")
    def start(
        snapshot: str = Body(),
        approved: bool = Body(False),
        checked: bool = Body(False),
        repeat: str | None = Body(None),
    ):
        return queue.start(snapshot, approved, checked, repeat)

    @app.get("/api/runs/{key}")
    def run(key: str):
        return db.get("run", key)

    @app.post("/api/runs/{key}/replace")
    def replace(key: str, n: int = Body(), source: int = Body(), dest: int = Body(), origin: int | None = Body(None)):
        return queue.replace(key, n, source, dest, origin)

    @app.post("/api/runs/{key}/{action}")
    def change(
        key: str,
        action: Literal["pause", "resume", "recover", "confirm", "close"],
        n: int | None = Body(None),
        decision: str | None = Body(None),
    ):
        return queue.change(key, action, n, decision)

    @app.get("/api/costs/{key}")
    def costs(key: str):
        r = db.get("run", key, {})
        s = snapshot(r["snapshot"] if r else key)
        prices = Rates(**r["rates"]) if r else rates()
        return dict(budget=quote(s, prices), actual=quote(s, prices, r) if r else None, rates=prices)

    for routes in (routes_projects, routes_items, routes_scryfall, routes_render):
        app.include_router(routes.router, prefix="/api")
    app.include_router(games(db, state), prefix="/api")
    app.mount("/pdfjs", StaticFiles(directory=PDFJS))
    app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
