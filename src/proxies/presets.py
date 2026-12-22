"""Tamaños de carta y de página. Todo en milímetros."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class CardSize:
    name: str
    width_mm: float
    height_mm: float
    corner_mm: float = 3.0
    note: str = ""

    @property
    def is_oversized(self) -> bool:
        return self.name == "oversized"


@dataclass(frozen=True)
class PageSize:
    name: str
    width_mm: float
    height_mm: float
    margin_mm: float = 5.0  # margen no imprimible asumido (L8180: 3 mm; 5 da holgura)


CARD_PRESETS: dict[str, CardSize] = {
    c.name: c
    for c in [
        CardSize("mtg", 63.0, 88.0, 2.5, "MTG / MPC 'Standard' (Scryfall PNG 745x1040 = 300 DPI)"),
        CardSize("mtg-traditional", 63.5, 88.9, 3.0, "2.5 x 3.5 in exactos / poker"),
        CardSize("oversized", 88.9, 127.0, 3.0, "Planechase, Archenemy, Commander oversized (3.5 x 5 in)"),
        CardSize("poker", 63.5, 88.9, 3.0, "Standard Card Game 63.5x88"),
        CardSize("bridge", 57.0, 89.0, 3.0, "Standard American 57x89"),
        CardSize("std-usa", 56.0, 87.0, 3.0, "Standard USA"),
        CardSize("euro", 59.0, 92.0, 3.0, "Standard European"),
        CardSize("mini-usa", 41.0, 63.0, 2.0, "Mini American"),
        CardSize("mini-euro", 44.0, 68.0, 2.0, "Mini European"),
        CardSize("tarot", 70.0, 120.0, 3.0, "Tarot / 'WOTR'"),
        CardSize("square-70", 70.0, 70.0, 3.0, "Cuadrada 70"),
        CardSize("square-80", 80.0, 80.0, 3.0, "Cuadrada 80"),
        CardSize("dixit", 80.0, 120.0, 3.0, "Dixit"),
        CardSize("magnum", 65.0, 100.0, 3.0, "7 Wonders"),
        CardSize("xl", 88.0, 125.0, 3.0, "Extra Large 88x125"),
    ]
}

PAGE_PRESETS: dict[str, PageSize] = {
    p.name: p
    for p in [
        PageSize("carta", 215.9, 279.4),
        PageSize("a4", 210.0, 297.0),
        PageSize("oficio", 215.9, 355.6),
        PageSize("a3", 297.0, 420.0),
        PageSize("a3plus", 329.0, 483.0),
    ]
}

_CUSTOM = re.compile(r"^(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)(?:r(\d+(?:\.\d+)?))?$", re.I)


def parse_card(spec: str) -> CardSize:
    """'mtg' | 'euro' | '59x92' | '59x92r3'."""
    key = spec.strip().lower()
    if key in CARD_PRESETS:
        return CARD_PRESETS[key]
    m = _CUSTOM.match(key)
    if not m:
        raise ValueError(f"tamaño de carta desconocido: {spec!r} (usa `proxies presets` o WxH[rR])")
    w, h, r = float(m.group(1)), float(m.group(2)), float(m.group(3) or 3.0)
    return CardSize(f"custom-{w:g}x{h:g}", w, h, r, "personalizado")


def parse_page(spec: str, margin_mm: float | None = None) -> PageSize:
    key = spec.strip().lower()
    if key in PAGE_PRESETS:
        page = PAGE_PRESETS[key]
    else:
        m = _CUSTOM.match(key)
        if not m:
            raise ValueError(f"tamaño de página desconocido: {spec!r}")
        page = PageSize(f"custom-{key}", float(m.group(1)), float(m.group(2)))
    if margin_mm is not None:
        page = replace(page, margin_mm=margin_mm)
    return page


def describe_presets() -> str:
    lines = ["Cartas (mm, radio esquina):"]
    for c in CARD_PRESETS.values():
        lines.append(f"  {c.name:16s} {c.width_mm:6.1f} x {c.height_mm:6.1f}  r{c.corner_mm:g}  {c.note}")
    lines.append("  WxH[rR]          personalizado, ej. 59x92r3")
    lines.append("Páginas (mm):")
    for p in PAGE_PRESETS.values():
        lines.append(f"  {p.name:8s} {p.width_mm:6.1f} x {p.height_mm:6.1f}  margen {p.margin_mm:g}")
    return "\n".join(lines)
