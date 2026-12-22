from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, File, Form, Response, UploadFile
from pydantic import BaseModel, Field, field_validator

from ..importers import REGISTRY, ImportIssue, ImportResult
from ..importers.base import CARD_ERRORS, scryfall_card_to_draft
from ..importers.files import FilesInput, UploadedFile, import_files
from ..models import SHA256_RE, ImageRef, Item, ItemDraft, Project
from ..presets import parse_card
from ..store import NotFoundError
from .deps import ApiError, AppState, get_state

router = APIRouter(tags=["items"])
State = Annotated[AppState, Depends(get_state)]
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


class ImportResponse(BaseModel):
    added: list[Item]
    images: list[ImageRef]
    errors: list[ImportIssue]


class ItemPatch(BaseModel):
    qty: int | None = Field(default=None, ge=1, le=99)
    name: str | None = Field(default=None, min_length=1, max_length=300)
    card: str | None = None
    back: str | None = None  # sha256 de una imagen del store; null quita el dorso propio

    @field_validator("card")
    @classmethod
    def _card_known(cls, v: str | None) -> str | None:
        if v is not None:
            parse_card(v)
        return v

    @field_validator("back")
    @classmethod
    def _sha(cls, v: str | None) -> str | None:
        if v is not None and not SHA256_RE.match(v):
            raise ValueError("back debe ser un sha256")
        return v


class Reorder(BaseModel):
    ids: list[str]


class ArtChoice(BaseModel):
    scryfall_id: str = Field(pattern=r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")


def _apply_import(state: AppState, project_id: str, result: ImportResult) -> ImportResponse:
    added = [Item(**draft.model_dump()) for draft in result.items]
    state.mutate(project_id, lambda p: p.items.extend(added))
    return ImportResponse(added=added, images=result.images, errors=result.errors)


@router.post("/projects/{project_id}/import/files")
def import_files_route(
    project_id: str,
    state: State,
    files: Annotated[list[UploadFile], File(description="imágenes y cards.txt; filename puede traer ruta relativa")],
    role: Annotated[Literal["front", "back", "auto"], Form()] = "auto",
    card: Annotated[str, Form()] = "mtg",
) -> ImportResponse:
    state.load(project_id)
    uploaded: list[UploadedFile] = []
    for f in files:
        data = f.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise ApiError(413, "file_too_large", f"{f.filename}: más de {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
        uploaded.append(UploadedFile(name=f.filename or "sin-nombre", data=data))
    result = import_files(FilesInput(files=uploaded, role=role, card=card), state.import_context())
    return _apply_import(state, project_id, result)


@router.post("/projects/{project_id}/import/{importer}")
def import_json_route(
    project_id: str, importer: str, body: Annotated[dict[str, Any], Body()], state: State
) -> ImportResponse:
    spec = REGISTRY.get(importer)
    if spec is None or importer == "files":
        raise ApiError(
            404, "importer_not_found", f"importador desconocido: {importer}", sorted(set(REGISTRY) - {"files"})
        )
    state.load(project_id)
    data = spec.input_model.model_validate(body)
    return _apply_import(state, project_id, spec.run(data, state.import_context()))


@router.patch("/projects/{project_id}/items/{item_id}")
def patch_item(project_id: str, item_id: str, body: ItemPatch, state: State) -> Item:
    back_ref = None
    if "back" in body.model_fields_set and body.back is not None:
        try:
            back_ref = state.store.ref(body.back)
        except NotFoundError as e:
            raise ApiError(422, "image_not_found", str(e)) from e
    updated: list[Item] = []

    def apply(p: Project) -> None:
        item = _find(p, item_id)
        for name in body.model_fields_set - {"back"}:
            value = getattr(body, name)
            if value is None:
                raise ApiError(422, "validation_error", f"{name} no admite null")
            setattr(item, name, value)
        if "back" in body.model_fields_set:
            item.back = back_ref
        updated.append(item)

    state.mutate(project_id, apply)
    return updated[0]


@router.post("/projects/{project_id}/items/{item_id}/art")
def set_item_art(project_id: str, item_id: str, body: ArtChoice, state: State) -> Item:
    """Cambia la impresión de una carta (arte alternativo): baja las imágenes nuevas y conserva la cantidad.

    El nombre pasa a ser el de la carta de Scryfall; el tamaño solo cambia si cambia `oversized`.
    """
    item = _find(state.load(project_id), item_id)
    try:
        card = state.scryfall.card(body.scryfall_id)
        draft = scryfall_card_to_draft(card, state.import_context(), item.qty)
    except CARD_ERRORS as e:
        raise ApiError(502, "upstream_error", f"Scryfall: {e}") from e
    updated: list[Item] = []

    def apply(p: Project) -> None:
        current = _find(p, item_id)
        adopt(current, draft)
        updated.append(current)

    state.mutate(project_id, apply)
    return updated[0]


def adopt(item: Item, draft: ItemDraft) -> None:
    """Poner otra edición sin perder cantidad, papel, posición ni categorías."""
    if item.oversized != draft.oversized:
        item.card = draft.card
    kept = {k: v for k, v in item.source.items() if k in ("categories", "section", "label", "owned")}
    item.front, item.back, item.trim, item.fit = draft.front, draft.back, False, "fill"
    item.name, item.oversized, item.source = draft.name, draft.oversized, draft.source | kept


@router.delete("/projects/{project_id}/items/{item_id}", status_code=204)
def delete_item(project_id: str, item_id: str, state: State) -> Response:
    state.mutate(project_id, lambda p: p.items.remove(_find(p, item_id)))
    return Response(status_code=204)


@router.delete("/projects/{project_id}/items", status_code=204)
def clear_items(project_id: str, state: State) -> Response:
    state.mutate(project_id, lambda p: p.items.clear())
    return Response(status_code=204)


@router.post("/projects/{project_id}/items/reorder", status_code=204)
def reorder_items(project_id: str, body: Reorder, state: State) -> Response:
    def apply(p: Project) -> None:
        by_id = {i.id: i for i in p.items}
        if sorted(body.ids) != sorted(by_id) or len(set(body.ids)) != len(body.ids):
            raise ApiError(422, "invalid_order", "ids debe ser una permutación exacta de los items del proyecto")
        p.items = [by_id[i] for i in body.ids]

    state.mutate(project_id, apply)
    return Response(status_code=204)


def _find(project: Project, item_id: str) -> Item:
    for item in project.items:
        if item.id == item_id:
            return item
    raise ApiError(404, "item_not_found", f"item no encontrado: {item_id}")
