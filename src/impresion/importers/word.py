"""Cartas dentro de un Word, en el orden del documento y con todas sus repeticiones.

Cada imagen se lee con su recorte, su giro y su tamaño en milímetros. Una imagen grande se trata como montaje en
cuadrícula. Lo que no tiene forma de carta se informa y no se importa.
"""

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass
from posixpath import normpath
from typing import Any
from xml.etree.ElementTree import Element, fromstring
from zipfile import BadZipFile, ZipFile

from PIL import Image, ImageStat

from impresion.importers.grid import detect
from proxies.importers.base import MAX_QTY, InvalidInputError
from proxies.models import Item, Paper, new_id
from proxies.store import ImageStore

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
PIC = "{http://schemas.openxmlformats.org/drawingml/2006/picture}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
VML = "{urn:schemas-microsoft-com:vml}"
EMU = 36000
CAPTION = re.compile(r"^(?P<name>.+?)\s+\((?P<set>[A-Za-z0-9]{2,6})\)\s+(?P<number>[\w★†-]+)")
MAX_TOTAL = 900_000_000


@dataclass(frozen=True)
class Picture:
    file: str
    crop: tuple[float, float, float, float]
    turn: int
    width: float
    height: float
    caption: str


def is_word(data: bytes) -> bool:
    if not data.startswith(b"PK"):
        return False
    try:
        with ZipFile(io.BytesIO(data)) as z:
            return "word/document.xml" in z.namelist()
    except BadZipFile:
        return False


def _walk(node: Element) -> Iterator[Element]:
    """Recorrer en orden sin repetir la copia de compatibilidad que Word guarda de algunas imágenes."""
    for child in node:
        if child.tag == MC + "Fallback" and any(True for _ in node.iter(W + "drawing")):
            continue
        yield child
        if child.tag not in (W + "drawing", W + "pict"):
            yield from _walk(child)


def pictures(root: Element, links: dict[str, str]) -> Iterator[Picture]:
    for node in _walk(root):
        if node.tag == W + "drawing":
            parts = list(node.iter(PIC + "pic"))
            extent, caption = node.find(f".//{WP}extent"), node.find(f".//{WP}docPr")
            for pic in parts:
                blip = pic.find(f".//{A}blip")
                file = links.get(blip.get(R + "embed", "") if blip is not None else "")
                if not file:
                    continue
                form = pic.find(f"{PIC}spPr/{A}xfrm")
                own = form.find(A + "ext") if form is not None else None
                size = own if len(parts) > 1 and own is not None else extent
                turn = round(int(form.get("rot", "0")) / 5_400_000) % 4 if form is not None else 0
                rect = pic.find(f".//{A}srcRect")
                sides = [int(rect.get(k, "0")) / 100_000 if rect is not None else 0.0 for k in "ltrb"]
                label = pic.find(f"{PIC}nvPicPr/{PIC}cNvPr")
                texts = [e.get(k, "") for e in (caption, label) if e is not None for k in ("descr", "title", "name")]
                w, h = (int(size.get(k, "0")) / EMU for k in ("cx", "cy")) if size is not None else (0.0, 0.0)
                known = next((t for t in texts if CAPTION.match(t)), "")
                yield Picture(file, (sides[0], sides[1], sides[2], sides[3]), turn, w, h, known)
        elif node.tag == W + "pict":
            for data in node.iter(VML + "imagedata"):
                if file := links.get(data.get(R + "id", "")):
                    yield Picture(file, (0, 0, 0, 0), 0, 0, 0, data.get("title", ""))


def paragraphs(root: Element) -> str:
    lines = []
    for p in root.iter(W + "p"):
        parts = [
            "\n" if n.tag == W + "br" else "\t" if n.tag == W + "tab" else n.text or ""
            for n in p.iter()
            if n.tag in (W + "t", W + "br", W + "tab")
        ]
        lines.append("".join(parts))
    return "\n".join(lines)


def png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB").save(buf, "PNG")
    return buf.getvalue()


def cut(im: Image.Image, pic: Picture) -> Image.Image:
    left, top, right, bottom = (max(0.0, v) for v in pic.crop)
    if any((left, top, right, bottom)):
        w, h = im.size
        im = im.crop((round(w * left), round(h * top), round(w * (1 - right)), round(h * (1 - bottom))))
    return im.rotate(-90 * pic.turn, expand=True) if pic.turn else im


def card_shape(w: float, h: float) -> bool:
    return min(w, h) > 0 and 0.6 <= min(w, h) / max(w, h) <= 0.82


def read_word(data: bytes, store: ImageStore, card: str, paper: Paper) -> tuple[list[Item], list[dict[str, Any]], str]:
    """(cartas, avisos, texto si el documento no tiene cartas como imagen)."""
    try:
        with ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            if sum(i.file_size for i in z.infolist()) > MAX_TOTAL:
                raise InvalidInputError("El Word ocupa demasiado. Divídelo en varios archivos.")
            root = fromstring(z.read("word/document.xml"))
            links = {}
            if "word/_rels/document.xml.rels" in names:
                for rel in fromstring(z.read("word/_rels/document.xml.rels")):
                    path = normpath("word/" + rel.get("Target", "")).removeprefix("word//")
                    path = path.lstrip("/")
                    if path in names:
                        links[rel.get("Id", "")] = path
            found = list(pictures(root, links))
            order: dict[Picture, int] = {}
            for pic in found:
                order[pic] = order.get(pic, 0) + 1
            items: list[Item] = []
            problems: list[dict[str, Any]] = []
            left = 0
            for pic, qty in order.items():
                made = convert(z.read(pic.file), pic, store, card, paper, problems)
                left += 0 if made else qty
                for item in made:
                    for rest in range(qty, 0, -MAX_QTY):
                        items.append(
                            item.model_copy(
                                update={
                                    "id": new_id(),
                                    "qty": min(rest, MAX_QTY),
                                }
                            )
                        )
    except (BadZipFile, KeyError, SyntaxError) as exc:
        raise InvalidInputError("El Word está dañado o tiene contraseña.") from exc
    if items and left:
        problems.append(dict(name=f"{left} imágenes", message="No tienen proporción de carta y se dejaron fuera."))
    return items, problems, "" if items else paragraphs(root)


def convert(
    data: bytes, pic: Picture, store: ImageStore, card: str, paper: Paper, problems: list[dict[str, Any]]
) -> list[Item]:
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except OSError, ValueError:
        problems.append(dict(name=pic.file.rsplit("/", 1)[-1], message="El formato de esa imagen no se puede leer."))
        return []
    crop = cut(im, pic)
    if min(crop.size) < 40:
        return []
    w, h = pic.width or 63.0, pic.height or 63.0 * crop.height / crop.width
    source: dict[str, Any] = {"type": "word", "mm": [round(w, 1), round(h, 1)]}
    if known := CAPTION.match(pic.caption):
        source |= {"set": known["set"].lower(), "collector_number": known["number"]}
    if max(w, h) <= 135 and min(w, h) <= 95:
        if not card_shape(crop.width, crop.height):
            return []
        try:
            ref = store.put(data if crop is im else png(crop))
        except ValueError:
            ref = store.put(png(crop))
        return [made(known["name"] if known else "Carta sin nombre", ref, w, h, card, paper, source)]
    cols, rows = detect(crop)
    if cols * rows == 1 or not card_shape(crop.width / cols, crop.height / rows):
        return []
    items = []
    cw, ch = crop.width / cols, crop.height / rows
    for i in range(cols * rows):
        x, y = (i % cols) * cw, (i // cols) * ch
        piece = crop.crop((round(x), round(y), round(x + cw), round(y + ch)))
        if ImageStat.Stat(piece.convert("L")).mean[0] > 254:
            continue
        spot = source | {"type": "grid", "cell": i + 1}
        items.append(made("Carta sin nombre", store.put(png(piece)), w / cols, h / rows, card, paper, spot))
    return items


def made(name: str, ref: Any, w: float, h: float, card: str, paper: Paper, source: dict[str, Any]) -> Item:
    """El tamaño del Word decide entre plano y carta. 63,5 × 88,9 mm se imprime como Magic."""
    if card in ("mtg", "oversized"):
        card = "oversized" if min(w, h) > 78 else "mtg"
    return Item(name=name, front=ref, card=card, oversized=card == "oversized", paper=paper, source=source)
