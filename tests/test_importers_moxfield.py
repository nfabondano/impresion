"""Moxfield. Fixture `moxfield_mazo_de_prueba_0000001.json`: respuesta real de v3/decks/all recortada a
los tableros y campos que usa el importador (5 cartas del mainboard de las 89 originales).
Los ids de Scryfall son reales pero no están en `scryfall_collection.json`, así que los tests que llegan a
resolver cartas activan `scryfall_fake.synthesize_unknown_ids`.
"""

import json

import pytest
from conftest import FIX, FakeResponse

from proxies.importers import InvalidInputError, UpstreamError
from proxies.importers.moxfield import MoxfieldInput, deck_entries, import_moxfield, parse_ref

DECK = "mazo_de_prueba_0000001"


def load() -> dict:
    return json.loads((FIX / f"moxfield_{DECK}.json").read_text("utf-8"))


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        (DECK, DECK),
        (f" https://moxfield.com/decks/{DECK} ", DECK),
        (f"https://www.moxfield.com/decks/{DECK}/primer", DECK),
        ("mazo-de-prueba-0000002", "mazo-de-prueba-0000002"),
    ],
)
def test_parse_ref(ref, expected):
    assert parse_ref(ref) == expected


@pytest.mark.parametrize("ref", ["", "https://archidekt.com/decks/1000002", "a b", "https://moxfield.com/users/x"])
def test_parse_ref_invalid(ref):
    with pytest.raises(InvalidInputError):
        parse_ref(ref)


def test_boards_selection_and_order():
    deck = load()
    entries = deck_entries(deck, MoxfieldInput(ref=DECK))
    assert [b for b, _ in entries] == ["commanders"] + ["mainboard"] * 5
    assert entries[0][1]["card"]["name"] == "Ureni of the Unwritten"  # comandante primero
    assert sum(e["quantity"] for _, e in entries) == 14

    both = deck_entries(deck, MoxfieldInput(ref=DECK, include_maybeboard=True, include_sideboard=True))
    assert [b for b, _ in both][-3:] == ["sideboard", "maybeboard", "maybeboard"]
    assert sum(e["quantity"] for _, e in both) == 17


def test_tokens_skipped_and_unknown_boards_included():
    deck = load()
    token = {"quantity": 2, "boardType": "tokens", "card": {"scryfall_id": "t" * 36, "name": "Dragon", "layout": "t"}}
    deck["boards"]["tokens"] = {"count": 2, "cards": {"tok": token}}
    deck["boards"]["planes"] = {"count": 1, "cards": {"pl": {**token, "boardType": "planes"}}}
    deck["boards"]["futureBoard"] = {"count": 1, "cards": {"fb": {**token, "boardType": "futureBoard"}}}
    boards = [b for b, _ in deck_entries(deck, MoxfieldInput(ref=DECK))]
    assert "tokens" not in boards
    assert boards[-2:] == ["planes", "futureBoard"]


def test_import_deck(ctx, http, scryfall_fake):
    scryfall_fake.synthesize_unknown_ids = True
    r = import_moxfield(MoxfieldInput(ref=f"https://moxfield.com/decks/{DECK}"), ctx)
    assert r.errors == []
    assert (len(r.items), sum(i.qty for i in r.items)) == (6, 14)
    assert r.items[0].source == {
        "type": "moxfield",
        "deck_id": DECK,
        "board": "commanders",
        "scryfall_id": "f54ecbf1-83df-4486-bd6a-7d1f173b6863",
        "set": "bro",
        "collector_number": "182",
        "layout": "normal",
    }
    assert len(http.urls("POST", "collection")) == 1  # 6 ids → un solo lote


def test_unknown_scryfall_ids_are_errors(ctx):
    r = import_moxfield(MoxfieldInput(ref=DECK), ctx)
    assert r.items == [] and len(r.errors) == 6
    assert r.errors[0].message == "no encontrada en Scryfall" and r.errors[0].ref == "Ureni of the Unwritten"


def test_quantity_over_99_splits(ctx, http, scryfall_fake):
    scryfall_fake.synthesize_unknown_ids = True
    deck = load()
    entry = next(iter(deck["boards"]["mainboard"]["cards"].values()))
    deck["boards"] = {"mainboard": {"count": 150, "cards": {"a": {**entry, "quantity": 150}}}}
    http.route("GET", r"moxfield\.com/v3/decks/all/big$", FakeResponse(json_data=deck))
    r = import_moxfield(MoxfieldInput(ref="big"), ctx)
    assert [i.qty for i in r.items] == [99, 51]


def test_image_error_is_reported(ctx, http, scryfall_fake):
    scryfall_fake.synthesize_unknown_ids = True
    http.route("GET", r"cards\.scryfall\.io/", FakeResponse(404))
    r = import_moxfield(MoxfieldInput(ref=DECK), ctx)
    assert r.items == [] and len(r.errors) == 6 and "HTTP 404" in r.errors[0].message


def test_blocked_and_missing_deck(ctx, http):
    with pytest.raises(UpstreamError) as exc:
        import_moxfield(MoxfieldInput(ref="noSuchDeck"), ctx)
    assert exc.value.status == 404

    http.route("GET", r"moxfield\.com/v3/decks/all/blocked$", FakeResponse(403))
    with pytest.raises(UpstreamError, match="403") as exc:
        import_moxfield(MoxfieldInput(ref="blocked"), ctx)
    assert exc.value.status == 502 and "pestaña Texto" in str(exc.value)

    http.route("GET", r"moxfield\.com/v3/decks/all/boom$", FakeResponse(500))
    with pytest.raises(UpstreamError, match="HTTP 500"):
        import_moxfield(MoxfieldInput(ref="boom"), ctx)


def test_network_error_is_upstream(ctx, http):
    http.routes.clear()
    with pytest.raises(UpstreamError, match="Moxfield"):
        import_moxfield(MoxfieldInput(ref=DECK), ctx)


def test_user_agent_is_not_default(ctx, http, scryfall_fake):
    scryfall_fake.synthesize_unknown_ids = True
    import_moxfield(MoxfieldInput(ref=DECK), ctx)
    deck_call = next(kw for m, u, kw in http.calls if "moxfield" in u)
    assert deck_call["headers"]["User-Agent"].startswith("proxies-pdf/")
