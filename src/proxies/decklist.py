"""Parser de decklists (Archidekt, Moxfield, MTGO, texto plano).

Formatos aceptados por línea:
    4 Lightning Bolt
    4x Lightning Bolt (2X2) 117
    1 Lightning Bolt (2X2) 117 *F*
    1x Lightning Bolt (2x2) 117 [Instant] ^Have,#37d67d^
    1 ./images/mi-carta.png            (imagen local)
    1 ./images/frente.png | ./images/dorso.png
Líneas vacías, '#', '//' y encabezados sin cantidad (Commander, Sideboard...) se ignoran.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_LINE = re.compile(
    r"""^\s*(?P<qty>\d+)\s*x?\s+(?P<rest>.+?)\s*$""",
    re.I,
)
# nombre codicioso: el set es el último "(XXX)", así "Imaginary Friends (Plane) (PSSC) 3" conserva el nombre
_SET = re.compile(r"""^(?P<name>.+)\s+\((?P<set>[A-Za-z0-9]{2,6})\)(?:\s+(?P<num>[\w★†\-]+))?(?P<tail>\s.*)?$""")
_IMG_EXT = {".png", ".jpg", ".jpeg", ".webp"}


@dataclass(frozen=True)
class Entry:
    qty: int
    name: str
    set_code: str | None = None
    collector_number: str | None = None
    local_front: Path | None = None
    local_back: Path | None = None

    @property
    def is_local(self) -> bool:
        return self.local_front is not None


def _strip_tail(name: str) -> str:
    # quita *F*, [Type], ^tags^, comentarios
    name = re.sub(r"\s*\*F\*\s*$", "", name)
    name = re.sub(r"\s*\[[^\]]*\]\s*", " ", name)
    name = re.sub(r"\s*\^[^^]*\^\s*", " ", name)
    return name.strip()


def parse_line(line: str, base: Path | None = None) -> Entry | None:
    raw = line.split("#", 1)[0].rstrip()
    if not raw.strip() or raw.lstrip().startswith("//"):
        return None
    m = _LINE.match(raw)
    if not m:
        return None  # encabezado de sección
    qty = int(m.group("qty"))
    rest = m.group("rest")

    if "|" in rest or Path(rest.split()[0]).suffix.lower() in _IMG_EXT:
        parts = [p.strip() for p in rest.split("|")]
        front = Path(parts[0])
        back = Path(parts[1]) if len(parts) > 1 and parts[1] else None
        if base is not None:
            front = front if front.is_absolute() else base / front
            if back is not None and not back.is_absolute():
                back = base / back
        return Entry(qty, front.stem, local_front=front, local_back=back)

    rest = _strip_tail(rest)
    s = _SET.match(rest)
    if s:
        return Entry(
            qty,
            s.group("name").strip(),
            s.group("set").lower(),
            s.group("num"),
        )
    return Entry(qty, rest)


def parse_decklist(text: str, base: Path | None = None) -> list[Entry]:
    entries: list[Entry] = []
    for line in text.splitlines():
        e = parse_line(line, base)
        if e is not None:
            entries.append(e)
    return entries


def load_decklist(path: Path) -> list[Entry]:
    return parse_decklist(path.read_text(encoding="utf-8"), base=path.parent)
