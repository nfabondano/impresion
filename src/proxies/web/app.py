"""FastAPI: `create_app(data_dir)` monta /api/* y los estáticos de la UI. Solo para 127.0.0.1, sin auth."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlsplit

import requests
from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..importers import InvalidInputError, UpstreamError
from ..scryfall import ScryfallClient, ScryfallError
from ..store import ImageStore, NotFoundError, ProjectRepo
from . import routes_items, routes_print, routes_projects, routes_render, routes_scryfall
from .deps import ApiError, AppState, error_body

log = logging.getLogger("proxies.web")
STATIC_DIR = Path(__file__).parent / "static"
DEFAULT_ALLOWED_HOSTS = ("127.0.0.1", "localhost")
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def create_app(
    data_dir: Path,
    *,
    http: requests.Session | None = None,
    scryfall: ScryfallClient | None = None,
    allowed_hosts: tuple[str, ...] = DEFAULT_ALLOWED_HOSTS,
) -> FastAPI:
    http = http or requests.Session()
    app = FastAPI(title="proxies", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.proxies = AppState(
        data_dir=data_dir,
        store=ImageStore(data_dir),
        repo=ProjectRepo(data_dir),
        scryfall=scryfall or ScryfallClient(http),
        http=http,
    )

    @app.middleware("http")
    async def local_only(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # DNS rebinding: Host debe ser local. CSRF: una web ajena no puede mutar vía POST de formulario.
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in allowed_hosts:
            return JSONResponse(error_body("forbidden_host", f"Host no permitido: {host!r}"), status_code=403)
        origin = request.headers.get("origin")
        if request.method not in _SAFE_METHODS and origin and urlsplit(origin).hostname not in allowed_hosts:
            return JSONResponse(error_body("forbidden_origin", f"Origin no permitido: {origin}"), status_code=403)
        return await call_next(request)

    _install_error_handlers(app)
    for module in (routes_projects, routes_items, routes_render, routes_print, routes_scryfall):
        app.include_router(module.router, prefix="/api")
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


def _install_error_handlers(app: FastAPI) -> None:
    def respond(status: int, code: str, message: str, details: object = None) -> JSONResponse:
        return JSONResponse(jsonable_encoder(error_body(code, message, details)), status_code=status)

    @app.exception_handler(ApiError)
    async def api_error(_: Request, e: ApiError) -> JSONResponse:
        return respond(e.status, e.code, e.message, e.details)

    @app.exception_handler(NotFoundError)
    async def not_found(_: Request, e: NotFoundError) -> JSONResponse:
        return respond(404, "not_found", str(e))

    @app.exception_handler(InvalidInputError)
    async def invalid_input(_: Request, e: InvalidInputError) -> JSONResponse:
        return respond(422, "invalid_input", str(e))

    @app.exception_handler(UpstreamError)
    async def upstream(_: Request, e: UpstreamError) -> JSONResponse:
        return respond(e.status, "upstream_error", str(e))

    @app.exception_handler(ScryfallError)
    async def scryfall_error(_: Request, e: ScryfallError) -> JSONResponse:
        return respond(502, "upstream_error", str(e))

    @app.exception_handler(RequestValidationError)
    async def request_validation(_: Request, e: RequestValidationError) -> JSONResponse:
        return respond(422, "validation_error", "entrada no válida", _clean(e.errors()))

    @app.exception_handler(ValidationError)
    async def model_validation(_: Request, e: ValidationError) -> JSONResponse:
        return respond(422, "validation_error", "entrada no válida", _clean(e.errors()))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, e: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "http_error")
        return respond(e.status_code, code, str(e.detail))

    @app.exception_handler(Exception)
    async def unhandled(request: Request, e: Exception) -> JSONResponse:
        log.exception("error no controlado en %s %s", request.method, request.url.path)
        return respond(500, "internal_error", f"{type(e).__name__}: {e}")


def _clean(errors: object) -> object:
    """Los errores de pydantic pueden traer bytes/excepciones en `input`/`ctx`: fuera."""
    if not isinstance(errors, list | tuple):
        return errors
    return [{k: v for k, v in err.items() if k in ("loc", "msg", "type")} for err in errors if isinstance(err, dict)]
