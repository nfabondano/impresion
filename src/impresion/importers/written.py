"""Convertir cartas escritas y tableros partidos en cartas del proyecto. El texto se guarda para volver a editarlo."""

import io
from collections.abc import Callable
from typing import Any

from impresion.domain.design import SHEET, Design, Written, read_toml
from impresion.layout.compose import DPI, picture
from impresion.layout.split import Split
from proxies.models import ImageRef, Item, Paper, Project
from proxies.store import ImageStore

OWN = ("design", "split")  # hechas aquí: no se buscan en catálogos


def draw(store: ImageStore, design: Design, card: str) -> ImageRef:
    buf = io.BytesIO()
    picture(design, card)[0].save(buf, "PNG", dpi=(DPI, DPI))
    return store.put(buf.getvalue())


def dress(store: ImageStore, item: Item | None, front: Design, back: Design | None, card: str, **fields: Any) -> Item:
    """Crear la carta o rehacer una que ya existe. Conserva su sitio, su papel y sus categorías."""
    old = item.source if item else {}
    values: dict[str, Any] = dict(
        name=front.title.strip() or "Carta escrita",
        front=draw(store, front, card),
        back=draw(store, back, card) if back else None,
        card=card,
        oversized=False,
        fit="fill",
        trim=False,
        source={
            "type": "design",
            "design": front.model_dump(),
            "back": back.model_dump() if back else None,
            **({"categories": old["categories"]} if old.get("categories") else {}),
        },
    )
    return item.model_copy(update=values | fields) if item else Item(**values | fields)


def read_deck(
    store: ImageStore, text: str, sheet: str, paper: Paper, progress: Callable[[int, int], None]
) -> tuple[str, list[Item]]:
    title, cards = read_toml(text)
    items = []
    for n, card in enumerate(cards):
        progress(n, len(cards))
        items.append(make(store, card, sheet, paper))
    return title, items


def make(store: ImageStore, card: Written, sheet: str, paper: Paper) -> Item:
    size = sheet if card.card == SHEET else card.card
    item = dress(store, None, card.front, card.back, size, paper=paper, qty=card.qty, name=card.name)
    item.source["categories"] = [card.deck]
    return item


def pasted(store: ImageStore, result: Split, name: str, paper: Paper) -> list[Item]:
    """Una carta por hoja, en orden de lectura."""
    images = result.pieces()
    width, height = result.piece
    total = len(images)
    return [
        Item(
            name=f"{name} · {n} de {total}" if total > 1 else name,
            front=store.put(data),
            card=f"{width:g}x{height:g}",
            paper=paper,
            source={"type": "split", "categories": [name], "scale": round(result.scale, 3)},
        )
        for n, data in enumerate(images, 1)
    ]


def append(project: Project, items: list[Item]) -> None:
    """Añadir al proyecto. Un dorso escrito solo se usa a dos caras: no ocupa otra casilla."""
    if any(i.back for i in items) and not any(i.back for i in project.items):
        project.settings = project.settings.model_copy(update={"back_mode": "front"})
    project.items.extend(items)
