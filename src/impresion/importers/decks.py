"""Formatos de mazo: texto, CSV, MTGO, Cockatrice y EDHREC. Reglas fijas, sin red y sin adivinar nombres.

El formato se reconoce por el contenido. Cada lector devuelve `Deck`; `resolve.py` busca después las cartas.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any
from xml.etree.ElementTree import Element, ParseError, fromstring

from proxies.importers.base import InvalidInputError

LANGS = {
    "en": "en", "english": "en", "inglés": "en", "es": "es", "sp": "es", "spanish": "es", "español": "es",
    "fr": "fr", "french": "fr", "de": "de", "german": "de", "it": "it", "italian": "it", "pt": "pt",
    "portuguese": "pt", "portuguese (brazil)": "pt", "ja": "ja", "jp": "ja", "japanese": "ja", "ko": "ko",
    "kr": "ko", "korean": "ko", "ru": "ru", "russian": "ru", "zhs": "zhs", "cs": "zhs", "simplified chinese": "zhs",
    "chinese simplified": "zhs", "zht": "zht", "ct": "zht", "traditional chinese": "zht", "chinese traditional": "zht",
}  # fmt: skip
OUTSIDE = {"maybeboard", "maybe", "considering", "acquireboard"}
SECTIONS = OUTSIDE | {
    "about", "deck", "main", "mainboard", "maindeck", "main deck", "commander", "commanders", "companion", "side",
    "sideboard", "tokens", "token", "tokens & extras", "attractions", "stickers", "schemes", "planes", "planar deck",
    "signature spells", "creatures", "creature", "instants", "instant", "sorceries", "sorcery", "artifacts",
    "artifact", "enchantments", "enchantment", "planeswalkers", "planeswalker", "lands", "land", "battles", "battle",
    "spells", "other", "others",
}  # fmt: skip
_QTY = re.compile(r"^\*?\s*(?:SB:\s*)?(\d{1,4})\s*x?\s+(\S.*)$", re.I)
_SET = re.compile(r"^(?P<name>.+?)\s+\((?P<set>[A-Za-z0-9_]{2,8})\)(?:\s+(?P<number>[^\s*#\[\]^]+))?$")
_SET_FIRST = re.compile(r"^\[(?P<set>[A-Z0-9]{2,6})(?:[:#](?P<number>\w+))?\]\s+(?P<name>.+)$")


@dataclass
class Line:
    qty: int
    name: str
    set: str = ""
    number: str = ""
    id: str = ""  # Scryfall
    mtgo: int = 0
    set_name: str = ""
    lang: str = ""
    section: str = ""
    categories: list[str] = field(default_factory=list)
    label: str = ""
    owned: bool = False
    outside: bool = False
    n: int = 0


@dataclass
class Deck:
    kind: str
    lines: list[Line] = field(default_factory=list)
    problems: list[dict[str, Any]] = field(default_factory=list)
    title: str = ""
    table: list[list[str]] | None = None  # CSV sin encabezado reconocible: primeras filas para señalar columnas

    def problem(self, name: str, message: str, n: int = 0) -> None:
        self.problems.append(dict(name=name, message=message, line=n or None))


def heading(raw: str) -> str:
    """Nombre de sección sin adornos: `//Lands [36]`, `# Sideboard`, `Commander (1)`, `DECK:`."""
    text = re.sub(r"^(?://|#|~~|\*\*)\s*|(?:~~|\*\*)$", "", raw.strip())
    return re.sub(r"\s*(?:\([\d\s]*\)|\[[\d\s\-–]*\])\s*$", "", text).rstrip(": ").strip()


def is_outside(line: Line) -> bool:
    return any(c.lower() in OUTSIDE for c in [line.section, *line.categories[:1]])


def card_line(text: str, qty: int, section: str, n: int) -> Line:
    """Una carta en cualquiera de las variantes de texto. Quita primero los añadidos y deja nombre y edición."""
    line = Line(qty, "", section=section, n=n)
    if tag := re.search(r"\^([^^]*)\^", text):
        line.label = tag[1].rsplit(",", 1)[0].strip()
        text = text.replace(tag[0], " ")
    if first := _SET_FIRST.match(text):
        text = f"{first['name']} ({first['set']})" + (f" {first['number']}" if first["number"] else "")
    for bracket in re.findall(r"\[([^\]]*)\]", text):
        text = text.replace(f"[{bracket}]", " ")
        if bracket in LANGS:
            line.lang = LANGS[bracket]
            continue
        line.outside |= "{nodeck}" in bracket.lower()
        line.categories = [re.sub(r"\{\w+\}", "", c).strip() for c in bracket.split(",") if c.strip()]
    text = re.sub(r"\s\*[A-Z]{1,2}\*(?=\s|$)|\s<[^>]*>|\s#(?!CustomCard).*$", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    found = _SET.match(text)
    if found:
        line.name, line.set, line.number = found["name"], found["set"].lower(), found["number"] or ""
    else:
        line.name = text
    line.outside |= is_outside(line)
    return line


def read_text(text: str) -> Deck:
    deck = Deck("texto")
    rows = [(n, raw.strip()) for n, raw in enumerate(text.splitlines(), 1)]
    counted = any(_QTY.match(row) for _, row in rows)
    section, blank, unknown = "", True, []
    for i, (n, row) in enumerate(rows):
        if not row:
            blank = True
            continue
        if title := re.match(r"^(?://\s*NAME\s*:|\[deck title=)\s*(.*?)\]?$", row, re.I):
            deck.title = re.sub(r"\s+from deckstats\.net$", "", title[1])
            deck.kind = "EDHREC" if row[0] == "[" else deck.kind
            continue
        if tag := re.match(r"^\[(/?)([^\]]+)\]$", row):
            section = "" if tag[1] else tag[2]
            continue
        if section.lower() == "about" and row.lower().startswith("name "):
            deck.title = row[5:].strip()
            continue
        match = _QTY.match(row)
        if match:
            if "#CustomCard" in row:
                deck.problem(row, "Es una carta personalizada. Añade su imagen.", n)
            elif int(match[1]):
                area = "Sideboard" if row.upper().startswith("SB:") else section
                deck.lines.append(card_line(match[2], int(match[1]), area, n))
            blank = False
            continue
        name = heading(row)
        following = next((r for _, r in rows[i + 1 :] if r), "")
        if name.lower() in SECTIONS or row.startswith(("//", "#", "~~")) or row.endswith(":"):
            section = name
        elif not counted:
            deck.lines.append(card_line(row, 1, section, n))
        elif blank and _QTY.match(following):
            section = name
            unknown.append((n, row))
        else:
            deck.problem(row, f"Falta la cantidad. Escribe «1 {row}».", n)
        blank = False
    if len(unknown) == 1:
        # Un único título desconocido puede ser una carta sin cantidad: se avisa en lugar de perderla.
        n, row = unknown[0]
        deck.problem(row, f"Se tomó como título de sección. Si es una carta, escribe «1 {row}».", n)
    return deck


FIELDS = {
    "qty": "quantity count qty amount quantityx regularquantity numberofnonfoil",
    "foils": "numberoffoil foilquantity",
    "name": "name cardname card nombre carta",
    "set": "editioncode setcode set edition expansioncode",
    "set_name": "editionname setname expansion",
    "number": "collectornumber cardnumber number collectorsnumber cn",
    "id": "scryfallid scryfall",
    "lang": "language lang idioma",
    "section": "section board category boardtype deckpart",
    "extra": "secondarycategories",
    "label": "label tags tag",
    "mtgo": "mtgoid",
}
ALIASES = {alias: key for key, names in FIELDS.items() for alias in names.split()}
COLUMNS = {
    "": "Ignorar", "qty": "Cantidad", "name": "Nombre", "set": "Código de edición", "set_name": "Edición",
    "number": "Número", "id": "Scryfall ID", "lang": "Idioma", "section": "Categoría",
}  # fmt: skip
OWNED = {"own exact edition", "own different edition"}
FINISH = {"normal", "foil", "etched"}


def tabular(text: str) -> tuple[list[list[str]], bool] | None:
    """(filas, tiene encabezado) si el texto es una tabla; None si es una lista normal."""
    body = re.sub(r"^\ufeff?\"?sep=.\"?\r?\n", "", text.lstrip("\ufeff"), count=1)
    first = next((r for r in body.splitlines() if r.strip()), "")
    for delimiter in ",;\t|":
        if delimiter not in first:
            continue
        rows = [[c.strip() for c in row] for row in csv.reader(io.StringIO(body), delimiter=delimiter)]
        rows = [r for r in rows if any(r)]
        keys = [ALIASES.get(re.sub(r"[^a-z0-9]", "", c.lower()), "") for c in rows[0]]
        if "name" in keys or "id" in keys:
            return rows, True
        if _QTY.match(first):
            return None  # `1 Jace, Vileblin Prodigy` es una lista, no una tabla
        if len(rows) > 1 and all(len(r) >= 2 for r in rows[:20]):
            return rows, False
    return None


def guess(rows: list[list[str]]) -> list[str] | None:
    """Columnas de un CSV de Archidekt sin encabezado: cantidad, nombre y, si están, código, id y número."""
    if not all(re.fullmatch(r"\d{1,3}", r[0]) and re.search(r"[A-Za-z]{2}", r[1]) for r in rows):
        return None
    keys = ["qty", "name"]
    for column in range(2, max(map(len, rows))):
        values = [r[column] for r in rows if column < len(r) and r[column]]
        if values and all(re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", v) for v in values):
            keys.append("id")
        elif values and "set" not in keys and all(re.fullmatch(r"[a-z0-9]{3,5}", v) for v in values):
            keys.append("set" if any(re.search("[a-z]", v) for v in values) else "")
        else:
            keys.append("")
    return keys


def read_table(rows: list[list[str]], header: bool, columns: list[str] | None) -> Deck:
    deck = Deck("CSV")
    if columns:
        keys = columns
        rows = rows[1:] if header else rows
    elif header:
        clean = [re.sub(r"[^a-z0-9]", "", c.lower()) for c in rows[0]]
        keys = [ALIASES.get(c, "") for c in clean]
        # «Edition» es código en Moxfield y nombre en Deckbox o Cardsphere: decide el contenido.
        for i, name in enumerate(clean):
            sample = [r[i] for r in rows[1:] if i < len(r) and r[i]]
            if keys[i] == "set" and any(" " in v or len(v) > 6 for v in sample):
                keys[i] = "set_name"
            if name == "collectornumber" and sample and all(v.lower() in OWNED | {"not owned"} for v in sample):
                keys[i] = "owned"  # Archidekt titula así su columna Collection
        rows = rows[1:]
    else:
        guessed = guess(rows)
        if guessed is None:
            deck.table = [r[:24] for r in rows[:5]]
            return deck
        keys = guessed
    if "name" not in keys and "id" not in keys:
        raise InvalidInputError("Señala qué columna tiene el nombre de la carta.")
    for n, row in enumerate(rows, 2 if header else 1):
        data: dict[str, str] = {}
        for key, value in zip(keys, row, strict=False):
            if key and value:
                data.setdefault(key, value)
        qty = re.match(r"\d+", data.get("qty", "0" if "foils" in data else "1"))
        extra = re.match(r"\d+", data.get("foils", "0"))
        count = (int(qty[0]) if qty else 0) + (int(extra[0]) if extra else 0)
        if not data.get("name") and not data.get("id"):
            continue
        if not count:
            deck.problem(data.get("name", ""), "La cantidad es cero o no se entiende.", n)
            continue
        categories = [data["section"]] if data.get("section") else []
        categories += [c.strip() for c in data.get("extra", "").split(",") if c.strip()]
        label = data.get("label", "")
        mtgo = data.get("mtgo", "")
        line = Line(
            count,
            data.get("name", ""),
            data.get("set", "").lower(),
            data.get("number", ""),
            data.get("id", "").lower(),
            int(mtgo) if mtgo.isdigit() else 0,
            data.get("set_name", ""),
            LANGS.get(data.get("lang", "").lower(), ""),
            categories=categories,
            label="" if label.lower() in {"default", "null"} else label,
            owned=data.get("owned", "").lower() in OWNED,
            n=n,
        )
        line.outside = is_outside(line)
        deck.lines.append(line)
    return deck


def read_xml(text: str) -> Deck:
    try:
        root = fromstring(text)
    except ParseError as exc:
        raise InvalidInputError("El archivo XML está incompleto o dañado.") from exc
    if root.tag == "Deck":
        deck = Deck("MTGO")
        for n, card in enumerate(root.iter("Cards"), 1):
            number = card.get("CatID", "")
            area = "Sideboard" if card.get("Sideboard", "").lower() == "true" else ""
            _add(deck, card, "Quantity", Line(1, card.get("Name", ""), section=area, n=n), number)
        return deck
    if root.tag == "cockatrice_deck":
        deck = Deck("Cockatrice", title=root.findtext("deckname") or "")
        n = 0
        for zone in root.iter("zone"):
            area = {"main": "", "side": "Sideboard"}.get(zone.get("name", ""), zone.get("name", "").title())
            for card in zone.iter("card"):
                n += 1
                line = Line(1, card.get("name", ""), card.get("setShortName", "").lower(), section=area, n=n)
                line.number, line.id = card.get("collectorNumber", ""), card.get("uuid", "").lower()
                _add(deck, card, "number", line, "")
        return deck
    raise InvalidInputError("Ese XML no es un mazo de MTGO, Cockatrice ni MPC Autofill.")


def _add(deck: Deck, card: Element, key: str, line: Line, mtgo: str) -> None:
    amount = card.get(key, "1")
    if not amount.isdigit() or not int(amount) or not line.name:
        return deck.problem(line.name, "La cantidad o el nombre no se entienden.", line.n)
    line.qty, line.mtgo = int(amount), int(mtgo) if mtgo.isdigit() else 0
    deck.lines.append(line)


def read(text: str, columns: list[str] | None = None) -> Deck:
    """Reconocer el formato y leerlo. Una entrada vacía o ajena da un error que dice qué hacer."""
    text = text.lstrip("\ufeff").replace("\x00", "")
    if not text.strip():
        raise InvalidInputError("No hay nada que leer. Pega una lista o un enlace.")
    if text.lstrip().startswith("<"):
        deck = read_xml(text.strip())
    elif table := tabular(text):
        deck = read_table(*table, columns)
    else:
        deck = read_text(text)
    if not deck.lines and not deck.table and not deck.problems:
        raise InvalidInputError("No encontré cartas. Usa una por línea, por ejemplo «1 Sol Ring (CMM) 410».")
    if sum(line.qty for line in deck.lines) > 2000:
        raise InvalidInputError("La lista pasa de 2000 cartas. Divídela.")
    return deck


# ------------------------------------------------------------------ exportar

FORMATS = {"texto": "txt", "csv": "csv", "arena": "txt", "dek": "dek"}


def write(items: list[Any], kind: str) -> str:
    """Lista del proyecto en un formato conocido. Lo que no tiene edición sale solo con el nombre."""
    if kind == "csv":
        out = io.StringIO()
        table = csv.writer(out, lineterminator="\n")
        table.writerow(
            ["Quantity", "Name", "Edition code", "Collector number", "Category", "Secondary categories", "Label"]
            + ["Language", "Scryfall ID", "Paper"]
        )
        for i in items:
            s, tags = i.source, i.source.get("categories") or []
            table.writerow(
                [i.qty, i.name, s.get("set") or "", s.get("collector_number") or "", *(tags[:1] or [""])]
                + [",".join(tags[1:]), s.get("label") or "", s.get("lang", "en"), s.get("scryfall_id") or "", i.paper]
            )
        return out.getvalue()
    if kind == "dek":
        from xml.sax.saxutils import quoteattr

        rows = [
            f'  <Cards CatID="{i.source.get("mtgo_id") or 0}" Quantity="{i.qty}" '
            f'Sideboard="{str(i.source.get("section") == "Sideboard").lower()}" Name={quoteattr(front(i.name))} />'
            for i in items
        ]
        head = '<?xml version="1.0" encoding="utf-8"?>\n<Deck>\n  <NetDeckID>0</NetDeckID>\n'
        return head + "  <PreconstructedDeckID>0</PreconstructedDeckID>\n" + "\n".join(rows) + "\n</Deck>\n"
    lines: dict[str, list[str]] = {"Deck": [], "Sideboard": []}
    for i in items:
        code, number = i.source.get("set"), i.source.get("collector_number")
        edition = f" ({code.upper() if kind == 'arena' else code}) {number or ''}".rstrip() if code else ""
        if kind == "arena":
            area = "Sideboard" if i.source.get("section") == "Sideboard" else "Deck"
            lines[area].append(f"{i.qty} {front(i.name)}{edition}")
        else:
            tags = i.source.get("categories") or []
            lines["Deck"].append(f"{i.qty}x {i.name}{edition}" + (f" [{','.join(tags)}]" if tags else ""))
    if kind != "arena":
        return "\n".join(lines["Deck"]) + "\n"
    return "\n\n".join("\n".join([area, *rows]) for area, rows in lines.items() if rows) + "\n"


def front(name: str) -> str:
    """MTGO y Arena usan solo la primera cara de las cartas de dos caras."""
    return name.split(" // ")[0]
