"""Precios por carta normal (una cara, sin oversized) para hermano, amigos y familiares y desconocidos. Sin E/S.

Costo estimado por carta: papel Glossy 240 g (9 cartas por hoja A4) + tinta según el rendimiento que publica Epson
para la L8180, más desperdicio. Las cartas con dorso propio (DFC) y las oversized aún no tienen precio: se cuentan
aparte. Fuentes y cuentas en docs/compras-medellin.md.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from .models import Item

# Glossy 240 g una cara (Becolor): $19.900 el paquete de 15 hojas A4 (Panamericana, 2026-09-29).
PAPER_PER_CARD = 19_900 / 15 / 9
# 5 botellas dye T555 a $149.900 (Epson Colombia, 2026-09-15; en glossy no se usa el negro pigmento T554) rinden
# "hasta 2.300 fotos 4x6" (epson.com.co, L8180). Una carta con sangrado (66x91 mm) cubre 60,06 de los 154,8 cm²
# de una foto 4x6.
INK_PER_CARD = 5 * 149_900 / 2_300 * (6.6 * 9.1) / (10.16 * 15.24)
WASTE = 1.10  # pruebas, calibración y hojas perdidas
COST_PER_CARD = round((PAPER_PER_CARD + INK_PER_CARD) * WASTE)


@dataclass(frozen=True)
class Tier:
    key: str
    label: str
    per_card: int  # COP


TIERS = (
    Tier("hermano", "Hermano", 350),
    Tier("amigos", "Amigos y familiares", 600),
    Tier("desconocidos", "Desconocidos", 1_500),
)


class TierPrice(BaseModel):
    key: str
    label: str
    per_card: int
    total: int


class Quote(BaseModel):
    cards: int  # cartas normales: las que tienen precio
    unpriced: int  # con dorso propio u oversized
    cost: int  # costo estimado de las cartas normales
    prices: list[TierPrice]


def is_normal(item: Item) -> bool:
    return item.back is None and not item.oversized


def quote(items: list[Item]) -> Quote:
    cards = sum(i.qty for i in items if is_normal(i))
    return Quote(
        cards=cards,
        unpriced=sum(i.qty for i in items if not is_normal(i)),
        cost=cards * COST_PER_CARD,
        prices=[TierPrice(key=t.key, label=t.label, per_card=t.per_card, total=cards * t.per_card) for t in TIERS],
    )


def cop(amount: int) -> str:
    """16100 → '$16.100'."""
    return f"${amount:,}".replace(",", ".")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def describe(q: Quote) -> str:
    """Misma línea que la UI (state.quoteText)."""
    extra = f" ({_plural(q.unpriced, 'carta', 'cartas')} con dorso u oversized, sin precio)" if q.unpriced else ""
    tiers = " · ".join(f"{p.label} {cop(p.total)}" for p in q.prices)
    cards = _plural(q.cards, "carta normal", "cartas normales")
    return f"Precio de {cards}{extra}: {tiers} · costo aprox. {cop(q.cost)}"
