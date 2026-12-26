"""Rutas para escribir cartas y tableros, y para partir láminas grandes."""

import base64
import io
from typing import Annotated, Any

from fastapi import APIRouter, Body, File, Form, UploadFile

from impresion.domain.design import SHEET, Design
from impresion.domain.studio import setup
from impresion.importers.written import append, dress, pasted
from impresion.layout.compose import picture
from impresion.layout.split import area, split
from impresion.storage.archive import Archive
from proxies.models import Item, Paper, Project
from proxies.presets import parse_card
from proxies.web.deps import AppState


def page(db: Archive, paper: Paper) -> tuple[int, int]:
    return area(setup(db, "plain" if paper == "plain" else "glossy").profile())


def full(db: Archive, paper: Paper) -> str:
    """Tamaño de una pieza que ocupa toda la hoja de ese papel."""
    return "{}x{}".format(*page(db, paper))


def encoded(image: Any, **options: Any) -> str:
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=88, **options)
    return base64.b64encode(buf.getvalue()).decode()


def games(db: Archive, state: AppState) -> APIRouter:
    router = APIRouter()

    def resolve(card: str, paper: Paper) -> str:
        card = full(db, paper) if card == SHEET else card
        parse_card(card)
        return card

    @router.post("/designs/preview")
    def preview(
        design: Annotated[Design, Body()],
        card: Annotated[str, Body(max_length=40)] = "mtg",
        paper: Annotated[Paper, Body()] = "glossy",
    ) -> dict[str, Any]:
        """Cómo queda, sin guardar nada."""
        size = resolve(card, paper)
        image, body = picture(design, size, 110 if card == SHEET else 200)
        return dict(image=encoded(image), size=body, card=size)

    @router.post("/projects/{pid}/designs")
    def write(
        pid: str,
        design: Annotated[Design, Body()],
        back: Annotated[Design | None, Body()] = None,
        card: Annotated[str, Body(max_length=40)] = "mtg",
        paper: Annotated[Paper, Body()] = "glossy",
        qty: Annotated[int, Body(ge=1, le=99)] = 1,
        item: Annotated[str | None, Body()] = None,
    ) -> Project:
        """Añadir una carta escrita, o rehacer la que se indica."""
        old = next((i for i in state.load(pid).items if i.id == item), None)
        if item and not old:
            raise ValueError("Esa carta ya no está en el proyecto.")
        size = resolve(card, old.paper if old else paper)
        moved = dict(target=None, back_target=None) if old and old.card != size else {}
        made = dress(state.store, old, design, back, size, qty=qty, **(moved if old else {"paper": paper}))

        def apply(project: Project) -> None:
            if not old:
                return append(project, [made])
            at = next((n for n, i in enumerate(project.items) if i.id == item), None)
            if at is None:
                raise ValueError("Esa carta ya no está en el proyecto.")
            project.items[at] = made

        return state.mutate(pid, apply)

    @router.post("/projects/{pid}/split")
    def cut(
        pid: str,
        file: Annotated[UploadFile, File()],
        sheets: Annotated[int, Form(ge=0, le=12)] = 2,
        overlap: Annotated[float, Form(ge=0, le=40)] = 10,
        credit: Annotated[str, Form(max_length=120)] = "",
        name: Annotated[str, Form(max_length=200)] = "",
        paper: Annotated[Paper, Form()] = "glossy",
        look: Annotated[bool, Form()] = False,
    ) -> dict[str, Any]:
        """Partir la primera página de un PDF, o una imagen. Con `look` solo muestra por dónde se corta."""
        state.load(pid)
        data = file.file.read(200_000_001)
        if len(data) > 200_000_000:
            raise ValueError("Cada archivo puede pesar hasta 200 MB.")
        result = split(data, page(db, paper), sheets, overlap, credit)
        info: dict[str, Any] = dict(
            sheets=len(result.boxes),
            scale=round(result.scale * 100, 1),
            size=[round(v) for v in result.size],
            piece=result.piece,
            boxes=[
                [
                    round(100 * v / side, 3)
                    for v, side in zip(box, (result.sheet.width, result.sheet.height) * 2, strict=True)
                ]
                for box in result.boxes
            ],
        )
        if look:
            result.sheet.thumbnail((900, 900))
            return info | dict(image=encoded(result.sheet))
        title = name.strip() or (file.filename or "Tablero").replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
        items: list[Item] = pasted(state.store, result, title, paper)
        project = state.mutate(pid, lambda p: append(p, items))
        return info | dict(project=project, added=[i.id for i in items])

    return router
