import pytest
from conftest import FakeResponse, png_for

from proxies.importers import InvalidInputError, UpstreamError
from proxies.importers import image_url as mod
from proxies.importers.image_url import UrlInput, candidate_urls, import_url

CATGEIST = "Mischievous Catgeist // Catlike Curiosity"


def card_id(scryfall_fake, name=CATGEIST):
    return scryfall_fake.by_name(name)["id"]


def test_edhrec_url_resolves_scryfall_card(ctx, http, scryfall_fake):
    cid = card_id(scryfall_fake)
    url = f"https://card-images.edhrec.com/large/back/{cid[0]}/{cid[1]}/{cid}.jpg"
    r = import_url(UrlInput(url=url), ctx)
    (item,) = r.items
    assert (item.name, item.back is not None, item.source["dropped_url"]) == (CATGEIST, True, url)
    assert http.urls("GET", "api.scryfall.com/cards/") == [f"https://api.scryfall.com/cards/{cid}"]


def test_scryfall_url_oversized_plane(ctx, scryfall_fake):
    url = scryfall_fake.by_name("Agyrem")["image_uris"]["large"]
    (item,) = import_url(UrlInput(url=url), ctx).items
    assert (item.name, item.oversized, item.card) == ("Agyrem", True, "oversized")


def test_href_with_img_src_in_html(ctx, http, scryfall_fake):
    src = scryfall_fake.by_name("Gaea's Gift")["image_uris"]["png"].replace("?", "&amp;x=1&amp;?")
    html = f'<a href="https://edhrec.com/cards/gaeas-gift"><img class="c" alt="x" src="{src}"></a>'
    http.route("GET", r"edhrec\.com/cards/", FakeResponse(content=b"<html>", headers={"Content-Type": "text/html"}))
    (item,) = import_url(UrlInput(url="https://edhrec.com/cards/gaeas-gift", html=html), ctx).items
    assert item.name == "Gaea's Gift"


def test_generic_image_download(ctx, http):
    http.route("GET", r"example\.test/arte/", FakeResponse(content=png_for("x"), headers={"Content-Type": "image/png"}))
    r = import_url(UrlInput(url="https://example.test/arte/Mi%20Carta.png?w=1", card="euro"), ctx)
    (item,) = r.items
    assert (item.name, item.card, item.back, item.oversized) == ("Mi Carta", "euro", None, False)
    assert item.source == {"type": "url", "url": "https://example.test/arte/Mi%20Carta.png?w=1"}
    assert item.front.source_url == item.source["url"]


def test_page_url_falls_back_to_img_src(ctx, http):
    http.route("GET", r"example\.test/pagina", FakeResponse(content=b"<html>", headers={"Content-Type": "text/html"}))
    http.route("GET", r"img\.test/a\.jpg", FakeResponse(content=png_for("y"), headers={"Content-Type": "image/jpeg"}))
    html = "<img src='https://img.test/a.jpg'>"
    (item,) = import_url(UrlInput(url="https://example.test/pagina", html=html), ctx).items
    assert item.name == "a"


def test_not_an_image(ctx, http):
    http.route("GET", r"example\.test/", FakeResponse(content=b"<html>", headers={"Content-Type": "text/html"}))
    with pytest.raises(InvalidInputError, match="no es una imagen"):
        import_url(UrlInput(url="https://example.test/p"), ctx)
    http.route("GET", r"example\.test/fake\.png", FakeResponse(content=b"nope", headers={"Content-Type": "image/png"}))
    with pytest.raises(InvalidInputError, match="no es una imagen válida"):
        import_url(UrlInput(url="https://example.test/fake.png"), ctx)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "https://", "ruta/relativa.png"])
def test_rejects_non_http_urls(url):
    with pytest.raises(InvalidInputError, match="solo http/https"):
        candidate_urls(UrlInput(url=url))


def test_too_big(ctx, http, monkeypatch):
    monkeypatch.setattr(mod, "MAX_BYTES", 10)
    http.route("GET", r"example\.test/", FakeResponse(content=png_for("z"), headers={"Content-Type": "image/png"}))
    with pytest.raises(InvalidInputError, match="más de"):
        import_url(UrlInput(url="https://example.test/big.png"), ctx)


def test_upstream_failures(ctx, http, scryfall_fake):
    http.route("GET", r"example\.test/404", FakeResponse(404))
    with pytest.raises(UpstreamError, match="HTTP 404"):
        import_url(UrlInput(url="https://example.test/404.png"), ctx)
    with pytest.raises(UpstreamError, match="no se pudo descargar"):
        import_url(UrlInput(url="https://sin-ruta.test/a.png"), ctx)
    missing = "0" * 8 + "-0000-0000-0000-" + "0" * 12
    with pytest.raises(UpstreamError, match="no encontrada"):
        import_url(UrlInput(url=f"https://cards.scryfall.io/png/front/0/0/{missing}.png"), ctx)


def test_card_validated():
    with pytest.raises(ValueError, match="tamaño de carta desconocido"):
        UrlInput(url="https://x.test/a.png", card="gigante")
