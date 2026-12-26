"""Partir un tablero o un póster en piezas que caben en el papel, con solape para pegarlas."""

import io
from dataclasses import dataclass
from math import ceil

from PIL import Image, ImageDraw, ImageFont, ImageOps

from impresion.domain.profiles import Profile
from impresion.images.raster import raster
from impresion.layout.compose import FONTS

DPI = 300
EDGE = 6  # mm por lado: margen de la hoja más el sangrado
STRIP = 4.0  # franja blanca para la autoría
MOST = 64


def area(profile: Profile) -> tuple[int, int]:
    """La mayor pieza que entra en una hoja, en mm."""
    return int(profile.width - 2 * EDGE), int(profile.height - 2 * EDGE)


@dataclass
class Split:
    sheet: Image.Image
    size: tuple[float, float]  # mm del original
    scale: float
    cols: int
    rows: int
    boxes: list[tuple[int, int, int, int]]  # píxeles del original
    credit: str = ""

    @property
    def piece(self) -> tuple[float, float]:
        """Tamaño impreso de cada pieza, en mm."""
        left, top, right, bottom = self.boxes[0]
        mm = self.size[0] / self.sheet.width * self.scale
        return round((right - left) * mm, 1), round((bottom - top) * mm + STRIP * bool(self.credit), 1)

    def pieces(self) -> list[bytes]:
        out = []
        for n, box in enumerate(self.boxes, 1):
            im = self.sheet.crop(box)
            if self.credit:
                dots = im.width / self.piece[0]
                full = Image.new("RGB", (im.width, im.height + round(STRIP * dots)), "white")
                full.paste(im)
                font = ImageFont.truetype(str(FONTS / "BarlowCondensed-SemiBold.ttf"), round(2.6 * dots))
                text = f"{self.credit} · {n} de {len(self.boxes)} · pegar por el solape"
                ImageDraw.Draw(full).text((round(2 * dots), im.height + round(0.4 * dots)), text, "#444444", font)
                im = full
            buf = io.BytesIO()
            im.save(buf, "PNG", dpi=(im.width / self.piece[0] * 25.4,) * 2)
            out.append(buf.getvalue())
        return out


def spans(length: int, count: int, overlap: float) -> list[tuple[int, int]]:
    """Tramos iguales que comparten `overlap` con el vecino."""
    each = (length + overlap * (count - 1)) / count
    return [(round(n * (each - overlap)), round(n * (each - overlap)) + round(each)) for n in range(count)]


def split(data: bytes, page: tuple[float, float], sheets: int, overlap: float, credit: str = "") -> Split:
    """`sheets` hojas a lo largo, reduciendo lo necesario. Con 0, tamaño real y las hojas que hagan falta."""
    if data.startswith(b"%PDF"):
        im, (w, h) = raster(data, DPI)
    else:
        opened = Image.open(io.BytesIO(data))
        dpi = float(opened.info.get("dpi", (DPI,))[0])
        im = ImageOps.exif_transpose(opened).convert("RGB")
        dpi = dpi if dpi >= 30 else DPI
        w, h = im.width * 25.4 / dpi, im.height * 25.4 / dpi
    credit = " ".join(credit.split())
    strip = STRIP * bool(credit)
    best: tuple[tuple[float, float], int, int, float] | None = None
    for pw, ph in (page, page[::-1]):
        ph -= strip
        if sheets:
            cols, rows = (sheets, 1) if w >= h else (1, sheets)
            # El solape se mide en el papel, después de reducir.
            scale = min(1, (cols * pw - (cols - 1) * overlap) / w, (rows * ph - (rows - 1) * overlap) / h)
        else:
            cols, rows = (max(1, ceil((side - overlap - 0.05) / (room - overlap))) for side, room in ((w, pw), (h, ph)))
            scale = 1
        score = (-scale, cols * rows)
        if best is None or score < best[0]:
            best = score, cols, rows, scale
    assert best is not None
    _, cols, rows, scale = best
    if cols * rows > MOST:
        raise ValueError(f"A tamaño real ocupa {cols * rows} hojas. Elige un número de hojas para reducirlo.")
    px = im.width / w / scale * overlap
    boxes = [
        (left, top, min(right, im.width), min(bottom, im.height))
        for top, bottom in spans(im.height, rows, px)
        for left, right in spans(im.width, cols, px)
    ]
    return Split(im, (w, h), scale, cols, rows, boxes, credit)
