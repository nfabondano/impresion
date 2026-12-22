"""Mazo público de Archidekt (id o URL) → cartas de Scryfall vía `card.uid` (= Scryfall id).

API verificada 2026-09-15: GET https://archidekt.com/api/decks/<id>/ sin auth. Una carta está en el mazo si
todas sus categorías tienen `includedInDeck: true`; Maybeboard/Sideboard se incluyen solo si se piden.
CORS de Archidekt no permite 127.0.0.1 → se llama desde el backend.
"""

from __future__ import annotations

import re
from typing import Any

import requests
from pydantic import BaseModel

from .base import (
    CARD_ERRORS,
    MAX_QTY,
    USER_AGENT,
    ImportContext,
    ImportResult,
    InvalidInputError,
    UpstreamError,
    add_item,
    register,
    resolve_scryfall_ids,
    scryfall_card_to_draft,
)

API = "https://archidekt.com/api/decks/{id}/"
_URL_RE = re.compile(r"archidekt\.com/(?:api/)?decks/(\d+)", re.I)


class ArchidektInput(BaseModel):
    ref: str  # "7031486" o "https://archidekt.com/decks/7031486/slug"
    include_maybeboard: bool = False
    include_sideboard: bool = False


def parse_ref(ref: str) -> int:
    ref = ref.strip()
    if ref.isdigit():
        return int(ref)
    m = _URL_RE.search(ref)
    if m is None:
        raise InvalidInputError(f"no es un id ni una URL de Archidekt: {ref!r}")
    return int(m.group(1))


def fetch_deck(deck_id: int, http: requests.Session) -> dict[str, Any]:
    try:
        r = http.get(
            API.format(id=deck_id), headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=30
        )
    except requests.RequestException as e:
        raise UpstreamError(f"Archidekt: {e}") from e
    if r.status_code in (403, 404):
        raise UpstreamError(f"mazo {deck_id} no encontrado o privado en Archidekt", status=404)
    if r.status_code != 200:
        raise UpstreamError(f"Archidekt: HTTP {r.status_code}")
    deck: dict[str, Any] = r.json()
    return deck


def deck_entries(deck: dict[str, Any], data: ArchidektInput) -> list[dict[str, Any]]:
    """Entradas incluidas según categorías; las de categorías `isPremier` (Commander) primero."""
    included = {c["name"].lower(): bool(c["includedInDeck"]) for c in deck.get("categories", [])}
    premier = {c["name"].lower() for c in deck.get("categories", []) if c.get("isPremier")}
    if data.include_maybeboard:
        included["maybeboard"] = True
    if data.include_sideboard:
        included["sideboard"] = True
    out = [
        c
        for c in deck.get("cards", [])
        if not c.get("deletedAt") and all(included.get(cat.lower(), True) for cat in c.get("categories") or [])
    ]
    return sorted(out, key=lambda c: not premier.intersection(cat.lower() for cat in c.get("categories") or []))


@register("archidekt", ArchidektInput)
def import_archidekt(data: ArchidektInput, ctx: ImportContext) -> ImportResult:
    deck_id = parse_ref(data.ref)
    entries = deck_entries(fetch_deck(deck_id, ctx.http), data)
    cards = resolve_scryfall_ids([e["card"]["uid"] for e in entries], ctx)
    result = ImportResult()
    for e in entries:
        name = e["card"]["oracleCard"]["name"]
        card = cards.get(e["card"]["uid"])
        if card is None:
            result.error("no encontrada en Scryfall", ref=name)
            continue
        source = {"deck_id": deck_id, "categories": e.get("categories") or []}
        qty = int(e["quantity"])
        try:
            draft = scryfall_card_to_draft(card, ctx, min(qty, MAX_QTY), {"type": "archidekt", **source})
        except CARD_ERRORS as err:
            result.error(f"sin imagen: {err}", ref=name)
            continue
        add_item(result, draft, qty)
    return result
