import pytest
from conftest import FakeResponse

from proxies.decklist import Entry
from proxies.scryfall import ScryfallClient, ScryfallError, download_images, resolve


class Clock:
    def __init__(self):
        self.now = 100.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.sleeps.append(round(s, 3))
        self.now += s


@pytest.fixture
def client(http, scryfall_fake):
    clock = Clock()
    c = ScryfallClient(http, sleep=clock.sleep, clock=clock)
    c.test_clock = clock
    return c


def test_throttle_per_kind(client, scryfall_fake):
    gift = scryfall_fake.by_name("Gaea's Gift")
    client.card(gift["id"])
    client.card(gift["id"])
    client.test_clock.now += 0.05
    client.card(gift["id"])
    client.collection([{"id": gift["id"]}])  # otro tipo: sin espera
    client.collection([{"id": gift["id"]}])
    assert client.test_clock.sleeps == [0.1, 0.05, 0.6]


def test_collection_batches_and_alignment(client, http, scryfall_fake):
    ids = [c["id"] for c in scryfall_fake.cards[:80]]
    idents = [{"id": i} for i in ids]
    idents.insert(3, {"id": "00000000-0000-0000-0000-000000000000"})
    cards = client.collection(idents)
    assert len(http.urls("POST", "collection")) == 2
    assert cards[3] is None
    assert [c["id"] for c in cards if c] == ids


def test_errors(client, http):
    assert client.autocomplete("a") == []
    assert client.autocomplete("Agy") == ["Agyrem"]
    with pytest.raises(ScryfallError, match="no encontrada"):
        client.card("00000000-0000-0000-0000-000000000000")
    http.route("GET", r"api\.scryfall\.com/", FakeResponse(500))
    http.route("POST", r"api\.scryfall\.com/", FakeResponse(429))
    http.route("GET", r"cards\.scryfall\.io/", FakeResponse(404))
    with pytest.raises(ScryfallError, match="HTTP 500"):
        client.autocomplete("Agy")
    with pytest.raises(ScryfallError, match="HTTP 500"):
        client.card("00000000-0000-0000-0000-000000000000")
    with pytest.raises(ScryfallError, match="HTTP 429"):
        client.collection([{"name": "x"}])
    with pytest.raises(ScryfallError, match="HTTP 404"):
        client.image("https://cards.scryfall.io/png/front/a/b/x.png")


def test_resolve_and_download(client, tmp_path):
    entries = [
        Entry(2, "Agyrem"),
        Entry(1, "Fable of the Mirror-Breaker", "neo", "141"),
        Entry(1, "x.png", local_front=tmp_path),
    ]
    cards = resolve(entries, client)
    assert [(c.name, c.qty, c.oversized, c.back_url is not None) for c in cards] == [
        ("Agyrem", 2, True, False),
        ("Fable of the Mirror-Breaker // Reflection of Kiki-Jiki", 1, False, True),
    ]
    logs: list[str] = []
    download_images(cards, tmp_path / "c", client, log=logs.append)
    download_images(cards, tmp_path / "c", client, log=logs.append)  # ya en caché: no repite
    assert len(logs) == 3 and all(c.front_path.exists() for c in cards)
    with pytest.raises(ScryfallError, match="1 Nada"):
        resolve([Entry(1, "Nada")], client)


def test_prints(client, http, scryfall_fake):
    """Arte alternativo: `!"nombre"` con unique=prints; 404 (nombre inexistente) → lista vacía."""
    card = scryfall_fake.by_name("Gaea's Gift")
    scryfall_fake.cards.append({**card, "id": "0" * 8 + "-1111-2222-3333-444444444444", "set": "otro"})
    prints = client.prints("Gaea's Gift")
    assert [p["set"] for p in prints] == [card["set"], "otro"]
    params = http.calls[-1][2]["params"]
    assert (params["q"], params["unique"], params["dir"]) == ('!"Gaea\'s Gift"', "prints", "desc")
    assert client.prints("No Existe") == []
    http.route("GET", r"api\.scryfall\.com/cards/search", FakeResponse(500))
    with pytest.raises(ScryfallError, match="HTTP 500"):
        client.prints("Gaea's Gift")
