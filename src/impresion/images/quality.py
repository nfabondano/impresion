"""Nitidez, recorte y sangrado de cada carta a su tamaño final. Solo usa medidas: no abre las imágenes."""

from typing import Any

from proxies.models import Item
from proxies.presets import parse_card

SHARP, FAIR = 300, 250
PRINT_BLEED = 0.735  # proporción de los archivos MPC de 69,35 × 94,35 mm


def quality(item: Item) -> dict[str, Any]:
    size = parse_card("oversized" if item.oversized else item.card)
    w, h = size.width_mm, size.height_mm
    px, py = float(item.front.width), float(item.front.height)
    if (px > py) != (w > h):
        px, py = py, px
    ratio = px / py
    bleeding = (
        min(w, h) < 78 and abs(ratio - PRINT_BLEED) < 0.006 and item.source.get("type") not in ("scryfall", "deck")
    )
    if item.trim:
        px, py = px * w / (w + 6.35), py * h / (h + 6.35)
    dpi = min(px * 25.4 / w, py * 25.4 / h)
    if item.fit == "whole":
        dpi = max(px * 25.4 / w, py * 25.4 / h)
    lost = 1 - min(px / py, w / h) / max(px / py, w / h)
    # Una carta de Scryfall mide 745 px para 63 mm: 299,6 ppp. Se redondea para no llamarla «justa» por medio punto.
    level = "nitida" if round(dpi) >= SHARP else "justa" if dpi >= FAIR else "baja"
    return dict(
        dpi=round(dpi),
        level=level,
        cut=0 if item.fit == "whole" else round(lost * 100, 1),
        bleeding=bleeding and not item.trim,
        px=[item.front.width, item.front.height],
    )
