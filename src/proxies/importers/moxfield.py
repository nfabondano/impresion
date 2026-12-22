"""Mazo público de Moxfield (publicId o URL) → cartas de Scryfall vía `card.scryfall_id`.

API verificada 2026-09-15: GET https://api2.moxfield.com/v3/decks/all/<publicId> responde 200 sin auth con un
User-Agent propio (el de `requests` puede acabar en 403: Moxfield filtra clientes). La respuesta trae
`boards.<tablero>.cards` = {clave: {quantity, boardType, card: {scryfall_id, name, set, cn, layout}}}.
Se importan todos los tableros salvo `tokens`; Sideboard y Maybeboard solo si se piden.
"""

from __future__ import annotations

import re
from typing import Any

import requests
from pydantic import BaseModel, Field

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

API = "https://api2.moxfield.com/v3/decks/all/{public_id}"
_URL_RE = re.compile(r"moxfield\.com/decks/([A-Za-z0-9_-]+)", re.I)
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")

BOARD_ORDER = (
    "commanders",
    "companions",
    "signatureSpells",
    "mainboard",
    "attractions",
    "stickers",
    "contraptions",
    "planes",
    "schemes",
    "sideboard",
    "maybeboard",
)
SKIPPED_BOARDS = ("tokens",)  # fichas generadas, no cartas del mazo


class MoxfieldInput(BaseModel):
    ref: str = Field(max_length=4096)  # "x8ElEGaGSE-2WSS-J-oQNQ" o "https://moxfield.com/decks/<publicId>"
    include_maybeboard: bool = False
    include_sideboard: bool = False


def parse_ref(ref: str) -> str:
    ref = ref.strip()
    if m := _URL_RE.search(ref):
        return m.group(1)
    if _ID_RE.match(ref) and "/" not in ref:
        return ref
    raise InvalidInputError(f"no es un publicId ni una URL de Moxfield: {ref!r}")


def fetch_deck(public_id: str, http: requests.Session) -> dict[str, Any]:
    try:
        r = http.get(
            API.format(public_id=public_id),
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=30,
        )
    except requests.RequestException as e:
        raise UpstreamError(f"Moxfield: {e}") from e
    if r.status_code == 403:
        raise UpstreamError(
            "Moxfield ha bloqueado la petición (HTTP 403): su filtro anti-bots. "
            "Abre el mazo en el navegador, copia la decklist y pégala en la pestaña Texto."
        )
    if r.status_code == 404:
        raise UpstreamError(f"mazo {public_id} no encontrado o privado en Moxfield", status=404)
    if r.status_code != 200:
        raise UpstreamError(f"Moxfield: HTTP {r.status_code}")
    deck: dict[str, Any] = r.json()
    return deck


def deck_entries(deck: dict[str, Any], data: MoxfieldInput) -> list[tuple[str, dict[str, Any]]]:
    """(tablero, entrada) en el orden de BOARD_ORDER: comandantes primero, opcionales al final."""
    boards: dict[str, Any] = deck.get("boards") or {}
    optional = {"sideboard": data.include_sideboard, "maybeboard": data.include_maybeboard}
    out: list[tuple[str, dict[str, Any]]] = []
    for board in [*BOARD_ORDER, *(b for b in boards if b not in BOARD_ORDER and b not in SKIPPED_BOARDS)]:
        if not optional.get(board, True) or board in SKIPPED_BOARDS:
            continue
        cards: dict[str, Any] = (boards.get(board) or {}).get("cards") or {}
        out.extend((board, entry) for entry in cards.values())
    return out


@register("moxfield", MoxfieldInput)
def import_moxfield(data: MoxfieldInput, ctx: ImportContext) -> ImportResult:
    public_id = parse_ref(data.ref)
    entries = deck_entries(fetch_deck(public_id, ctx.http), data)
    cards = resolve_scryfall_ids([e["card"]["scryfall_id"] for _, e in entries if e["card"].get("scryfall_id")], ctx)
    result = ImportResult()
    for board, entry in entries:
        name = entry["card"].get("name") or "sin nombre"
        card = cards.get(entry["card"].get("scryfall_id") or "")
        if card is None:
            result.error("no encontrada en Scryfall", ref=name)
            continue
        qty = int(entry["quantity"])
        source = {"type": "moxfield", "deck_id": public_id, "board": board}
        try:
            draft = scryfall_card_to_draft(card, ctx, min(qty, MAX_QTY), source)
        except CARD_ERRORS as err:
            result.error(f"sin imagen: {err}", ref=name)
            continue
        add_item(result, draft, qty)
    return result
