from __future__ import annotations

import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ValidationError

from ..layout import build_calibration
from ..models import Project, RenderKind, RenderPlan, RenderSettings, utcnow
from ..presets import parse_card, parse_page
from ..pricing import Quote, quote
from ..render import OVERSIZED_SUFFIX, plan_project, render_project
from ..store import atomic_write
from .deps import ApiError, AppState, get_state

router = APIRouter(tags=["render"])
State = Annotated[AppState, Depends(get_state)]
PDF_NAME = "standard.pdf"
LAST_RENDER = "render.json"
_MEDIA = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}


class RenderedGroup(RenderPlan):
    url: str | None = None  # None en seco


class LastRender(BaseModel):
    """Último render con PDF, guardado junto a los PDFs para restaurar la previsualización tras recargar."""

    generated_at: datetime
    backs: str  # dorsos usados: la preview etiqueta FRENTE/DORSO según esto
    results: list[RenderedGroup]
    stale: bool = False  # el proyecto cambió después de generar (se calcula al leer)


class RenderResponse(BaseModel):
    results: list[RenderedGroup]
    quote: Quote  # precios de las cartas normales (pricing.quote)


def pdf_path(state: AppState, project_id: str, kind: RenderKind) -> Path:
    stem = Path(PDF_NAME).stem
    name = PDF_NAME if kind == "standard" else f"{stem}{OVERSIZED_SUFFIX}.pdf"
    return state.out_dir / project_id / name


@router.post("/projects/{project_id}/render")
def render(
    project_id: str,
    state: State,
    settings: Annotated[RenderSettings | None, Body()] = None,
    dry: Annotated[bool, Query()] = False,
) -> RenderResponse:
    """Con cuerpo: usa esas settings y las guarda en el proyecto. `?dry=1`: solo grid/páginas, sin PDF."""
    if settings is not None:

        def save_settings(p: Project) -> None:
            p.settings = settings

        project = state.mutate(project_id, save_settings)
    else:
        project = state.load(project_id)
    use = settings or project.settings
    try:
        if dry:
            groups = [RenderedGroup(**p.model_dump()) for p in plan_project(project, use, state.store)]
            return RenderResponse(results=groups, quote=quote(project.items))
        with state.lock(project_id):
            out = state.out_dir / project_id
            (out / LAST_RENDER).unlink(missing_ok=True)
            for old in out.glob("*.pdf"):
                old.unlink()
            results = render_project(project, use, state.store, out, filename=PDF_NAME)
            version = time.time_ns() // 1_000_000
            groups = [
                RenderedGroup(
                    **r.model_dump(exclude={"pdf_path"}), url=f"/api/projects/{project_id}/pdf/{r.kind}?v={version}"
                )
                for r in results
            ]
            last = LastRender(generated_at=utcnow(), backs=use.backs, results=groups)
            atomic_write(out / LAST_RENDER, last.model_dump_json(exclude={"stale"}).encode())
    except ValueError as e:
        raise ApiError(422, "render_error", str(e)) from e
    return RenderResponse(results=groups, quote=quote(project.items))


@router.get("/projects/{project_id}/render/last")
def last_render(project_id: str, state: State) -> LastRender:
    """Último PDF generado (si sigue en disco); `stale` si el proyecto se modificó después."""
    project = state.load(project_id)
    path = state.out_dir / project_id / LAST_RENDER
    try:
        last = LastRender.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as e:
        raise ApiError(404, "render_not_found", "este proyecto no tiene un PDF generado") from e
    if not all(pdf_path(state, project_id, g.kind).exists() for g in last.results):
        raise ApiError(404, "render_not_found", "faltan los PDFs del último render: genera de nuevo")
    last.stale = project.updated_at > last.generated_at
    return last


@router.get("/projects/{project_id}/pdf/{kind}", response_class=FileResponse)
def get_pdf(project_id: str, kind: RenderKind, state: State) -> FileResponse:
    project = state.load(project_id)
    path = pdf_path(state, project_id, kind)
    if not path.exists():
        raise ApiError(404, "pdf_not_found", f"no hay PDF {kind}: genera primero")
    filename = f"{project.name}-{kind}.pdf".replace('"', "")
    return FileResponse(
        path,
        media_type="application/pdf",
        headers={"Cache-Control": "no-store"},
        content_disposition_type="inline",
        filename=filename,
    )


@router.get("/images/{sha256}", response_class=FileResponse)
def get_image(sha256: str, state: State) -> FileResponse:
    path = state.store.get_path(sha256)
    return FileResponse(
        path,
        media_type=_MEDIA[path.suffix.lstrip(".")],
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/images/{sha256}/thumb", response_class=FileResponse)
def get_thumb(sha256: str, state: State) -> FileResponse:
    return FileResponse(
        state.store.thumb(sha256),
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/calibration.pdf")
def calibration(
    page: str = "a4",
    card: str = "mtg",
    dx: float = 0.0,
    dy: float = 0.0,
    margin: Annotated[float | None, Query(ge=0, le=50)] = None,
) -> Response:
    try:
        page_size, card_size = parse_page(page, margin), parse_card(card)
    except ValueError as e:
        raise ApiError(422, "invalid_input", str(e)) from e
    with tempfile.TemporaryDirectory(prefix="proxies-calib-") as tmp:
        out = build_calibration(page_size, card_size, Path(tmp) / "calib.pdf", (dx, dy))
        data = out.read_bytes()
    return Response(
        data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="calib-{page}-{card}.pdf"', "Cache-Control": "no-store"},
    )
