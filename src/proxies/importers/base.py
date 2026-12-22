"""Tipos comunes de los importadores: entrada tipada → ImportResult (items sin id + errores por entrada)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from xml.etree.ElementTree import Element, ParseError

import requests
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from pydantic import BaseModel, Field

from ..models import ImageRef, ItemDraft
from ..scryfall import ScryfallClient, ScryfallError, image_urls
from ..store import ImageStore

USER_AGENT = "proxies-pdf/0.1 (uso personal; generador de PDFs)"
MAX_QTY = 99  # Item.qty va de 1 a 99: las cantidades mayores se parten en varios items


class InvalidInputError(ValueError):
    """La entrada del usuario no es válida (→ HTTP 422)."""


def parse_xml(data: str | bytes) -> Element:
    """XML de un archivo ajeno. Sin entidades: unas pocas líneas podrían agotar la memoria o leer otros archivos."""
    try:
        return fromstring(data)
    except DefusedXmlException as exc:
        raise ParseError("contiene entidades no permitidas") from exc


class UpstreamError(RuntimeError):
    """Fallo de un servicio externo (→ HTTP `status`, 502 por defecto)."""

    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


class ImportIssue(BaseModel):
    line: int | None = None  # nº de línea (texto)
    ref: str | None = None  # nombre de carta, archivo o URL
    message: str


class ImportResult(BaseModel):
    items: list[ItemDraft] = Field(default_factory=list)
    images: list[ImageRef] = Field(default_factory=list)  # imágenes sin item (files con role=back)
    errors: list[ImportIssue] = Field(default_factory=list)

    def error(self, message: str, *, line: int | None = None, ref: str | None = None) -> None:
        self.errors.append(ImportIssue(line=line, ref=ref, message=message))


@dataclass
class ImportContext:
    store: ImageStore
    scryfall: ScryfallClient
    http: requests.Session  # Archidekt y descargas de URLs arbitrarias


class Importer[InputT: BaseModel](Protocol):
    def __call__(self, data: InputT, ctx: ImportContext, /) -> ImportResult: ...


@dataclass(frozen=True)
class ImporterSpec:
    name: str
    input_model: type[BaseModel]
    run: Importer[Any]


REGISTRY: dict[str, ImporterSpec] = {}


def register[InputT: BaseModel](name: str, input_model: type[InputT]) -> Callable[[Importer[InputT]], Importer[InputT]]:
    """Registra un importador por nombre; la web expone `POST /import/<name>`."""

    def deco(fn: Importer[InputT]) -> Importer[InputT]:
        if name in REGISTRY:
            raise RuntimeError(f"importador duplicado: {name}")
        REGISTRY[name] = ImporterSpec(name, input_model, fn)
        return fn

    return deco


def resolve_scryfall_ids(ids: list[str], ctx: ImportContext) -> dict[str, dict[str, Any]]:
    """{scryfall_id: carta} para los ids encontrados (lotes de 75). Los que faltan no aparecen."""
    unique = list(dict.fromkeys(ids))
    try:
        cards = ctx.scryfall.collection([{"id": i} for i in unique])
    except (ScryfallError, requests.RequestException) as e:
        raise UpstreamError(f"Scryfall: {e}") from e
    return {i: c for i, c in zip(unique, cards, strict=True) if c is not None}


def scryfall_image(url: str, ctx: ImportContext) -> ImageRef:
    """Imagen de Scryfall; si esa URL ya se bajó, sale del store sin red.

    Las URLs de cards.scryfall.io llevan `?<timestamp>` que cambia cuando Scryfall actualiza la imagen,
    así que la URL completa es una clave de caché válida.
    """
    cached = ctx.store.recall(url)
    if cached is not None:
        return cached
    ref = ctx.store.put(ctx.scryfall.image(url), source_url=url)
    ctx.store.remember(url, ref)
    return ref


def scryfall_card_to_draft(
    card: dict[str, Any], ctx: ImportContext, qty: int = 1, source: dict[str, Any] | None = None
) -> ItemDraft:
    """Descarga frente (y dorso si es DFC) al store. ScryfallError/RequestException/ValueError si falla."""
    front_url, back_url = image_urls(card)
    front = scryfall_image(front_url, ctx)
    back = scryfall_image(back_url, ctx) if back_url else None
    oversized = bool(card.get("oversized", False))
    return ItemDraft(
        name=card["name"],
        qty=qty,
        front=front,
        back=back,
        card="oversized" if oversized else "mtg",
        oversized=oversized,
        source={
            "type": "scryfall",
            "scryfall_id": card["id"],
            "set": card.get("set"),
            "collector_number": card.get("collector_number"),
            "layout": card.get("layout"),
            **{k: card[k] for k in ("type_line", "rarity", "mtgo_id") if card.get(k)},
            **({"lang": card["lang"]} if card.get("lang") not in (None, "en") else {}),
            **({"style": "special"} if card.get("border_color") == "borderless" or card.get("frame_effects") else {}),
            **({"image_status": card["image_status"]} if card.get("image_status") in ("lowres", "placeholder") else {}),
            **(source or {}),
        },
    )


def add_item(result: ImportResult, draft: ItemDraft, qty: int) -> None:
    """Añade `draft` (ya con qty ≤ MAX_QTY) y, si `qty` lo supera, los items extra con el resto."""
    result.items.append(draft)
    for rest in range(qty - MAX_QTY, 0, -MAX_QTY):
        result.items.append(draft.model_copy(update={"qty": min(rest, MAX_QTY)}))


CARD_ERRORS = (ScryfallError, requests.RequestException, ValueError)
