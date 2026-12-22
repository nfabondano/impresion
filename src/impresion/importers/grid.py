"""Páginas de un PDF, o montajes de un Word, recortadas con la cuadrícula que confirma el usuario."""

import io
import re
import threading
from zipfile import BadZipFile, ZipFile

import pypdfium2 as pdfium
from PIL import Image, ImageStat

from proxies.models import Item

PDFIUM = threading.Lock()  # la biblioteca no admite llamadas simultáneas


def rasters(data, dpi=300):
    """Cada página como imagen RGB, sin programas externos."""
    with PDFIUM:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            raise ValueError("No se pudo abrir el PDF. Puede estar dañado o tener contraseña.") from exc
        total = len(pdf)
    try:
        if total > 100:
            raise ValueError("Divide el PDF en documentos de hasta 100 páginas.")
        for n in range(total):
            with PDFIUM:
                page = pdf[n]
                picture = page.render(scale=dpi / 72).to_pil().convert("RGB")
                page.close()
            yield picture
    finally:
        with PDFIUM:
            pdf.close()


def pages(data):
    if data.startswith(b"%PDF"):
        yield from rasters(data)
    else:
        try:
            with ZipFile(io.BytesIO(data)) as z:
                names = sorted(
                    (f for f in z.namelist() if re.fullmatch(r"word/media/image\d+\.(?:png|jpe?g)", f, re.I)),
                    key=lambda f: int(re.search(r"\d+", f)[0]),
                )
                if not names or sum(z.getinfo(f).file_size for f in names) > 300_000_000:
                    raise ValueError("Usa un DOCX con imágenes de cuadrículas de hasta 300 MB.")
                for f in names:
                    yield Image.open(io.BytesIO(z.read(f)))
        except BadZipFile as e:
            raise ValueError("Se esperaba PDF o DOCX.") from e


def detect(im: Image.Image) -> tuple[int, int]:
    gray = im.convert("L")

    def axis(sample):
        # Buscar franjas blancas o grises que separen dos piezas con contenido.
        sample = sample.resize((sample.width, 64))
        bands = []
        start = None
        for x in range(sample.width):
            strip = sample.crop((x, 0, x + 1, 64))
            lo, hi = strip.getextrema()
            blank = lo > 235 or (hi - lo < 8 and lo > 90)
            if not blank and start is None:
                start = x
            if blank and start is not None:
                if x - start > sample.width * 0.08:
                    bands.append((start, x))
                start = None
        if start is not None and sample.width - start > sample.width * 0.08:
            bands.append((start, sample.width))
        return bands

    xs, ys = axis(gray), axis(gray.transpose(Image.Transpose.TRANSPOSE))
    if xs and ys and len(xs) * len(ys) > 1:
        return len(xs), len(ys)
    return (3, 3) if im.width > 1500 and im.height > 2000 else (1, 1)


def extract(data, store, cols=0, rows=0, margin_x=0, margin_y=0, gap=0, card="mtg", inspect=False, paper="glossy"):
    items = []
    for n, im in enumerate(pages(data), 1):
        a, b = detect(im)
        c, r = cols or a, rows or b
        if inspect:
            thumb = im.copy()
            thumb.thumbnail((500, 700))
            buf = io.BytesIO()
            thumb.save(buf, "PNG")
            import base64

            return dict(
                cols=c, rows=r, width=im.width, height=im.height, preview=base64.b64encode(buf.getvalue()).decode()
            )
        w = (im.width - 2 * margin_x - gap * (c - 1)) / c
        h = (im.height - 2 * margin_y - gap * (r - 1)) / r
        if min(w, h) < 20:
            raise ValueError("Reduce el margen o la cantidad de casillas.")
        for i in range(c * r):
            x = margin_x + (i % c) * (w + gap)
            y = margin_y + (i // c) * (h + gap)
            crop = im.crop(tuple(round(v) for v in (x, y, x + w, y + h)))
            if ImageStat.Stat(crop.convert("L")).mean[0] > 254:
                continue
            buf = io.BytesIO()
            crop.save(buf, "PNG")
            items.append(
                Item(
                    name="Carta sin nombre",
                    card=card,
                    paper=paper,
                    front=store.put(buf.getvalue()),
                    source=dict(type="grid", page=n, cell=i + 1),
                )
            )
    if not items:
        raise ValueError("No se encontraron piezas.")
    return items
