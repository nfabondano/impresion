"""URL de imagen soltada en la página → carta de Scryfall (si la URL lleva un Scryfall id) o imagen suelta.

Imágenes de Scryfall y EDHREC contienen el Scryfall id: se resuelve la carta completa (dorso DFC, oversized).
Descargas genéricas: solo http(s), Content-Type image/*, máx. 25 MB, timeout 30 s.
"""

from __future__ import annotations

import html as html_lib
import re
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

import requests
from pydantic import BaseModel, Field, field_validator

from ..models import ItemDraft
from ..presets import parse_card
from ..scryfall import ScryfallError
from .base import (
    USER_AGENT,
    ImportContext,
    ImportResult,
    InvalidInputError,
    UpstreamError,
    register,
    scryfall_card_to_draft,
)

MAX_BYTES = 25 * 1024 * 1024
TIMEOUT_S = 30
CARD_IMAGE_RE = re.compile(
    r"(?:cards\.scryfall\.io|card-images\.edhrec\.com)/\w+/(?:front|back)/[0-9a-f]/[0-9a-f]/([0-9a-f-]{36})\.", re.I
)
_IMG_SRC_RE = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["']""", re.I)


class UrlInput(BaseModel):
    url: str = Field(max_length=4096)
    html: str | None = Field(default=None, max_length=200_000)  # text/html del drop, por si url es un <a href>
    card: str = "mtg"

    @field_validator("card")
    @classmethod
    def _card_known(cls, v: str) -> str:
        parse_card(v)
        return v


def candidate_urls(data: UrlInput) -> list[str]:
    """url del drop y, si hay HTML, el src del primer <img>; solo http(s), sin duplicados."""
    urls = [data.url.strip()]
    if data.html and (m := _IMG_SRC_RE.search(data.html)):
        urls.append(html_lib.unescape(m.group(1)).strip())
    valid = [u for u in dict.fromkeys(urls) if urlsplit(u).scheme in ("http", "https") and urlsplit(u).netloc]
    if not valid:
        raise InvalidInputError(f"URL no válida (solo http/https): {data.url!r}")
    return valid


def download_image(url: str, http: requests.Session) -> bytes | None:
    """Bytes de la imagen, o None si la respuesta no es image/*."""
    try:
        with http.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_S, stream=True) as r:
            if r.status_code != 200:
                raise UpstreamError(f"HTTP {r.status_code} bajando {url}")
            if not r.headers.get("Content-Type", "").lower().startswith("image/"):
                return None
            buf = bytearray()
            for chunk in r.iter_content(chunk_size=64 * 1024):
                buf.extend(chunk)
                if len(buf) > MAX_BYTES:
                    raise InvalidInputError(f"imagen de más de {MAX_BYTES // (1024 * 1024)} MB: {url}")
            return bytes(buf)
    except requests.RequestException as e:
        raise UpstreamError(f"no se pudo descargar {url}: {e}") from e


@register("url", UrlInput)
def import_url(data: UrlInput, ctx: ImportContext) -> ImportResult:
    urls = candidate_urls(data)
    result = ImportResult()
    for url in urls:
        if m := CARD_IMAGE_RE.search(url):
            try:
                card = ctx.scryfall.card(m.group(1).lower())
                result.items.append(scryfall_card_to_draft(card, ctx, 1, {"dropped_url": url}))
            except (ScryfallError, requests.RequestException) as e:
                raise UpstreamError(f"Scryfall: {e}") from e
            return result
    for url in urls:
        data_bytes = download_image(url, ctx.http)
        if data_bytes is None:
            continue
        try:
            ref = ctx.store.put(data_bytes, source_url=url)
        except ValueError as e:
            raise InvalidInputError(f"{url}: {e}") from e
        name = unquote(PurePosixPath(urlsplit(url).path).stem) or "imagen"
        result.items.append(ItemDraft(name=name, front=ref, card=data.card, source={"type": "url", "url": url}))
        return result
    raise InvalidInputError(f"la URL no es una imagen: {urls[0]}")
