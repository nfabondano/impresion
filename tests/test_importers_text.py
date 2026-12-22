import pytest
from conftest import FakeResponse

from proxies.importers import REGISTRY, ImportContext, UpstreamError, register
from proxies.importers.text import TextInput, import_text

TEXT = """// Commander
Commander
1 Mischievous Catgeist
2x Agyrem
1 Fable of the Mirror-Breaker (NEO) 141
4 Carta Inexistente
Lightning Bolt
0 Agyrem
1 ./local.png
4x
SIDEBOARD:
Creatures (20)
1 Gaea's Gift (BRO) 182 *F*
"""


def test_registry_has_all_importers():
    assert set(REGISTRY) == {"text", "archidekt", "moxfield", "mpcfill", "url", "files"}
    assert REGISTRY["text"].input_model is TextInput
    with pytest.raises(RuntimeError, match="duplicado"):
        register("text", TextInput)(import_text)


def test_import_text_resolves_and_reports_per_line(ctx: ImportContext, http):
    r = import_text(TextInput(text=TEXT), ctx)
    by_name = {i.name: i for i in r.items}
    assert list(by_name) == [
        "Mischievous Catgeist // Catlike Curiosity",
        "Agyrem",
        "Fable of the Mirror-Breaker // Reflection of Kiki-Jiki",
        "Gaea's Gift",
    ]
    dfc = by_name["Mischievous Catgeist // Catlike Curiosity"]
    assert dfc.back is not None and dfc.back.sha256 != dfc.front.sha256
    assert (dfc.card, dfc.oversized, dfc.source["type"], dfc.source["line"]) == ("mtg", False, "scryfall", 3)
    plane = by_name["Agyrem"]
    assert (plane.qty, plane.card, plane.oversized, plane.back) == (2, "oversized", True, None)
    assert by_name["Gaea's Gift"].back is None
    assert [(e.line, e.message.split(":")[0]) for e in r.errors] == [
        (6, "no encontrada en Scryfall"),
        (7, "falta la cantidad"),
        (8, "cantidad fuera de rango (1–99)"),
        (9, "rutas locales no se admiten en texto; usa Archivos"),
        (10, "línea no reconocida"),
    ]
    assert len(http.urls("POST", "collection")) == 1
    # imágenes en el store, con su URL de origen
    assert ctx.store.get_path(dfc.front.sha256).exists()
    assert dfc.front.source_url.startswith("https://cards.scryfall.io/png/front/")


def test_empty_text_makes_no_requests(ctx, http):
    r = import_text(TextInput(text="// nada\n\nDeck\n"), ctx)
    assert (r.items, r.errors, http.calls) == ([], [], [])


def test_image_failure_is_a_line_error(ctx, http, scryfall_fake):
    bad = scryfall_fake.by_name("Agyrem")["image_uris"]["png"].split("?")[0]
    http.route("GET", bad.replace(".", r"\."), FakeResponse(503))
    r = import_text(TextInput(text="1 Agyrem\n1 Gaea's Gift\n"), ctx)
    assert [i.name for i in r.items] == ["Gaea's Gift"]
    assert r.errors[0].line == 1 and "HTTP 503" in r.errors[0].message


def test_scryfall_down_is_upstream_error(ctx, http):
    http.route("POST", "collection", FakeResponse(500, content=b"boom"))
    with pytest.raises(UpstreamError, match="HTTP 500"):
        import_text(TextInput(text="1 Agyrem"), ctx)


def test_reimport_reuses_stored_images(ctx, http):
    text = "1 Agyrem\n1 Mischievous Catgeist\n"
    first = import_text(TextInput(text=text), ctx)
    downloads = len(http.urls("GET", r"cards\.scryfall\.io/"))
    assert downloads == 3  # Agyrem + las dos caras de Catgeist
    second = import_text(TextInput(text=text), ctx)
    assert len(http.urls("GET", r"cards\.scryfall\.io/")) == downloads
    assert [(i.front, i.back) for i in second.items] == [(i.front, i.back) for i in first.items]
