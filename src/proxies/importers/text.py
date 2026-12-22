"""Decklist en texto (Archidekt, Moxfield, MTGO) → cartas de Scryfall, con errores por nº de línea."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from ..decklist import Entry, parse_line
from ..scryfall import ScryfallError, identifier
from .base import CARD_ERRORS, ImportContext, ImportResult, UpstreamError, register, scryfall_card_to_draft

MAX_QTY = 99
_HEADER_WORDS = {
    "about", "artifact", "artifacts", "attractions", "battle", "battles", "commander", "commanders", "companion",
    "considering", "creature", "creatures", "deck", "enchantment", "enchantments", "instant", "instants", "land",
    "lands", "main", "mainboard", "maindeck", "maybe", "maybeboard", "other", "plane", "planes", "planeswalker",
    "planeswalkers", "schemes", "side", "sideboard", "sorceries", "sorcery", "spells", "stickers", "token", "tokens",
}  # fmt: skip


class TextInput(BaseModel):
    text: str = Field(max_length=200_000)


def _is_header(line: str) -> bool:
    words = re.sub(r"\(\d+\)", "", line).strip().rstrip(":").lower().split()
    return line.endswith(":") or (bool(words) and words[0] in _HEADER_WORDS and len(words) <= 3)


@register("text", TextInput)
def import_text(data: TextInput, ctx: ImportContext) -> ImportResult:
    result = ImportResult()
    langs = {}
    entries: list[tuple[int, Entry]] = []
    for n, raw in enumerate(data.text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("//"):
            continue
        if lang := re.search(r"\s+\[([a-z]{2,3})\]$", line):
            langs[n] = lang[1]
            line = line[:lang.start()]
        e = parse_line(line)
        if e is None:
            if line[0].isdigit():
                result.error("línea no reconocida", line=n, ref=line)
            elif not _is_header(line):
                result.error(f"falta la cantidad: escribe «1 {line}»", line=n, ref=line)
        elif e.is_local:
            result.error("rutas locales no se admiten en texto; usa Archivos", line=n, ref=line)
        elif not 1 <= e.qty <= MAX_QTY:
            result.error(f"cantidad fuera de rango (1–{MAX_QTY})", line=n, ref=line)
        else:
            entries.append((n, e))
    if not entries:
        return result
    try:
        cards = ctx.scryfall.collection([identifier(e) for _, e in entries])
    except (ScryfallError, OSError) as err:
        raise UpstreamError(f"Scryfall: {err}") from err
    for (n, e), card in zip(entries, cards, strict=True):
        ref = f"{e.name}" + (f" ({e.set_code})" if e.set_code else "")
        if n in langs and (card or {}).get("lang") != langs[n]:
            options = ctx.scryfall.prints(e.name)
            card = next((c for c in options if c.get("lang") == langs[n]
                and (not e.set_code or c["set"] == e.set_code)
                and (not e.collector_number or c["collector_number"] == e.collector_number)), None)
        if card is None:
            result.error("no encontrada en Scryfall", line=n, ref=ref)
            continue
        try:
            result.items.append(scryfall_card_to_draft(card, ctx, e.qty, {"line": n}))
        except CARD_ERRORS as err:
            result.error(f"sin imagen: {err}", line=n, ref=ref)
    result.errors.sort(key=lambda issue: issue.line or 0)
    return result
