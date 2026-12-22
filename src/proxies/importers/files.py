"""Archivos subidos (o carpeta con webkitdirectory) → items con dorsos emparejados por nombre.

role=front: cada imagen es un frente. role=back: se guardan como imágenes sueltas (para dorso común o por item).
role=auto: dorso si está bajo una carpeta back/ o su nombre acaba en -back, _back o .back; se empareja con el
frente de mismo nombre (sin -front/_front/.front) en la misma carpeta lógica. `back.png`/`back.jpg` fuera de back/
es el dorso compartido. `cards.txt` (`3 alpha.png`) fija cantidades.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ..models import ImageRef, ItemDraft
from ..presets import parse_card
from .base import ImportContext, ImportResult, register

MAX_QTY = 99
_IGNORED = {"thumbs.db", "desktop.ini"}
_SIDE_SUFFIX = re.compile(r"[-_.](front|back)$", re.I)
_SIDE_DIRS: dict[str, Literal["front", "back"]] = {"front": "front", "fronts": "front", "back": "back", "backs": "back"}


class UploadedFile(BaseModel):
    name: str = Field(min_length=1, max_length=1024)  # nombre o ruta relativa (webkitRelativePath)
    data: bytes


class FilesInput(BaseModel):
    files: list[UploadedFile]
    role: Literal["front", "back", "auto"] = "auto"
    card: str = "mtg"

    @field_validator("card")
    @classmethod
    def _card_known(cls, v: str) -> str:
        parse_card(v)
        return v


def parse_quantities(text: str) -> dict[str, int]:
    """`3 alpha.png` → {"alpha.png": 3, "alpha": 3} (claves en minúsculas)."""
    out: dict[str, int] = {}
    for line in text.splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) == 2 and parts[0].isdigit():
            name = parts[1].strip().lower()
            out[name] = int(parts[0])
            out.setdefault(PurePosixPath(name).stem, int(parts[0]))
    return out


def classify(path: PurePosixPath) -> tuple[Literal["front", "back", "shared"], str, str]:
    """(lado, clave de emparejado, nombre visible)."""
    dirs = [d.lower() for d in path.parts[:-1]]
    side_dirs = [_SIDE_DIRS[d] for d in dirs if d in _SIDE_DIRS]
    group = "/".join(d for d in dirs if d not in _SIDE_DIRS)
    m = _SIDE_SUFFIX.search(path.stem)
    name = path.stem[: m.start()] if m else path.stem
    key = f"{group}/{name.lower()}"
    if m:
        return ("back" if m.group(1).lower() == "back" else "front"), key, name
    if side_dirs:
        return side_dirs[-1], key, name
    if path.stem.lower() == "back":
        return "shared", key, name
    return "front", key, name


@register("files", FilesInput)
def import_files(data: FilesInput, ctx: ImportContext) -> ImportResult:
    result = ImportResult()
    qty: dict[str, int] = {}
    stored: list[tuple[PurePosixPath, ImageRef]] = []
    for f in sorted(data.files, key=lambda f: f.name.lower()):
        path = PurePosixPath(f.name.replace("\\", "/"))
        if path.name.lower() == "cards.txt":
            qty.update(parse_quantities(f.data.decode("utf-8", errors="replace")))
        elif path.name.startswith(".") or path.name.lower() in _IGNORED:
            continue
        else:
            try:
                stored.append((path, ctx.store.put(f.data)))
            except ValueError as e:
                result.error(str(e), ref=f.name)

    if data.role == "back":
        result.images = [ref for _, ref in stored]
        return result

    fronts: list[tuple[PurePosixPath, str, str, ImageRef]] = []
    backs: dict[str, tuple[PurePosixPath, ImageRef]] = {}
    shared: ImageRef | None = None
    for path, ref in stored:
        side, key, name = classify(path) if data.role == "auto" else ("front", "", path.stem)
        if side == "back":
            backs[key] = (path, ref)
        elif side == "shared":
            shared = ref
        else:
            fronts.append((path, key, name, ref))

    for path, key, name, ref in fronts:
        n = qty.get(path.name.lower(), qty.get(name.lower(), 1))
        if not 1 <= n <= MAX_QTY:
            result.error(f"cantidad {n} fuera de rango (1–{MAX_QTY}); se usa {min(max(n, 1), MAX_QTY)}", ref=str(path))
            n = min(max(n, 1), MAX_QTY)
        own = backs.pop(key, None)
        result.items.append(
            ItemDraft(
                name=name,
                qty=n,
                front=ref,
                back=own[1] if own else shared,
                card=data.card,
                source={"type": "file", "path": str(path), **({"back_path": str(own[0])} if own else {})},
            )
        )
    for path, _ in backs.values():
        result.error("dorso sin frente con el mismo nombre", ref=str(path))
    return result
