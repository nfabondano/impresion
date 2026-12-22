import hashlib
import io
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import requests
from PIL import Image
from requests.structures import CaseInsensitiveDict

from proxies.importers import ImportContext
from proxies.scryfall import ScryfallClient
from proxies.store import ImageStore

ImageFactory = Callable[..., bytes]


@pytest.fixture(autouse=True)
def quiet_alerts(monkeypatch):
    """El aviso de error del sistema espera un clic en Windows y Mac: bloquearía las pruebas."""
    monkeypatch.setattr("impresion.system.alert", lambda message: None)


@pytest.fixture
def image_bytes() -> ImageFactory:
    """Bytes de una imagen RGB sólida: image_bytes("PNG", (w, h))."""

    def make(fmt: str, size: tuple[int, int] = (745, 1040), color: tuple[int, int, int] = (10, 20, 30)) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, format=fmt)
        return buf.getvalue()

    return make


# ---------------------------------------------------------------- HTTP falso (sin red)

FIX = Path(__file__).parent / "fixtures"


class FakeResponse:
    def __init__(self, status: int = 200, *, json_data: Any = None, content: bytes = b"", headers=None):
        self.status_code = status
        self.content = json.dumps(json_data).encode() if json_data is not None else content
        self.headers = CaseInsensitiveDict(headers or {})
        if json_data is not None:
            self.headers.setdefault("Content-Type", "application/json")

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")

    def json(self) -> Any:
        return json.loads(self.content)

    def iter_content(self, chunk_size: int = 1):
        for i in range(0, len(self.content), chunk_size):
            yield self.content[i : i + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


Handler = Callable[..., FakeResponse] | FakeResponse


class FakeSession:
    """Sustituto de requests.Session: rutas (método, regex) → respuesta; las últimas registradas ganan."""

    def __init__(self) -> None:
        self.routes: list[tuple[str, re.Pattern[str], Handler]] = []
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def route(self, method: str, pattern: str, handler: Handler) -> None:
        self.routes.append((method, re.compile(pattern), handler))

    def request(self, method: str, url: str, **kw: Any) -> FakeResponse:
        self.calls.append((method, url, kw))
        for m, rx, h in reversed(self.routes):
            if m == method and (match := rx.search(url)):
                if isinstance(h, FakeResponse):
                    return h
                return h(url, match, **kw)
        raise requests.ConnectionError(f"sin ruta falsa para {method} {url}")

    def get(self, url: str, **kw: Any) -> FakeResponse:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> FakeResponse:
        return self.request("POST", url, **kw)

    def urls(self, method: str, pattern: str) -> list[str]:
        return [u for m, u, _ in self.calls if m == method and re.search(pattern, u)]


def png_for(key: str) -> bytes:
    """PNG pequeño y distinto por clave (el store deduplica por contenido)."""
    h = hashlib.sha256(key.encode()).digest()
    buf = io.BytesIO()
    Image.new("RGB", (63, 88), (h[0], h[1], h[2])).save(buf, format="PNG")
    return buf.getvalue()


class FakeScryfall:
    """Scryfall, Archidekt y Moxfield sobre fixtures reales recortados."""

    def __init__(self, session: FakeSession) -> None:
        self.cards: list[dict[str, Any]] = json.loads((FIX / "scryfall_collection.json").read_text("utf-8"))["data"]
        self.synthesize_unknown_ids = False
        session.route("POST", r"api\.scryfall\.com/cards/collection$", self._collection)
        session.route("GET", r"api\.scryfall\.com/cards/autocomplete", self._autocomplete)
        session.route("GET", r"api\.scryfall\.com/cards/search", self._search)
        session.route("GET", r"api\.scryfall\.com/cards/([0-9a-f-]{36})$", self._card)
        session.route("GET", r"cards\.scryfall\.io/", self._image)
        session.route("GET", r"archidekt\.com/api/decks/(\d+)/$", self._deck)
        session.route("GET", r"api2\.moxfield\.com/v3/decks/all/([A-Za-z0-9_-]+)$", self._moxfield)

    def by_name(self, name: str) -> dict[str, Any]:
        return next(c for c in self.cards if c["name"] == name)

    def find(self, ident: dict[str, str]) -> dict[str, Any] | None:
        for c in self.cards:
            if "id" in ident and c["id"] == ident["id"]:
                return c
            if "collector_number" in ident:
                if (c["set"], c["collector_number"]) == (ident["set"].lower(), ident["collector_number"]):
                    return c
            elif "name" in ident:
                names = {c["name"].lower(), c["name"].split(" // ")[0].lower()}
                if ident["name"].lower() in names and ident.get("set", c["set"]).lower() == c["set"]:
                    return c
        if self.synthesize_unknown_ids and "id" in ident:
            return {**self.by_name("Gaea's Gift"), "id": ident["id"], "name": f"Carta {ident['id'][:8]}"}
        return None

    def _collection(self, url, match, **kw):
        idents = json.loads(kw["data"])["identifiers"]
        assert len(idents) <= 75
        found = [(i, self.find(i)) for i in idents]
        return FakeResponse(
            json_data={"data": [c for _, c in found if c], "not_found": [i for i, c in found if c is None]}
        )

    def _card(self, url, match, **kw):
        card = self.find({"id": match.group(1)})
        return FakeResponse(json_data=card) if card else FakeResponse(404, json_data={"object": "error"})

    def _autocomplete(self, url, match, **kw):
        q = kw["params"]["q"].lower()
        return FakeResponse(json_data={"data": [c["name"] for c in self.cards if c["name"].lower().startswith(q)][:20]})

    def _search(self, url, match, **kw):
        """`!"nombre"` → todas las impresiones con ese nombre exacto (unique=prints)."""
        name = kw["params"]["q"].strip('!"').lower()
        found = [c for c in self.cards if c["name"].lower() == name]
        if not found:
            return FakeResponse(404, json_data={"object": "error", "code": "not_found"})
        return FakeResponse(json_data={"object": "list", "total_cards": len(found), "has_more": False, "data": found})

    def _image(self, url, match, **kw):
        return FakeResponse(content=png_for(url), headers={"Content-Type": "image/png"})

    def _deck(self, url, match, **kw):
        return self._fixture_deck(f"archidekt_{match.group(1)}.json")

    def _moxfield(self, url, match, **kw):
        return self._fixture_deck(f"moxfield_{match.group(1)}.json")

    def _fixture_deck(self, filename: str):
        path = FIX / filename
        if not path.exists():
            return FakeResponse(404, json_data={"detail": "Not found."})
        return FakeResponse(json_data=json.loads(path.read_text("utf-8")))


@pytest.fixture
def http() -> FakeSession:
    return FakeSession()


@pytest.fixture
def scryfall_fake(http: FakeSession) -> FakeScryfall:
    return FakeScryfall(http)


@pytest.fixture
def ctx(tmp_path: Path, http: FakeSession, scryfall_fake: FakeScryfall) -> ImportContext:
    client = ScryfallClient(http, intervals={"api": 0, "collection": 0, "image": 0})  # type: ignore[arg-type]
    return ImportContext(store=ImageStore(tmp_path / "data"), scryfall=client, http=http)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path_factory, monkeypatch):
    """Perfiles de impresión (printing.config_path) y estado de impresora (control) fuera de ~ en todos los tests."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("xdg-config")))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path_factory.mktemp("xdg-state")))
