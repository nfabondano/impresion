from proxies.models import ImageRef, Item
from proxies.pricing import COST_PER_CARD, TIERS, cop, describe, quote

REF = ImageRef(sha256="a" * 64, ext="png", width=745, height=1040)


def item(qty: int, *, back: bool = False, oversized: bool = False) -> Item:
    return Item(
        name="x",
        qty=qty,
        front=REF,
        back=REF if back else None,
        card="oversized" if oversized else "mtg",
        oversized=oversized,
    )


def test_only_normal_cards_are_priced():
    q = quote([item(95), item(5, back=True), item(2, oversized=True)])
    assert (q.cards, q.unpriced, q.cost) == (95, 7, 95 * 301)
    assert [(p.key, p.per_card, p.total) for p in q.prices] == [
        ("hermano", 350, 33_250),
        ("amigos", 600, 57_000),
        ("desconocidos", 1_500, 142_500),
    ]
    assert describe(q) == (
        "Precio de 95 cartas normales (7 cartas con dorso u oversized, sin precio): "
        "Hermano $33.250 · Amigos y familiares $57.000 · Desconocidos $142.500 · costo aprox. $28.595"
    )


def test_every_tier_leaves_profit_and_brother_pays_least():
    assert COST_PER_CARD == 301  # papel $147 + tinta ≈ $126, +10 % de desperdicio
    per_card = [t.per_card for t in TIERS]
    assert per_card == sorted(per_card) and per_card[0] > COST_PER_CARD


def test_singular_and_empty():
    assert describe(quote([item(1)])) == (
        "Precio de 1 carta normal: Hermano $350 · Amigos y familiares $600 · Desconocidos $1.500 · costo aprox. $301"
    )
    empty = quote([])
    assert (empty.cards, empty.unpriced, empty.cost, [p.total for p in empty.prices]) == (0, 0, 0, [0, 0, 0])


def test_cop():
    assert [cop(n) for n in (0, 999, 1_000, 1_234_567)] == ["$0", "$999", "$1.000", "$1.234.567"]
