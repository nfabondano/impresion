from __future__ import annotations

import shutil
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from ..models import Project, new_id, utcnow
from ..presets import CARD_PRESETS, PAGE_PRESETS
from .deps import ApiError, AppState, get_state

router = APIRouter(tags=["projects"])
State = Annotated[AppState, Depends(get_state)]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ProjectSummary(BaseModel):
    id: str
    name: str
    created_at: datetime
    updated_at: datetime
    items: int
    cards: int


@router.get("/presets")
def presets() -> dict[str, list[dict[str, Any]]]:
    return {
        "cards": [
            {"name": c.name, "width_mm": c.width_mm, "height_mm": c.height_mm, "corner_mm": c.corner_mm, "note": c.note}
            for c in CARD_PRESETS.values()
        ],
        "pages": [
            {"name": p.name, "width_mm": p.width_mm, "height_mm": p.height_mm, "margin_mm": p.margin_mm}
            for p in PAGE_PRESETS.values()
        ],
    }


@router.get("/projects")
def list_projects(state: State) -> list[ProjectSummary]:
    return [
        ProjectSummary(
            id=p.id,
            name=p.name,
            created_at=p.created_at,
            updated_at=p.updated_at,
            items=len(p.items),
            cards=sum(i.qty for i in p.items),
        )
        for p in state.repo.list()
    ]


@router.post("/projects", status_code=201)
def create_project(body: ProjectCreate, state: State) -> Project:
    project = Project(name=body.name)
    state.repo.save(project)
    return project


@router.get("/projects/{project_id}")
def get_project(project_id: str, state: State) -> Project:
    return state.load(project_id)


@router.put("/projects/{project_id}")
def put_project(project_id: str, body: Project, state: State) -> Project:
    if body.id != project_id:
        raise ApiError(422, "id_mismatch", f"el id del cuerpo ({body.id}) no coincide con la ruta")
    missing = [ref.sha256 for i in body.items for ref in (i.front, i.back) if ref and not _exists(state, ref.sha256)]
    if missing:
        raise ApiError(422, "image_not_found", "imágenes inexistentes en el store", missing)

    def replace(p: Project) -> None:
        p.name, p.items, p.settings = body.name, body.items, body.settings

    return state.mutate(project_id, replace)


@router.post("/projects/{project_id}/duplicate", status_code=201)
def duplicate_project(project_id: str, state: State) -> Project:
    src = state.load(project_id)
    now = utcnow()
    copy = src.model_copy(
        deep=True,
        update={"id": new_id(), "name": f"{src.name} (copia)", "created_at": now, "updated_at": now},
    )
    for item in copy.items:
        item.id = new_id()
    state.repo.save(copy)
    return copy


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, state: State) -> Response:
    with state.lock(project_id):
        state.load(project_id)
        state.repo.delete(project_id)
        shutil.rmtree(state.out_dir / project_id, ignore_errors=True)
    return Response(status_code=204)


def _exists(state: AppState, sha256: str) -> bool:
    try:
        state.store.get_path(sha256)
    except KeyError:
        return False
    return True
