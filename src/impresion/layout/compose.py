"""Dibujar una carta o un tablero escritos. Mismo texto, misma imagen: sin azar ni programas externos."""

import random
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import TTFFont
from fpdf.pattern import RadialGradient
from PIL import Image

from impresion.domain.design import Design, Section, parse
from impresion.images.raster import raster
from proxies.presets import parse_card

FONTS = Path(__file__).parents[1] / "fonts"
DPI = 360
SMALLEST = 5.5  # puntos: por debajo no se lee impreso
PT = 25.4 / 72
INK, EDGE, PAPER, PAPER_EDGE, STRONG = "#24190f", "#3a2c1c", "#e6d8b8", "#c9b68d", "#c9b98f"
CREAM = "#f1e6c9"
TONES = {"": "#5a2a14", "rojo": "#7d1f17", "verde": "#2f5a2a"}


@dataclass(frozen=True)
class Look:
    """Fondo de tres tonos y color de lo que va sobre él."""

    back: tuple[str, str, str]
    title: str = CREAM
    soft: str = "#cbbfa4"
    frame: str = "#a89d85"


LOOKS = {
    "neutro": Look(("#5a5348", "#2e2a25", "#171513")),
    "azul": Look(("#5d7686", "#2b3a45", "#141c22")),
    "rojo": Look(("#7c3a34", "#3f1b1a", "#1a0c0c")),
    "verde": Look(("#55704f", "#28382a", "#121a13")),
    "claro": Look(("#ffffff", "#ffffff", "#ffffff"), INK, "#6b5a45", "#8d7d63"),
}


class Tight(ValueError):
    """El contenido no cabe con este tamaño de letra."""


class Sheet(FPDF):
    def __init__(self, width: float, height: float) -> None:
        super().__init__(unit="mm", format=(width, height))
        self.set_creation_date(datetime(2026, 1, 1, tzinfo=UTC))
        self.set_auto_page_break(False)
        for name, style, file in (
            ("texto", "", "Barlow-Regular"),
            ("texto", "B", "Barlow-Bold"),
            ("estrecha", "", "BarlowCondensed-SemiBold"),
            ("titulo", "", "ChakraPetch-Bold"),
        ):
            self.add_font(name, style, FONTS / f"{file}.ttf")
        self.add_page()

    def pen(self, family: str, size: float, color: str = INK, spacing: float = 0, style: str = "") -> None:
        self.set_font(family, style, size)
        self.set_char_spacing(size * spacing)
        self.set_text_color(color)

    def wide(self, text: str) -> float:
        # El espacio añadido tras la última letra no ocupa.
        return float(self.get_string_width(text)) - self.char_spacing * PT * bool(text)

    def wrap(self, text: str, width: float) -> list[str]:
        """Líneas que caben. Una palabra más larga que la línea se parte."""
        lines: list[str] = []
        current = ""
        for word in text.split():
            while self.wide(word) > width and len(word) > 1:
                cut = next(n for n in range(len(word) - 1, 0, -1) if n == 1 or self.wide(word[:n]) <= width)
                if current:
                    lines.append(current)
                    current = ""
                lines.append(word[:cut])
                word = word[cut:]
            joined = f"{current} {word}".strip()
            if current and self.wide(joined) > width:
                lines.append(current)
                joined = word
            current = joined
        return [*lines, current] if current else lines

    def centered(self, text: str, y: float) -> None:
        self.text((self.w - self.wide(text)) / 2, y, text)


Word = tuple[str, bool]


def words(text: str) -> Iterator[Word]:
    for n, part in enumerate(text.split("**")):
        for word in part.split():
            yield word, n % 2 == 1


def paragraph(pdf: Sheet, text: str, size: float, width: float) -> list[list[Word]]:
    """Líneas de palabras con su negrita."""
    lines: list[list[Word]] = [[]]
    used = 0.0
    for word, bold in words(text):
        pdf.pen("texto", size, style="B" if bold else "")
        gap = pdf.wide(" ") if lines[-1] else 0
        for n, piece in enumerate(pdf.wrap(word, width)):
            length = pdf.wide(piece)
            if lines[-1] and (n or used + gap + length > width):
                lines.append([])
                used = gap = 0
            lines[-1].append((piece, bold))
            used += gap + length
    return lines


@dataclass
class Scale:
    """Medidas en mm de una carta concreta."""

    width: float
    height: float
    board: bool
    body: float

    @property
    def pad(self) -> float:
        return 9 if self.board else 3.2 * self.small

    @property
    def small(self) -> float:
        """Reducir márgenes y títulos en cartas más estrechas que una de Magic."""
        return min(1, self.width / 63)

    @property
    def inner(self) -> float:
        return self.width - 2 * self.pad

    @property
    def title(self) -> float:
        return 22 if self.board else (13 if self.width >= 80 else 11.5) * self.small

    @property
    def gap(self) -> float:
        return 4 if self.board else 1.6 * self.small


def box(pdf: Sheet, section: Section, scale: Scale, x: float, y: float, width: float, draw: bool) -> float:
    """Escribir un recuadro. Devuelve su alto; con `draw=False` solo mide."""
    side, top = (4, 3) if scale.board else (2.8 * scale.small, 2.4 * scale.small)
    size, step = scale.body, scale.body * 1.22 * PT
    inner, at = width - 2 * side, y + top
    heading = size * 1.08
    if section.title:
        pdf.pen("estrecha", heading, TONES[section.tone], 0.06)
        for line in pdf.wrap(section.title.upper(), inner):
            if draw:
                pdf.text(x + side, at + heading * 0.95 * PT, line)
            at += heading * 1.22 * PT
    for kind, text in section.lines:
        indent = {"li": size * 0.42, "box": size * 0.5}.get(kind, 0) * (1 if kind == "p" else 1.05)
        at += 0.6 if kind == "p" else 0.7
        if kind == "line":
            at += max(size * 0.62, 5)
            if draw:
                pdf.pen("estrecha", size * 0.88, TONES[""], 0.06)
                pdf.text(x + side, at - 0.6, text.upper())
                pdf.set_draw_color(EDGE)
                pdf.set_line_width(0.25)
                pdf.line(x + side, at, x + side + inner, at)
            continue
        written = paragraph(pdf, text, size, inner - indent)
        if draw and kind == "li":
            pdf.set_fill_color(INK)
            dot = size * 0.055
            pdf.circle(x + side + indent - size * 0.17, at + step * 0.53, dot, style="F")
        if draw and kind == "box":
            edge = size * 0.36
            pdf.set_fill_color("#f8f2e2")
            pdf.set_draw_color(EDGE)
            pdf.set_line_width(0.3)
            pdf.rect(x + side, at + (step - edge) / 2, edge, edge, style="DF")
        for run in written:
            if draw:
                left = x + side + indent
                for word, bold in run:
                    pdf.pen("texto", size, style="B" if bold else "")
                    pdf.text(left, at + size * 0.95 * PT, word)
                    left += pdf.wide(word) + pdf.wide(" ")
            at += step
    return at + top - y


def track(pdf: Sheet, section: Section, scale: Scale, look: Look, x: float, y: float, draw: bool) -> float:
    """Fila de casillas a todo el ancho, con su rótulo encima."""
    size = scale.body * 1.05
    top = y
    if section.title or section.note:
        pdf.pen("estrecha", size, look.title, 0.1)
        label = section.title.upper()
        after = x + pdf.wide(label) + 1.6
        if draw:
            pdf.text(x, y + size * PT, label)
            if section.note:
                pdf.pen("estrecha", size * 0.85, look.soft, 0.02)
                pdf.text(after, y + size * PT, ("· " if label else "") + section.note)
        y += size * 1.45 * PT
    cell = scale.inner / len(section.cells)
    tall = 11 if scale.board else min(9, max(5, cell))
    if draw:
        number = min(11.0 if scale.board else 9.0, cell / PT * 0.62)
        for n, text in enumerate(section.cells):
            if text == "~":
                continue
            pdf.set_fill_color(STRONG if text.startswith("*") else PAPER)
            pdf.set_draw_color(EDGE)
            pdf.set_line_width(0.3)
            pdf.rect(x + n * cell, y, cell, tall, style="DF")
            value = text.lstrip("*")
            pdf.pen("titulo", number)
            fit = min(number, number * (cell - 1) / max(pdf.wide(value), 0.1))
            pdf.pen("titulo", fit)
            pdf.text(x + n * cell + (cell - pdf.wide(value)) / 2, y + tall / 2 + fit * 0.35 * PT, value)
    return y + tall - top


def parchment(pdf: Sheet, x: float, y: float, w: float, h: float, seed: int, torn: bool) -> None:
    """Recuadro claro. En las cartas, con el borde rasgado."""
    pdf.set_draw_color(EDGE)
    pdf.set_line_width(0.35)
    if not torn:
        pdf.set_fill_color(PAPER)
        pdf.rect(x, y, w, h, style="DF")
        return
    luck = random.Random(seed)
    tooth, points = 0.9, []

    def steps(length: float) -> Iterator[float]:
        at = 0.0
        while at < length:
            yield at
            at += luck.uniform(1.5, 3)

    points += [(x + a, y + luck.uniform(0, tooth)) for a in steps(w)]
    points += [(x + w - luck.uniform(0, tooth), y + a) for a in steps(h)]
    points += [(x + w - a, y + h - luck.uniform(0, tooth)) for a in steps(w)]
    points += [(x + luck.uniform(0, tooth), y + h - a) for a in steps(h)]
    middle = x + w / 2, y + h * 0.45
    glow = RadialGradient(*middle, 0, *middle, max(w, h) * 0.75, [PAPER, PAPER_EDGE], extend_after=True)
    with pdf.use_pattern(glow):
        pdf.polygon(points, style="F")
    pdf.polygon(points, style="D")


def hexagon(pdf: Sheet, y: float, h: float, text: str) -> None:
    w, middle = h * 0.9, pdf.w / 2
    left = middle - w / 2
    shape = [(45, 3), (86, 26), (86, 74), (45, 97), (4, 74), (4, 26)]
    pdf.set_fill_color("#454545")
    pdf.set_draw_color("#d8cba8")
    pdf.set_line_width(h * 0.04)
    pdf.polygon([(left + a * w / 90, y + b * h / 100) for a, b in shape], style="DF")
    size = h * 1.05
    pdf.pen("titulo", size, CREAM)
    size *= min(1, w * 0.72 / max(pdf.wide(text), 0.1))
    pdf.pen("titulo", size, CREAM)
    pdf.centered(text, y + h / 2 + size * 0.35 * PT)


def backdrop(pdf: Sheet, look: Look, scale: Scale) -> None:
    w, h = pdf.w, pdf.h
    if look.back[0] == look.back[-1]:
        pdf.set_fill_color(look.back[0])
        pdf.rect(0, 0, w, h, style="F")
    else:
        middle = w / 2, h * 0.2
        reach = ((w / 2) ** 2 + (h * 0.8) ** 2) ** 0.5
        glow = RadialGradient(*middle, 0, *middle, reach, list(look.back), bounds=[0.55], extend_after=True)
        with pdf.use_pattern(glow):
            pdf.rect(0, 0, w, h, style="F")
    inset = 4 if scale.board else 1.6 * scale.small
    pdf.set_draw_color(look.frame)
    pdf.set_line_width(0.3)
    pdf.rect(inset, inset, w - 2 * inset, h - 2 * inset, style="D", round_corners=True, corner_radius=1.2)


def heading(pdf: Sheet, design: Design, scale: Scale, look: Look, y: float, grow: float = 1) -> float:
    """Marca, título y subtítulo centrados. Devuelve dónde empieza lo siguiente."""
    size = scale.title * grow
    if design.mark:
        tall = 10 * scale.small
        hexagon(pdf, y + 1.5 * scale.small, tall, design.mark)
        y += tall + 2.9 * scale.small
    if design.title:
        pdf.pen("titulo", size, look.title, 0.02)
        for line in pdf.wrap(design.title.upper(), scale.inner - 2):
            y += size * 1.12 * PT
            pdf.centered(line, y)
        y += size * 0.35 * PT
    if design.subtitle:
        small = 9 if scale.board else 6.5 * scale.small
        pdf.pen("estrecha", small, look.soft, 0.12)
        for line in pdf.wrap(design.subtitle.upper(), scale.inner - 2):
            y += small * 1.25 * PT
            pdf.centered(line, y)
        y += small * 0.4 * PT
    return y + (2.2 if scale.board else 1.2)


def face(design: Design, width: float, height: float, body: float) -> Sheet:
    """Una cara con este cuerpo de letra. `Tight` si no cabe."""
    scale = Scale(width, height, design.kind == "tablero", body)
    look = LOOKS[design.theme]
    pdf = Sheet(width, height)
    backdrop(pdf, look, scale)
    if design.kind == "dorso":
        tall = min(18, height * 0.2)
        y = height * 0.34
        if design.mark:
            hexagon(pdf, y, tall, design.mark)
        heading(pdf, design.model_copy(update={"mark": ""}), scale, look, y + tall + 2, 1.3)
        return pdf
    rows = parse(design.text)
    if not scale.board:
        rows = [[section] for row in rows for section in row]
    y = heading(pdf, design, scale, look, scale.pad)
    if design.mark and not scale.board:
        y = max(y, scale.pad + 25 * scale.small)  # así los recuadros de un mazo quedan a la misma altura
    small: float = 7 if scale.board else 5
    foot = (6.4 if scale.board else 2.8 * scale.small) if design.foot else 0
    limit = height - scale.pad - (max(0, foot - scale.pad + 5) if scale.board else foot + small * PT * bool(foot))
    gap = scale.gap
    # Un bloque es una tira de casillas (`strip`) o varios recuadros a la par, todos del alto del mayor.
    blocks: list[tuple[bool, list[Section], float]] = []
    for row in rows:
        for section in row:
            if section.cells:
                blocks.append((True, [section], track(pdf, section, scale, look, scale.pad, 0, False)))
        boxes = [replace(s, title="") if s.cells else s for s in row if not s.cells or s.lines]
        if boxes:
            each = (scale.inner - gap * (len(boxes) - 1)) / len(boxes)
            blocks.append((False, boxes, max(box(pdf, s, scale, 0, 0, each, False) for s in boxes)))
    if design.mark and blocks and not any(strip for strip, *_ in blocks):
        # Con marca, los recuadros se reparten todo el alto. Es la carta de evento.
        share = (limit - y - gap * (len(blocks) - 1)) / len(blocks)
        if all(tall <= share for *_, tall in blocks):
            blocks = [(strip, row, share) for strip, row, _ in blocks]
    if y + sum(tall for *_, tall in blocks) + gap * (len(blocks) - 1) > limit + 0.01:
        raise Tight
    seed = int(sha256(design.title.encode()).hexdigest()[:8], 16)
    for n, (strip, row, tall) in enumerate(blocks):
        if strip:
            track(pdf, row[0], scale, look, scale.pad, y, True)
        else:
            each = (scale.inner - gap * (len(row) - 1)) / len(row)
            for m, section in enumerate(row):
                x = scale.pad + m * (each + gap)
                parchment(pdf, x, y, each, tall, seed + n * 16 + m, not scale.board)
                box(pdf, section, scale, x, y, each, True)
        y += tall + gap
    if design.foot:
        pdf.pen("estrecha", small, look.soft, 0.06)
        small *= min(1, (scale.inner - 2) / max(pdf.wide(design.foot), 0.1))
        pdf.pen("estrecha", small, look.soft, 0.06)
        pdf.centered(design.foot, height - (5.4 if scale.board else 2.6 * scale.small))
    return pdf


def compose(design: Design, card: str) -> tuple[bytes, float]:
    """PDF de una cara y el cuerpo de letra usado: el pedido, o el mayor que cabe."""
    missing = unknown(design)
    if missing:
        raise ValueError("La letra no tiene estos símbolos: " + " ".join(missing[:8]))
    size = parse_card(card)
    if min(size.width_mm, size.height_mm) < 30:
        raise ValueError("Una carta escrita mide al menos 30 mm por lado.")
    # Cabe o no según el cuerpo: se prueba el pedido y, si no, se busca el mayor por mitades.
    high = round(design.size * 10)
    low = min(high, round(SMALLEST * 10))
    value, best = high, None
    while low <= high:
        try:
            best = face(design, size.width_mm, size.height_mm, value / 10), value / 10
            low = value + 1
        except Tight:
            high = value - 1
        value = (low + high) // 2
    if best is None:
        raise ValueError(f"«{design.title or 'Sin título'}»: el texto no cabe. Acórtalo o usa una carta más grande.")
    return bytes(best[0].output()), best[1]


def unknown(design: Design) -> list[str]:
    """Símbolos que se imprimirían en blanco."""
    fonts = Sheet(30, 30).fonts
    known, narrow, title = (
        set(font.cmap) if isinstance(font, TTFFont) else set()
        for font in (fonts["texto"], fonts["estrecha"], fonts["titulo"])
    )
    known &= narrow
    title &= known
    body = {c for c in design.text + design.subtitle + design.foot if not c.isspace() and ord(c) not in known}
    head = {c for c in (design.title + design.mark).upper() if not c.isspace() and ord(c) not in title}
    return sorted(body | head)


def picture(design: Design, card: str, dpi: int = DPI) -> tuple[Image.Image, float]:
    data, size = compose(design, card)
    return raster(data, dpi)[0], size
