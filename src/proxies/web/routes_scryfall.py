from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from ..scryfall import ScryfallError, image_urls
from .deps import AppState, get_state

router = APIRouter(tags=["scryfall"])
State = Annotated[AppState, Depends(get_state)]
PREVIEW_VERSIONS = ("small", "normal", "large", "png")  # miniatura del selector de arte (la sirve cards.scryfall.io)


class Print(BaseModel):
    """Una impresión de una carta, lo justo para elegirla en la UI."""

    id: str
    name: str
    set: str
    set_name: str
    collector_number: str
    released_at: str | None = None
    lang: str = "en"
    layout: str = "normal"
    oversized: bool = False
    digital: bool = False
    two_faced: bool = False
    image_status: str = ""
    alias: str = ""
    preview: str | None = None  # URL de la imagen en Scryfall (no pasa por el store)


def to_print(card: dict[str, Any]) -> Print:
    faces = card.get("card_faces") or []
    uris = card.get("image_uris") or (faces[0].get("image_uris") if faces else None) or {}
    return Print(
        id=card["id"],
        name=card["name"],
        set=card.get("set", ""),
        set_name=card.get("set_name", ""),
        collector_number=card.get("collector_number", ""),
        released_at=card.get("released_at"),
        lang=card.get("lang", "en"),
        layout=card.get("layout", "normal"),
        oversized=bool(card.get("oversized", False)),
        digital=bool(card.get("digital", False)),
        two_faced=_two_faced(card),
        image_status=card.get("image_status", ""),
        alias=card.get("flavor_name") or card.get("printed_name") or "",
        preview=next((uris[v] for v in PREVIEW_VERSIONS if uris.get(v)), None),
    )


def _two_faced(card: dict[str, Any]) -> bool:
    try:
        return image_urls(card)[1] is not None
    except ScryfallError, KeyError:  # impresión sin imágenes
        return False


@router.get("/scryfall/autocomplete")
def autocomplete(state: State, q: Annotated[str, Query(max_length=200)] = "") -> dict[str, list[str]]:
    """Proxy a Scryfall con User-Agent y rate-limit compartido; menos de 2 caracteres → lista vacía."""
    return {"names": state.scryfall.autocomplete(q)}


@router.get("/scryfall/prints")
def prints(state: State, name: Annotated[str, Query(min_length=1, max_length=200)]) -> dict[str, list[Print]]:
    """Impresiones de una carta por nombre exacto, de la más reciente a la más antigua (arte alternativo)."""
    return {"prints": [to_print(c) for c in state.scryfall.prints(name)]}
