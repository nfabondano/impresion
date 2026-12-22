"""Resolución de cartas e imágenes vía Scryfall.

Reglas de Scryfall (https://scryfall.com/docs/api):
- /cards/collection: máx. 75 identificadores por POST, límite 2 req/s.
- User-Agent y Accept obligatorios.
- Resto de la API: 10 req/s (se dejan 100 ms). Imágenes en cards.scryfall.io sin límite estricto; 100 ms.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests

from .decklist import Entry

API = "https://api.scryfall.com"
HEADERS = {
    "User-Agent": "proxies-pdf/0.1 (uso personal; generador de PDFs)",
    "Accept": "application/json",
}
COLLECTION_BATCH = 75
COLLECTION_INTERVAL_S = 0.6
API_INTERVAL_S = 0.1
IMAGE_INTERVAL_S = 0.1
IMAGE_VERSION = "png"
MULTI_FACE_LAYOUTS = {"transform", "modal_dfc", "double_faced_token", "reversible_card", "art_series"}


@dataclass
class Resolved:
    entry: Entry
    scryfall_id: str
    name: str
    set_code: str
    collector_number: str
    layout: str
    oversized: bool
    front_url: str
    back_url: str | None = None
    front_path: Path | None = None
    back_path: Path | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def qty(self) -> int:
        return self.entry.qty


class ScryfallError(RuntimeError):
    pass


def identifier(e: Entry) -> dict[str, str]:
    if e.set_code and e.collector_number:
        return {"set": e.set_code, "collector_number": e.collector_number}
    if e.set_code:
        return {"name": e.name, "set": e.set_code}
    return {"name": e.name}


def image_urls(card: dict[str, Any]) -> tuple[str, str | None]:
    """(frente, dorso) en IMAGE_VERSION; dorso solo si cada cara tiene su propia imagen (DFC)."""
    def best(uris: dict[str, str]) -> str:
        for size in (IMAGE_VERSION, "large", "normal"):
            if uris.get(size):
                return uris[size]
        raise ScryfallError("sin imagen imprimible")
    if "image_uris" in card:
        return best(card["image_uris"]), None
    faces = card.get("card_faces") or []
    if faces and "image_uris" in faces[0]:
        front = best(faces[0]["image_uris"])
        back = best(faces[1]["image_uris"]) if len(faces) > 1 and "image_uris" in faces[1] else None
        return front, back
    raise ScryfallError(f"sin imagen para {card.get('name')} ({card.get('set')})")


def card_to_resolved(entry: Entry, card: dict[str, Any]) -> Resolved:
    front, back = image_urls(card)
    return Resolved(
        entry=entry,
        scryfall_id=card["id"],
        name=card["name"],
        set_code=card["set"],
        collector_number=card["collector_number"],
        layout=card.get("layout", "normal"),
        oversized=bool(card.get("oversized", False)),
        front_url=front,
        back_url=back,
        meta={"image_status": card.get("image_status"), "lang": card.get("lang")},
    )


class ScryfallClient:
    """Sesión HTTP compartida con rate-limit por tipo de petición; segura entre hilos.

    Un único cliente por proceso (CLI o servidor) garantiza los intervalos mínimos de Scryfall.
    """

    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        intervals: dict[str, float] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.session = session or requests.Session()
        self.intervals = {"api": API_INTERVAL_S, "collection": COLLECTION_INTERVAL_S, "image": IMAGE_INTERVAL_S}
        self.intervals.update(intervals or {})
        self._sleep, self._clock = sleep, clock
        self._last: dict[str, float] = {}
        self._locks = {kind: threading.Lock() for kind in self.intervals}

    def _throttle(self, kind: str) -> None:
        with self._locks[kind]:
            last = self._last.get(kind)
            if last is not None:
                wait = last + self.intervals[kind] - self._clock()
                if wait > 0:
                    self._sleep(wait)
            self._last[kind] = self._clock()

    def collection(self, identifiers: list[dict[str, str]]) -> list[dict[str, Any] | None]:
        """Una carta (o None si no existe) por identificador, en el mismo orden. Lotes de COLLECTION_BATCH."""
        out: list[dict[str, Any] | None] = []
        for i in range(0, len(identifiers), COLLECTION_BATCH):
            batch = identifiers[i : i + COLLECTION_BATCH]
            self._throttle("collection")
            r = self.session.post(
                f"{API}/cards/collection",
                headers={**HEADERS, "Content-Type": "application/json"},
                data=json.dumps({"identifiers": batch}),
                timeout=30,
            )
            if r.status_code != 200:
                raise ScryfallError(f"HTTP {r.status_code} en /cards/collection: {r.text[:300]}")
            out.extend(_align(batch, r.json()))
        return out

    def card(self, scryfall_id: str) -> dict[str, Any]:
        self._throttle("api")
        r = self.session.get(f"{API}/cards/{scryfall_id}", headers=HEADERS, timeout=30)
        if r.status_code == 404:
            raise ScryfallError(f"carta no encontrada en Scryfall: {scryfall_id}")
        if r.status_code != 200:
            raise ScryfallError(f"HTTP {r.status_code} en /cards/{scryfall_id}: {r.text[:300]}")
        card: dict[str, Any] = r.json()
        return card

    def autocomplete(self, q: str) -> list[str]:
        if len(q.strip()) < 2:
            return []
        self._throttle("api")
        r = self.session.get(f"{API}/cards/autocomplete", params={"q": q}, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            raise ScryfallError(f"HTTP {r.status_code} en /cards/autocomplete: {r.text[:300]}")
        return [str(n) for n in r.json().get("data", [])]

    def prints(self, name: str) -> list[dict[str, Any]]:
        """Impresiones de una carta por nombre exacto (`!"nombre"`), de la más reciente a la más antigua.

        Lista vacía si Scryfall no encuentra ninguna (404). Solo la primera página (hasta 175 impresiones).
        """
        self._throttle("api")
        params = {
            "q": f'!"{name}"',
            "unique": "prints",
            "order": "released",
            "dir": "desc",
            "include_extras": "true",
        }
        r = self.session.get(f"{API}/cards/search", params=params, headers=HEADERS, timeout=30)
        if r.status_code == 404:
            return []
        if r.status_code != 200:
            raise ScryfallError(f"HTTP {r.status_code} en /cards/search: {r.text[:300]}")
        return [c for c in r.json().get("data", []) if isinstance(c, dict)]

    def image(self, url: str) -> bytes:
        self._throttle("image")
        r = self.session.get(url, headers={"User-Agent": HEADERS["User-Agent"]}, timeout=60)
        if r.status_code != 200:
            raise ScryfallError(f"HTTP {r.status_code} bajando {url}")
        return r.content


def resolve(entries: list[Entry], client: ScryfallClient | None = None) -> list[Resolved]:
    """Resuelve entradas no locales con /cards/collection. Lanza ScryfallError si falta alguna."""
    client = client or ScryfallClient()
    remote = [e for e in entries if not e.is_local]
    cards = client.collection([identifier(e) for e in remote])
    missing = [
        f"{e.qty} {e.name}" + (f" ({e.set_code})" if e.set_code else "")
        for e, card in zip(remote, cards, strict=True)
        if card is None
    ]
    if missing:
        raise ScryfallError("no encontradas en Scryfall:\n  " + "\n  ".join(missing))
    return [card_to_resolved(e, card) for e, card in zip(remote, cards, strict=True) if card is not None]


def _align(identifiers: list[dict[str, str]], payload: dict[str, Any]) -> list[dict[str, Any] | None]:
    """Scryfall devuelve `data` en el orden de los identificadores encontrados y `not_found` aparte."""
    nf_keys = {_key(nf) for nf in payload.get("not_found") or []}
    data = list(payload.get("data") or [])
    return [None if _key(ident) in nf_keys else (data.pop(0) if data else None) for ident in identifiers]


def _key(identifier: dict[str, Any]) -> str:
    return json.dumps({k: str(v).lower() for k, v in identifier.items()}, sort_keys=True)


def download_images(
    cards: list[Resolved],
    cache_dir: Path,
    client: ScryfallClient | None = None,
    log: Callable[[str], object] = print,
) -> None:
    client = client or ScryfallClient()
    cache_dir.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    for c in cards:
        c.front_path = cache_dir / f"{c.scryfall_id}-front.{IMAGE_VERSION}"
        c.back_path = cache_dir / f"{c.scryfall_id}-back.{IMAGE_VERSION}" if c.back_url else None
        for url, path in ((c.front_url, c.front_path), (c.back_url, c.back_path)):
            if url is None or path is None or path.exists() or url in seen:
                continue
            seen.add(url)
            path.write_bytes(client.image(url))
            log(f"  ↓ {c.name} [{c.set_code}] {'dorso' if path is c.back_path else 'frente'}")


def save_manifest(cards: list[Resolved], path: Path) -> None:
    rows = [
        {
            "qty": c.qty,
            "name": c.name,
            "set": c.set_code,
            "collector_number": c.collector_number,
            "id": c.scryfall_id,
            "layout": c.layout,
            "oversized": c.oversized,
            "front": str(c.front_path) if c.front_path else None,
            "back": str(c.back_path) if c.back_path else None,
        }
        for c in cards
    ]
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
