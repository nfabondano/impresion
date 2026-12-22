"""Impresión directa desde la UI: perfiles de papel y trabajos `lp` sobre el último PDF generado."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from .. import printing
from ..control import ControlNeed, control_needs, read_idle
from ..models import RenderKind
from .deps import ApiError, AppState, get_state
from .routes_render import pdf_path

router = APIRouter(tags=["print"])
State = Annotated[AppState, Depends(get_state)]


class PrintSetup(BaseModel):
    printers: list[str]
    default_printer: str | None
    cups_error: str | None  # CUPS no responde: la UI lo muestra en vez de los botones
    default_profile: str
    profiles: dict[str, printing.PaperProfile]


class PrintPlan(BaseModel):
    profile: str
    steps: list[str]  # etiquetas, en orden; POST con step = índice
    control: list[ControlNeed] = []  # hojas de control pendientes antes de imprimir (aviso, no bloquea)


class PrintRequest(BaseModel):
    profile: str | None = None
    step: int = 0


class PrintSent(BaseModel):
    job: str
    label: str


@router.get("/print/setup")
def setup() -> PrintSetup:
    cfg = printing.load_config()
    try:
        names, default = printing.list_printers()
        error = None
    except printing.PrintError as e:
        names, default, error = [], None, str(e)
    return PrintSetup(
        printers=names,
        default_printer=default,
        cups_error=error,
        default_profile=cfg.default_profile,
        profiles=cfg.profiles,
    )


@dataclass(frozen=True)
class _Job:
    name: str
    profile: printing.PaperProfile
    backs: bool
    steps: list[printing.PrintStep]


def _job(state: AppState, project_id: str, kind: RenderKind, profile: str | None) -> _Job:
    state.load(project_id)
    pdf = pdf_path(state, project_id, kind)
    if not pdf.exists():
        raise ApiError(404, "pdf_not_found", f"no hay PDF {kind}: genera primero")
    try:
        name, prof = printing.load_config().profile(profile)
    except ValueError as e:
        raise ApiError(422, "invalid_input", str(e)) from e
    backs = printing.has_back_pages(pdf)
    return _Job(name, prof, backs, printing.plan_print(pdf, prof, backs=backs))


@router.get("/projects/{project_id}/print/{kind}")
def print_plan(project_id: str, kind: RenderKind, state: State, profile: str | None = None) -> PrintPlan:
    job = _job(state, project_id, kind, profile)
    control = control_needs(job.name, job.profile, duplex=job.backs, idle=read_idle(), now=datetime.now(UTC))
    return PrintPlan(profile=job.name, steps=[s.label for s in job.steps], control=control)


@router.post("/projects/{project_id}/print/{kind}")
def print_pdf(project_id: str, kind: RenderKind, body: PrintRequest, state: State) -> PrintSent:
    steps = _job(state, project_id, kind, body.profile).steps
    if not 0 <= body.step < len(steps):
        raise ApiError(422, "invalid_input", f"step {body.step} fuera de rango (hay {len(steps)})")
    step = steps[body.step]
    try:
        job = printing.submit(step)
    except printing.PrintError as e:
        raise ApiError(503, "print_error", str(e)) from e
    return PrintSent(job=job, label=step.label)
