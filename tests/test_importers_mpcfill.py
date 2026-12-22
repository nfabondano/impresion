"""MPC Autofill. `mpcfill_order.xml` es el `desktop-tool/tests/test_order.xml` del repositorio
chilli-axe/mpc-autofill (master), sin tocar: 10 slots, 2 frentes y un `<cardback>` común.
Las descargas de Drive van por la sesión falsa; los ids son los reales del fixture.
"""

import pytest
from conftest import FIX, FakeResponse, png_for

from proxies.importers import InvalidInputError
from proxies.importers.mpcfill import (
    DRIVE_URL,
    CardEntry,
    MpcfillInput,
    Order,
    import_mpcfill,
    parse_order,
    slot_groups,
)

ORDER = (FIX / "mpcfill_order.xml").read_text("utf-8")
ISLAND = "18a7465f51ba2d234fb668625ea2fd532"
RITE = "170d4b65c84cd1e8a1620a2a282ed5184"
CARDBACK = "13123e9215ecb629e062957ac0c84607e"


@pytest.fixture
def drive(http):
    """Drive sirve un PNG distinto por id; devuelve la lista de ids pedidos."""
    http.route("GET", r"drive\.usercontent\.google\.com/download", _image)
    return lambda: [u.split("id=")[1].split("&")[0] for u in http.urls("GET", "drive.usercontent")]


def _image(url, match, **kw):
    return FakeResponse(content=png_for(url), headers={"Content-Type": "image/png"})


def test_parse_real_order():
    order = parse_order(ORDER)
    assert order.quantity == 10 and order.cardback == CARDBACK
    assert [(c.name, c.drive_id, c.slots) for c in order.fronts] == [
        ("Island (Unsanctioned)", ISLAND, (0, 1, 2, 3, 4, 5, 6, 7, 8)),  # el XML los trae desordenados
        ("Rite of Flame", RITE, (9,)),
    ]
    assert order.backs == [] and order.fronts[0].query == "island"


@pytest.mark.parametrize(
    ("xml", "message"),
    [
        ("<order>", "XML no válido"),
        ("<deck><fronts/></deck>", "se esperaba <order>"),
        ("<order><details/></order>", "no tiene cartas"),
        ("<order><fronts><card><slots>0</slots></card></fronts></order>", "sin <id>"),
        ("<order><fronts><card><id>a</id><slots>x</slots></card></fronts></order>", "no numéricos"),
        ("<order><fronts><card><id>a</id><slots>99999</slots></card></fronts></order>", "fuera de rango"),
    ],
)
def test_invalid_xml(xml, message):
    with pytest.raises(InvalidInputError, match=message):
        parse_order(xml)


def test_slot_groups_uses_cardback_for_missing_backs():
    order = parse_order(ORDER)
    groups = slot_groups(order)
    assert [(g.front.name, g.slots) for g in groups] == [
        ("Island (Unsanctioned)", (0, 1, 2, 3, 4, 5, 6, 7, 8)),
        ("Rite of Flame", (9,)),
    ]
    assert {g.back.drive_id for g in groups if g.back} == {CARDBACK}


def test_slot_groups_split_by_back():
    """El mismo frente con dorsos distintos son items distintos."""
    order = Order(
        quantity=3,
        fronts=[CardEntry("front", (0, 1, 2), "Carta")],
        backs=[CardEntry("otro-dorso", (1,), "Otro")],
        cardback="comun",
    )
    groups = slot_groups(order)
    assert [(g.back.drive_id if g.back else None, g.slots) for g in groups] == [("comun", (0, 2)), ("otro-dorso", (1,))]


def test_import_downloads_each_image_once(ctx, drive):
    r = import_mpcfill(MpcfillInput(xml=ORDER), ctx)
    assert r.errors == []
    assert [(i.name, i.qty) for i in r.items] == [("Island (Unsanctioned)", 9), ("Rite of Flame", 1)]
    assert all(i.back and i.back.sha256 == r.items[0].back.sha256 for i in r.items)  # mismo dorso común
    assert r.items[0].source == {
        "type": "mpcfill",
        "drive_id": ISLAND,
        "query": "island",
        "slots": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    }
    assert sorted(drive()) == sorted([ISLAND, CARDBACK, RITE])  # el dorso no se baja dos veces

    import_mpcfill(MpcfillInput(xml=ORDER), ctx)  # segunda importación: todo sale del store
    assert len(drive()) == 3


def test_import_card_size_and_missing_image(ctx, http, drive):
    http.route("GET", rf"id={ISLAND}", FakeResponse(content=b"<html>", headers={"Content-Type": "text/html"}))
    r = import_mpcfill(MpcfillInput(xml=ORDER, card="euro"), ctx)
    assert [(i.name, i.card) for i in r.items] == [("Rite of Flame", "euro")]
    assert len(r.errors) == 1 and r.errors[0].ref == "Island (Unsanctioned)"
    assert "aviso de antivirus" in r.errors[0].message


def test_import_reports_missing_back_but_keeps_card(ctx, http, drive):
    http.route("GET", rf"id={CARDBACK}", FakeResponse(404))
    r = import_mpcfill(MpcfillInput(xml=ORDER), ctx)
    assert len(r.items) == 2 and all(i.back is None for i in r.items)
    assert len(r.errors) == 2 and r.errors[0].message.startswith("sin dorso:")


def test_local_file_source_is_rejected(ctx, drive):
    xml = f"""<order><fronts>
      <card><id>/home/u/carta.png</id><sourceType>Local File</sourceType><slots>0</slots><name>carta.png</name></card>
      <card><id>{RITE}</id><slots>1</slots><name>Rite of Flame.png</name></card>
    </fronts></order>"""
    r = import_mpcfill(MpcfillInput(xml=xml), ctx)
    assert [i.name for i in r.items] == ["Rite of Flame"]
    assert r.errors[0].ref == "carta" and "local file" in r.errors[0].message
    assert drive() == [DRIVE_URL.format(id=RITE).split("id=")[1].split("&")[0]]


def test_quantity_over_99_splits(ctx, drive):
    slots = ",".join(str(i) for i in range(150))
    xml = f"<order><fronts><card><id>{RITE}</id><slots>{slots}</slots><name>Rite.png</name></card></fronts></order>"
    r = import_mpcfill(MpcfillInput(xml=xml), ctx)
    assert [i.qty for i in r.items] == [99, 51]


def test_cards_without_slots_or_unknown_tags_are_ignored():
    """`<slots>` vacío (carta sin asignar) y elementos que no son `<card>` no rompen el parseo."""
    xml = f"""<order><fronts>
      <comment>nota del usuario</comment>
      <card><id>{RITE}</id><slots></slots><name>Sin slots.png</name></card>
      <card><id>{ISLAND}</id><slots>0</slots><name>Island.png</name></card>
    </fronts></order>"""
    order = parse_order(xml)
    assert [(c.name, c.slots) for c in order.fronts] == [("Sin slots", ()), ("Island", (0,))]
    assert [g.front.name for g in slot_groups(order)] == ["Island"]
