"""Una página de PDF como imagen, con su tamaño real. Comparte el candado de PDFium con el resto."""

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from PIL import Image

from impresion.importers.grid import PDFIUM

MOST = 60_000_000  # píxeles: un póster grande baja de resolución en vez de agotar la memoria


def raster(data: bytes, dpi: float, page: int = 0) -> tuple[Image.Image, tuple[float, float]]:
    """Una página y su tamaño real en mm."""
    with PDFIUM:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            raise ValueError("No se pudo leer el PDF. Si tiene contraseña, quítasela primero.") from exc
        try:
            width, height = pdf[page].get_size()
            scale = min(dpi / 72, (MOST / (width * height)) ** 0.5)
            image: Image.Image = pdf[page].render(scale=scale).to_pil().convert("RGB")
        finally:
            pdf.close()
    return image, (width * 25.4 / 72, height * 25.4 / 72)
