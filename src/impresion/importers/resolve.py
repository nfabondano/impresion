"""De líneas de mazo a cartas de Scryfall, siempre con las mismas reglas.

1) Scryfall ID o id de MTGO. 2) Edición y número. 3) Nombre y edición. 4) Solo nombre: inglés, papel, alta resolución,
marco normal y la más reciente. Una coincidencia debe tener el mismo nombre; si no, se descarta y se sigue con la regla
siguiente. Lo que no aparece se informa: nunca se elige un nombre parecido.
"""

import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import requests

from impresion.importers.catalog import Catalog
from impresion.importers.decks import Deck, Line
from proxies.importers.base import CARD_ERRORS, MAX_QTY, ImportContext, UpstreamError, scryfall_card_to_draft
from proxies.models import Item, Paper
from proxies.scryfall import ScryfallError

Card = dict[str, Any]
Progress = Callable[[int, int], None]


def plain(name: str) -> str:
    """Comparar sin tildes, mayúsculas ni variantes de apóstrofo. No tolera otras diferencias."""
    text = unicodedata.normalize("NFKD", name.replace("’", "'").replace("Æ", "Ae").replace("æ", "ae"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.casefold().replace("//", "/").replace(" / ", "/").split())


def names(card: Card) -> set[str]:
    faces = card.get("card_faces") or []
    found = [card.get(k) for k in ("name", "printed_name", "flavor_name")]
    found += [face.get(k) for face in faces for k in ("name", "printed_name", "flavor_name")]
    return {plain(n) for n in found if n}


def matches(line: Line, card: Card | None) -> bool:
    return card is not None and (not line.name or plain(line.name) in names(card))


def rank(card: Card) -> tuple[Any, ...]:
    """Orden de preferencia entre ediciones de una misma carta. El menor gana."""
    special = card.get("border_color") == "borderless" or card.get("full_art") or card.get("frame_effects")
    date = str(card.get("released_at") or "").replace("-", "")
    return (
        card.get("lang", "en") != "en",
        card.get("image_status") != "highres_scan",
        "paper" not in card.get("games", ["paper"]),
        bool(card.get("oversized")),
        bool(special or card.get("promo")),
        -int(date or 0),
        str(card.get("set", "")),
        str(card.get("collector_number", "")).zfill(6),
    )


def find(lines: list[Line], catalog: Catalog) -> tuple[list[Card | None], list[bool]]:
    """Carta de cada línea y si se usó una edición distinta de la pedida."""
    found: list[Card | None] = [None] * len(lines)
    sets = catalog.sets() if any(x.set_name and not x.set and not x.id for x in lines) else {}
    for line in lines:
        if line.set_name and not line.set:
            line.set = sets.get(plain(line.set_name), "")

    def attempt(build: Callable[[Line], dict[str, Any] | None]) -> None:
        todo = [(i, key) for i, x in enumerate(lines) if found[i] is None and (key := build(x))]
        if todo:
            cards = catalog.collection([key for _, key in todo])
            for (i, _), card in zip(todo, cards, strict=True):
                found[i] = card if matches(lines[i], card) else None

    attempt(lambda x: {"id": x.id} if x.id else None)
    attempt(lambda x: {"mtgo_id": x.mtgo} if x.mtgo else None)
    attempt(lambda x: {"set": x.set, "collector_number": x.number} if x.set and x.number else None)
    attempt(lambda x: {"name": x.name, "set": x.set} if x.set and x.name else None)
    changed = [found[i] is None and bool(x.id or x.set or x.set_name) for i, x in enumerate(lines)]
    pending = list(dict.fromkeys(x.name for i, x in enumerate(lines) if found[i] is None and x.name))
    known = {n: card for card in catalog.newest(pending) for n in names(card)}
    for i, x in enumerate(lines):
        if found[i] is None:
            found[i] = known.get(plain(x.name))
    attempt(lambda x: {"name": x.name} if x.name else None)  # planos, fichas y cartas sin edición normal
    foreign: dict[str, Card | None] = {}
    for i, x in enumerate(lines):
        wanted = x.lang if x.lang and (found[i] or {}).get("lang", "en") != x.lang else ""
        if found[i] is not None and not wanted:
            continue
        if x.name not in foreign and len(foreign) < 40 and x.name:
            options = [c for c in catalog.prints((found[i] or {}).get("name", x.name)) if matches(x, c)]
            if wanted:
                same = [c for c in options if c.get("lang") == wanted]
                exact = [c for c in same if c.get("set") == x.set and x.number in ("", c.get("collector_number"))]
                options = exact or same
            else:
                own = [c for c in options if plain(c.get("printed_name") or "") == plain(x.name)]
                options = own or options
            foreign[x.name] = min(options, key=rank) if options else None
        if foreign.get(x.name):
            found[i] = foreign[x.name]
        elif wanted:
            changed[i] = True
    return found, changed


def build(deck: Deck, ctx: ImportContext, paper: Paper, outside: bool, progress: Progress) -> dict[str, Any]:
    """Descargar las imágenes y crear las cartas, en el orden de la lista. `outside` trae solo lo que quedó fuera."""
    lines = [x for x in deck.lines if x.outside == outside]
    skipped = [] if outside else [x for x in deck.lines if x.outside]
    assert isinstance(ctx.scryfall, Catalog)
    try:
        cards, changed = find(lines, ctx.scryfall)
    except (ScryfallError, requests.RequestException) as exc:
        raise UpstreamError(f"No se pudo consultar Scryfall. {exc}") from exc
    done = 0
    progress(0, len(lines))

    def download(job: tuple[Line, Card | None]) -> Any:
        nonlocal done
        line, card = job
        try:
            return card and scryfall_card_to_draft(card, ctx, 1, details(line))
        except CARD_ERRORS as exc:
            return exc
        finally:
            done += 1
            progress(done, len(lines))

    with ThreadPoolExecutor(6) as pool:
        drafts = list(pool.map(download, zip(lines, cards, strict=True)))
    items: list[Item] = []
    notes = []
    problems = [] if outside else list(deck.problems)
    for line, draft, other in zip(lines, drafts, changed, strict=True):
        label = line.name or line.id
        if draft is None:
            problems.append(dict(name=label, message="No está en Scryfall con ese nombre exacto.", line=line.n))
            continue
        if isinstance(draft, Exception):
            problems.append(dict(name=label, message=f"No se pudo traer la imagen. {draft}", line=line.n))
            continue
        if other:
            asked = " ".join(v for v in (line.set.upper() or line.set_name, line.number, line.lang) if v)
            used = f"{draft.source['set'].upper()} {draft.source['collector_number']}"
            notes.append(dict(name=draft.name, message=f"No existe en {asked or 'esa edición'}. Se usó {used}."))
        for rest in range(line.qty, 0, -MAX_QTY):
            items.append(Item(**draft.model_dump() | {"qty": min(rest, MAX_QTY), "paper": paper}))
    return dict(
        items=items,
        notes=notes,
        problems=problems,
        outside=[dict(name=x.name, qty=x.qty) for x in skipped],
        title=deck.title,
        kind=deck.kind,
    )


def details(line: Line) -> dict[str, Any]:
    data = dict(categories=line.categories, section=line.section, label=line.label, owned=line.owned)
    return {"type": "deck", **{k: v for k, v in data.items() if v}}
