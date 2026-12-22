"""Importadores: convierten una entrada (texto, Archidekt, URL, archivos) en ItemDraft guardando imágenes en el store.

Añadir uno: módulo con un modelo pydantic de entrada y una función `(data, ctx) -> ImportResult`
decorada con `@register("nombre", Modelo)`; importarlo abajo; tests sin red con la sesión falsa de tests/conftest.py.
"""

from ..models import ItemDraft
from . import archidekt, files, image_url, moxfield, mpcfill, text
from .base import (
    REGISTRY,
    ImportContext,
    Importer,
    ImporterSpec,
    ImportIssue,
    ImportResult,
    InvalidInputError,
    UpstreamError,
    add_item,
    register,
    resolve_scryfall_ids,
    scryfall_card_to_draft,
)

__all__ = [
    "REGISTRY",
    "ImportContext",
    "ImportIssue",
    "ImportResult",
    "Importer",
    "ImporterSpec",
    "InvalidInputError",
    "ItemDraft",
    "UpstreamError",
    "add_item",
    "archidekt",
    "files",
    "image_url",
    "moxfield",
    "mpcfill",
    "register",
    "resolve_scryfall_ids",
    "scryfall_card_to_draft",
    "text",
]
