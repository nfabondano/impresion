"""Ediciones para elegir a mano y propuestas de imágenes más nítidas, siempre con el mismo orden."""

from typing import Any

from impresion.images.quality import quality
from impresion.importers.catalog import Catalog
from impresion.importers.resolve import names, plain, rank
from proxies.models import Item
from proxies.web.routes_scryfall import to_print

UNNAMED = "Carta sin nombre"


def edition(card: dict[str, Any]) -> dict[str, Any]:
    border = card.get("border_color") == "borderless"
    special = border or card.get("full_art") or card.get("frame_effects")
    style = "Sin borde" if border else "Arte completo" if card.get("full_art") else "Especial" if special else ""
    return to_print(card).model_dump() | dict(
        special=bool(special),
        style=style,
        promo=bool(card.get("promo")),
        highres=card.get("image_status") == "highres_scan",
        rarity=card.get("rarity", ""),
    )


def proposals(catalog: Catalog, items: list[Item], mode: str) -> list[dict[str, Any]]:
    """`same`: la misma edición en alta resolución. `best`: si no la hay, la mejor edición normal en inglés."""
    exact = [i for i in items if i.source.get("set") and i.source.get("collector_number")]
    keys = [{"set": i.source["set"], "collector_number": str(i.source["collector_number"])} for i in exact]
    same: dict[str, dict[str, Any] | None] = (
        dict(zip([i.id for i in exact], catalog.collection(keys), strict=True)) if exact else {}
    )
    named = list(dict.fromkeys(i.name for i in items if i.name != UNNAMED))
    known: dict[str, dict[str, Any]] = {}
    if mode == "best":
        for newest in sorted(catalog.newest(named), key=rank):
            for name in names(newest):
                known.setdefault(name, newest)
    out = []
    for item in items:
        current = quality(item)
        card: dict[str, Any] | None = same.get(item.id)
        if card and (plain(item.name) not in names(card) or card.get("image_status") != "highres_scan"):
            card = None
        if card is None and mode == "best":
            card = known.get(plain(item.name))
        # Scryfall entrega 745 px de ancho: solo se propone si la imagen actual tiene menos.
        gains = min(item.front.width, item.front.height) < 740 or item.source.get("image_status")
        found = card if card and card["id"] != item.source.get("scryfall_id") and gains else None
        out.append(dict(id=item.id, name=item.name, dpi=current["dpi"], card=edition(found) if found else None))
    return out
