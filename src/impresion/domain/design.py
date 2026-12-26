"""Cartas y tableros escritos: qué dicen. No sabe cómo se dibujan (`layout/compose.py`).

El contenido es texto con marcas sencillas, una por línea:

    # Título          empieza un recuadro. «#!» en rojo, «#+» en verde. «# Título | nota»
    - punto           viñeta
    [ ] opción        casilla para marcar
    ___ Fecha         línea para escribir
    | 1 | 2 | *3 |    fila de casillas. «*» la resalta y «~» deja un hueco
    ---               en un tablero, los recuadros siguientes van en otra fila
    **negrita**       dentro de cualquier texto
"""

import tomllib
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from proxies.presets import parse_card

Theme = Literal["neutro", "azul", "rojo", "verde", "claro"]
Kind = Literal["carta", "tablero", "dorso"]
SHEET = "hoja"  # tamaño que se resuelve con el papel elegido


class Design(BaseModel, allow_inf_nan=False):
    kind: Kind = "carta"
    title: str = Field(default="", max_length=200)
    subtitle: str = Field(default="", max_length=200)
    mark: str = Field(default="", max_length=4)
    theme: Theme = "neutro"
    text: str = Field(default="", max_length=20_000)
    foot: str = Field(default="", max_length=200)
    size: float = Field(default=11, ge=5, le=24)  # cuerpo máximo en puntos: si no cabe, se reduce


@dataclass
class Section:
    title: str = ""
    note: str = ""
    tone: Literal["", "rojo", "verde"] = ""
    lines: list[tuple[Literal["p", "li", "box", "line"], str]] = field(default_factory=list)
    cells: list[str] = field(default_factory=list)


@dataclass
class Written:
    """Una carta leída de un archivo, lista para dibujar."""

    name: str
    front: Design
    back: Design | None
    card: str
    qty: int
    deck: str


def parse(text: str) -> list[list[Section]]:
    """Filas de recuadros. Cada `---` empieza una fila nueva."""
    rows: list[list[Section]] = [[]]
    current: Section | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line == "---":
            rows.append([])
            current = None
            continue
        if line.startswith("#"):
            tone: Literal["", "rojo", "verde"] = "rojo" if line[1:2] == "!" else "verde" if line[1:2] == "+" else ""
            title, _, note = line[2 if tone else 1 :].partition("|")
            current = Section(title.strip(), note.strip(), tone)
            rows[-1].append(current)
            continue
        if current is None:
            current = Section()
            rows[-1].append(current)
        if line.startswith("|") and line.endswith("|") and len(line) > 1:
            current.cells += [c.strip() for c in line[1:-1].split("|")]
        elif line.startswith(("- ", "• ")):
            current.lines.append(("li", line[2:].strip()))
        elif line.startswith("[ ]"):
            current.lines.append(("box", line[3:].strip()))
        elif line.startswith("___"):
            current.lines.append(("line", line.lstrip("_").strip()))
        else:
            current.lines.append(("p", line))
    return [row for row in rows if row]


# ------------------------------------------------------------------ mazos en TOML

SIZES = {"normal": "65x100", "grande": "103x128", "a4": SHEET, "hoja": SHEET}
THEMES: dict[str, Theme] = {"I": "azul", "II": "rojo"}


def is_toml(text: str) -> bool:
    return any(line.strip() == "[mazo]" for line in text.splitlines()[:40])


def flat(value: Any) -> str:
    """Un dato en una sola línea: un salto dentro de un campo no debe crear marcas."""
    return " ".join(str(value).split())


def section(data: dict[str, Any], mark: str = "#") -> str:
    out = [f"{mark} {flat(data.get('titulo', ''))}" + (f" | {flat(data['nota'])}" if data.get("nota") else "")]
    out += [flat(data["texto"])] if data.get("texto") else []
    for key, sign in (("puntos", "-"), ("casillas", "[ ]"), ("lineas", "___")):
        out += [f"{sign} {flat(x)}" for x in data.get(key, [])]
    if cells := data.get("celdas"):
        out.append("| " + " | ".join("~" if c == "" else flat(c) for c in cells) + " |")
    return "\n".join(out)


def content(data: dict[str, Any]) -> str:
    parts = [section({"titulo": "Amenaza", "texto": data["amenaza"]}, "#!")] if data.get("amenaza") else []
    parts += [section({"titulo": "Fortuna", "texto": data["fortuna"]}, "#+")] if data.get("fortuna") else []
    parts += [str(data["contenido"]).strip()] if data.get("contenido") else []
    parts += [section(s) for s in data.get("secciones", [])]
    rows = ["\n---\n".join(section(p) for p in data["pistas"])] if data.get("pistas") else []
    rows += ["\n\n".join(section(s) for s in row) for row in data.get("filas", [])]
    return "\n\n".join(parts + (["\n---\n".join(rows)] if rows else []))


def theme(value: Any) -> Theme:
    name = str(value or "neutro")
    return Design.model_validate({"theme": THEMES.get(name, name)}).theme


def read_toml(text: str) -> tuple[str, list[Written]]:
    """Mazo escrito en TOML: `[mazo]`, `[mazo.dorso]` opcional y una tabla `[[carta]]` por carta."""
    try:
        data = tomllib.loads(text)
        head = data["mazo"]
        deck = flat(head["nombre"])
        size = str(head.get("tamano", "normal"))
        card = SIZES.get(size, size)
        if card != SHEET:
            parse_card(card)
        behind = head.get("dorso")
        back = (
            Design(
                kind="dorso",
                title=flat(behind.get("titulo", "")),
                subtitle=flat(behind.get("subtitulo", "")),
                mark=flat(behind.get("marca", "")),
                theme=theme(behind.get("fondo")),
            )
            if behind
            else None
        )
        cards = []
        for entry in data.get("carta", []):
            code = flat(entry.get("id", ""))
            mark = flat(entry.get("marca", entry.get("etapa", "")))
            board = card == SHEET or bool(entry.get("pistas"))
            front = Design(
                kind="tablero" if board else "carta",
                title=flat(entry.get("titulo", "")),
                subtitle=flat(entry.get("subtitulo", "")),
                mark=mark,
                theme=theme(entry.get("fondo", entry.get("etapa"))),
                text=content(entry),
                foot=" · ".join(x for x in (flat(head.get("pie", "")), code) if x),
                size=entry.get("cuerpo", 9 if board or mark else 7.4),
            )
            cards.append(Written(front.title or code or deck, front, back, card, int(entry.get("cantidad", 1)), deck))
    except (tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"No se pudo leer el mazo: {exc}") from exc
    if not cards:
        raise ValueError("El mazo no tiene cartas.")
    return deck, cards
