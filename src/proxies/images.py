"""Preparación de imágenes: sangrado sintético, rotación, dorso genérico, chequeo de DPI."""

from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

MM_PER_INCH = 25.4


def mm_to_px(mm: float, dpi: float) -> int:
    return max(0, round(mm / MM_PER_INCH * dpi))


def effective_dpi(img_w_px: int, img_h_px: int, card_w_mm: float, card_h_mm: float) -> float:
    """DPI efectivo mínimo al imprimir la imagen al tamaño de carta dado."""
    return min(img_w_px / (card_w_mm / MM_PER_INCH), img_h_px / (card_h_mm / MM_PER_INCH))


def add_bleed(img: Image.Image, bleed_px: int) -> Image.Image:
    """Extiende la imagen replicando el píxel del borde (sin espejo: evita 'fantasmas' en bordes negros)."""
    if bleed_px <= 0:
        return img
    w, h = img.size
    b = bleed_px
    out = Image.new("RGB", (w + 2 * b, h + 2 * b))
    out.paste(img, (b, b))
    out.paste(img.crop((0, 0, w, 1)).resize((w, b)), (b, 0))
    out.paste(img.crop((0, h - 1, w, h)).resize((w, b)), (b, h + b))
    out.paste(img.crop((0, 0, 1, h)).resize((b, h)), (0, b))
    out.paste(img.crop((w - 1, 0, w, h)).resize((b, h)), (w + b, b))
    for (sx, sy), (dx, dy) in (
        ((0, 0), (0, 0)),
        ((w - 1, 0), (w + b, 0)),
        ((0, h - 1), (0, h + b)),
        ((w - 1, h - 1), (w + b, h + b)),
    ):
        out.paste(Image.new("RGB", (b, b), img.getpixel((sx, sy))), (dx, dy))
    return out


def prepare(
    path: Path,
    card_w_mm: float,
    card_h_mm: float,
    bleed_mm: float,
    rotate_deg: int = 0,
    jpeg_quality: int = 92,
    resample_dpi: int = 0,
    sharpen: int = 0,
) -> tuple[bytes, float]:
    """Devuelve (JPEG bytes listo para fpdf, DPI efectivo de la imagen original).

    `resample_dpi` > 0 remuestrea con Lanczos a exactamente esa resolución al tamaño de carta. CUPS
    rasteriza la L8180 a 360 ppp con `gs -dNOINTERPOLATE`: una imagen de ~298 ppp se escala por vecino
    más cercano y el texto sale escalonado. A 360 exactos el rasterizador copia píxel a píxel.
    `sharpen` > 0: máscara de enfoque (UnsharpMask) con esa intensidad en %, radio 1,5 px a 720 ppp
    (escalado a la resolución final). Devuelve nitidez a los bordes que suaviza el remuestreo.
    """
    img = Image.open(path).convert("RGB")
    # Orientación: si la imagen es apaisada y la carta vertical (planes de Planechase), enderezar.
    if (img.width > img.height) != (card_w_mm > card_h_mm):
        img = img.rotate(90, expand=True)
    dpi = effective_dpi(img.width, img.height, card_w_mm, card_h_mm)
    out_dpi = dpi
    if resample_dpi > 0:
        size = (mm_to_px(card_w_mm, resample_dpi), mm_to_px(card_h_mm, resample_dpi))
        if img.size != size:
            img = img.resize(size, Image.Resampling.LANCZOS)
        out_dpi = resample_dpi
    if sharpen > 0:
        img = img.filter(ImageFilter.UnsharpMask(radius=1.5 * out_dpi / 720, percent=sharpen, threshold=2))
    img = add_bleed(img, mm_to_px(bleed_mm, out_dpi))
    if rotate_deg:
        img = img.rotate(rotate_deg, expand=True)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=jpeg_quality, subsampling=0, dpi=(round(out_dpi), round(out_dpi)))
    return buf.getvalue(), dpi


@lru_cache(maxsize=256)
def prepare_cached(
    path: str, w: float, h: float, bleed: float, rot: int, q: int, dpi: int = 0, sharpen: int = 0
) -> tuple[bytes, float]:
    return prepare(Path(path), w, h, bleed, rot, q, dpi, sharpen)


def generic_back(card_w_mm: float, card_h_mm: float, out_dir: Path, dpi: int = 300, label: str = "PROXY") -> Path:
    """Dorso genérico generado una vez en `out_dir` (el dorso oficial de MTG no se distribuye)."""
    kind = "generic" if label == "PROXY" else label.lower()
    out = out_dir / f"back-{kind}-{card_w_mm:g}x{card_h_mm:g}.png"
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    w, h = mm_to_px(card_w_mm, dpi), mm_to_px(card_h_mm, dpi)
    img = Image.new("RGB", (w, h), (28, 24, 22))
    d = ImageDraw.Draw(img)
    m = mm_to_px(4, dpi)
    d.rectangle((m, m, w - m, h - m), outline=(120, 100, 70), width=mm_to_px(0.6, dpi))
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", mm_to_px(9, dpi))
    except OSError:
        font = ImageFont.load_default()
    tw, th = d.textbbox((0, 0), label, font=font)[2:]
    d.text(((w - tw) / 2, (h - th) / 2), label, fill=(190, 170, 130), font=font)
    img.save(out)
    return out
