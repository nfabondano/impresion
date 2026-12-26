"""Una sola entrada para todo: enlaces, listas, archivos de mazo, Word e imágenes, mezclados o no."""

from collections.abc import Callable
from typing import Any

from impresion.domain.design import is_toml
from impresion.importers.decks import COLUMNS, Deck, read
from impresion.importers.links import is_link, read_link
from impresion.importers.resolve import build
from impresion.importers.word import is_word, read_word
from impresion.importers.written import read_deck
from proxies.importers.base import ImportContext, InvalidInputError, UpstreamError
from proxies.importers.files import FilesInput, UploadedFile, import_files
from proxies.importers.image_url import UrlInput, import_url
from proxies.importers.mpcfill import MpcfillInput, import_mpcfill
from proxies.models import Item, Paper

MAGIC_BYTES = (b"\x89PNG", b"\xff\xd8\xff", b"RIFF")


def decode(data: bytes) -> str:
    for encoding in ("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise InvalidInputError("Ese archivo no es una lista, una imagen, un PDF ni un Word.")


def gather(
    ctx: ImportContext,
    card: str,
    text: str = "",
    files: list[tuple[str, bytes]] | None = None,
    paper: Paper = "glossy",
    columns: list[str] | None = None,
    outside: bool = False,
    progress: Callable[[int, int], None] = lambda done, total: None,
    sheet: str = "198x285",
) -> dict[str, Any]:
    out: dict[str, Any] = dict(items=[], notes=[], problems=[], outside=[], grids=[], table=None, title="", kind="")
    images: list[UploadedFile] = []

    def draft(result: Any) -> None:
        out["items"] += [Item(**d.model_dump() | {"paper": paper}) for d in result.items]
        out["problems"] += [dict(name=e.ref or "", message=e.message, line=e.line) for e in result.errors]

    def deck(value: Deck) -> None:
        if value.table:
            out["table"] = dict(rows=value.table, columns=COLUMNS)
            return
        found = build(value, ctx, paper, outside, progress)
        for key in ("items", "notes", "problems", "outside"):
            out[key] += found[key]
        out["title"] = out["title"] or found["title"]
        out["kind"] = out["kind"] or found["kind"]

    def written(value: str) -> None:
        rows = [r.strip() for r in value.splitlines() if r.strip()]
        if rows and all(is_link(r) for r in rows):
            for row in rows:
                if (found := read_link(row, ctx.http)) is not None:
                    deck(found)
                elif not outside:
                    url = row if "://" in row else "https://" + row
                    try:
                        draft(import_url(UrlInput(url=url, card=card), ctx))
                    except (InvalidInputError, UpstreamError) as exc:
                        raise InvalidInputError(
                            "No reconozco un mazo ni una imagen en ese enlace. Exporta la lista y pégala aquí."
                        ) from exc
        elif is_toml(value):
            if not outside:
                title, items = read_deck(ctx.store, value, sheet, paper, progress)
                out["items"] += items
                out["title"] = out["title"] or title
        elif "<order>" in value[:400]:
            draft(import_mpcfill(MpcfillInput(xml=value, card=card), ctx))
        else:
            deck(read(value, columns))

    if text.strip():
        written(text)
    for name, data in files or []:
        short = name.replace("\\", "/").rsplit("/", 1)[-1]
        if short.startswith((".", "~$")) or short.lower() in ("thumbs.db", "desktop.ini"):
            continue
        try:
            if data.startswith(MAGIC_BYTES) or short.lower() == "cards.txt":
                images.append(UploadedFile(name=name, data=data))
            elif data.startswith(b"%PDF"):
                out["grids"].append(name)
            elif is_word(data):
                items, problems, words = read_word(data, ctx.store, card, paper)
                out["items"] += items
                out["problems"] += problems
                out["title"] = out["title"] or short.rsplit(".", 1)[0]
                if not items:
                    written(words)
            elif data.startswith((b"PK", b"\xd0\xcf\x11\xe0")):
                raise InvalidInputError("Guárdalo como .docx o exporta la lista como CSV.")
            else:
                written(decode(data))
        except (InvalidInputError, UpstreamError, ValueError) as exc:
            if len(files or []) == 1 and not out["items"]:
                raise
            out["problems"].append(dict(name=short, message=str(exc)))
    if images and not outside:
        draft(import_files(FilesInput(files=images, role="auto", card=card), ctx))
    return out
