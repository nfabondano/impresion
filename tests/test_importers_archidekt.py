import json

import pytest
from conftest import FIX, FakeResponse

from proxies.importers import InvalidInputError, UpstreamError
from proxies.importers.archidekt import ArchidektInput, deck_entries, import_archidekt, parse_ref


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("1000002", 1000002),
        (" https://archidekt.com/decks/1000002/mazo_de_prueba ", 1000002),
        ("archidekt.com/api/decks/1000001/", 1000001),
        ("https://www.archidekt.com/decks/1000001#maybe", 1000001),
    ],
)
def test_parse_ref(ref, expected):
    assert parse_ref(ref) == expected


@pytest.mark.parametrize("ref", ["", "https://moxfield.com/decks/abc", "deck 12"])
def test_parse_ref_invalid(ref):
    with pytest.raises(InvalidInputError):
        parse_ref(ref)


def load(deck_id: int):
    return json.loads((FIX / f"archidekt_{deck_id}.json").read_text("utf-8"))


def test_maybeboard_excluded_unless_requested():
    deck = load(1000001)
    default = deck_entries(deck, ArchidektInput(ref="1000001"))
    assert (len(default), sum(c["quantity"] for c in default)) == (96, 100)
    assert not any("Maybeboard" in c["categories"] for c in default)
    assert "Commander" in default[0]["categories"]  # categorías premier primero
    with_maybe = deck_entries(deck, ArchidektInput(ref="1000001", include_maybeboard=True))
    assert (len(with_maybe), sum(c["quantity"] for c in with_maybe)) == (112, 116)


def test_sideboard_and_deleted_cards():
    deck = load(1000002)
    deck["categories"].append({"name": "Sideboard", "includedInDeck": False, "isPremier": False})
    deck["cards"][0]["categories"] = ["Sideboard"]
    deck["cards"][1]["deletedAt"] = "2026-01-01T00:00:00Z"
    assert len(deck_entries(deck, ArchidektInput(ref="1"))) == 79
    assert len(deck_entries(deck, ArchidektInput(ref="1", include_sideboard=True))) == 80


def test_import_real_deck(ctx, http):
    r = import_archidekt(ArchidektInput(ref="https://archidekt.com/decks/1000002/mazo"), ctx)
    assert r.errors == []
    assert (len(r.items), sum(i.qty for i in r.items)) == (81, 100)
    assert r.items[0].source["categories"] == ["Commander"]
    assert r.items[0].source["type"] == "archidekt" and r.items[0].source["deck_id"] == 1000002
    assert sum(1 for i in r.items if i.back is not None) == 2  # transform + modal_dfc; los split no tienen dorso
    assert len(http.urls("POST", "collection")) == 2  # 81 ids → lotes de 75


def test_unknown_scryfall_ids_are_errors(ctx):
    r = import_archidekt(ArchidektInput(ref="1000001"), ctx)
    assert r.items == [] and len(r.errors) == 96
    assert r.errors[0].message == "no encontrada en Scryfall" and r.errors[0].ref


def test_quantity_over_99_splits(ctx, http, scryfall_fake):
    scryfall_fake.synthesize_unknown_ids = True
    deck = load(1000002)
    deck["cards"] = [{**deck["cards"][0], "quantity": 150}]
    http.route("GET", r"decks/42/$", FakeResponse(json_data=deck))
    r = import_archidekt(ArchidektInput(ref="42"), ctx)
    assert [i.qty for i in r.items] == [99, 51]


def test_image_error_is_reported(ctx, http):
    http.route("GET", r"cards\.scryfall\.io/", FakeResponse(404))
    deck = load(1000002)
    deck["cards"] = deck["cards"][:2]
    http.route("GET", r"decks/43/$", FakeResponse(json_data=deck))
    r = import_archidekt(ArchidektInput(ref="43"), ctx)
    assert r.items == [] and len(r.errors) == 2 and "HTTP 404" in r.errors[0].message


def test_private_or_missing_deck(ctx, http):
    with pytest.raises(UpstreamError) as exc:
        import_archidekt(ArchidektInput(ref="999"), ctx)
    assert exc.value.status == 404
    http.route("GET", r"decks/500/$", FakeResponse(500))
    with pytest.raises(UpstreamError, match="HTTP 500") as exc:
        import_archidekt(ArchidektInput(ref="500"), ctx)
    assert exc.value.status == 502


def test_network_errors_are_upstream(ctx, http):
    http.routes.clear()
    with pytest.raises(UpstreamError, match="Archidekt"):
        import_archidekt(ArchidektInput(ref="1000002"), ctx)
    http.route("GET", r"decks/1000002/$", FakeResponse(json_data=load(1000002)))
    with pytest.raises(UpstreamError, match="Scryfall"):
        import_archidekt(ArchidektInput(ref="1000002"), ctx)
