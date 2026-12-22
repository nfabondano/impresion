"""Imposición N-up con sangrado, marcas de corte, dorsos espejados y regla de escala."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from fpdf import FPDF

from .images import generic_back, prepare_cached
from .presets import CardSize, PageSize

TICK_MM = 4.0
LINE_W_MM = 0.15
RULER_MM = 100.0
FIRST_CUT_W_MM = 0.5
MIXED_HINT = "hoja mixta: 1.º corte recto en la marca 1, planos | cartas"


@dataclass(frozen=True)
class Grid:
    cols: int
    rows: int
    rotated: bool  # carta apaisada sobre la página
    cell_w: float  # paso entre celdas: carta + sangrado a ambos lados + separación
    cell_h: float
    x0: float
    y0: float
    page_w: float | None = None  # si está, el dorso se espeja respecto a la página (regiones no centradas)
    gap: float = 0.0  # separación entre cartas, incluida en cell_w/cell_h; la última celda no la lleva

    @property
    def count(self) -> int:
        return self.cols * self.rows

    @property
    def width(self) -> float:
        return self.cols * self.cell_w - self.gap

    @property
    def height(self) -> float:
        return self.rows * self.cell_h - self.gap

    def cell_origin(self, index: int, mirrored: bool = False) -> tuple[float, float]:
        col, row = index % self.cols, index // self.cols
        x, y = self.x0 + col * self.cell_w, self.y0 + row * self.cell_h
        if not mirrored:
            return x, y
        if self.page_w is not None:
            return self.page_w - x - (self.cell_w - self.gap), y
        return self.x0 + (self.cols - 1 - col) * self.cell_w, y  # grid centrado: equivale a espejar en la página

    def rect(self, n: int, mirrored: bool = False) -> tuple[float, float, float, float]:
        """(x0, y0, x1, y1) de las n primeras celdas: filas completas salvo la última."""
        rows = -(-n // self.cols)
        cols = min(n, self.cols)
        x0, y0 = self.x0, self.y0
        if mirrored:
            x0 = (
                (self.page_w - self.x0 - (cols * self.cell_w - self.gap))
                if self.page_w is not None
                else self.x0 + (self.cols - cols) * self.cell_w
            )
        return x0, y0, x0 + cols * self.cell_w - self.gap, y0 + rows * self.cell_h - self.gap


def best_grid(page: PageSize, card: CardSize, bleed_mm: float, gap_mm: float = 0.0) -> Grid:
    """Máximo de cartas por página probando vertical y apaisado; empate → vertical."""
    usable_w = page.width_mm - 2 * page.margin_mm
    usable_h = page.height_mm - 2 * page.margin_mm
    best: Grid | None = None
    for rotated in (False, True):
        cw = card.height_mm if rotated else card.width_mm
        ch = card.width_mm if rotated else card.height_mm
        cell_w, cell_h = cw + 2 * bleed_mm + gap_mm, ch + 2 * bleed_mm + gap_mm
        cols = int((usable_w + gap_mm) // cell_w)
        rows = int((usable_h + gap_mm) // cell_h)
        if cols < 1 or rows < 1:
            continue
        x0 = (page.width_mm - (cols * cell_w - gap_mm)) / 2
        y0 = (page.height_mm - (rows * cell_h - gap_mm)) / 2
        g = Grid(cols, rows, rotated, cell_w, cell_h, x0, y0, gap=gap_mm)
        if best is None or g.count > best.count:
            best = g
    if best is None:
        raise ValueError(f"la carta {card.name} ({card.width_mm}x{card.height_mm}) no cabe en {page.name}")
    return best


def _grid_in(x: float, y: float, w: float, h: float, card: CardSize, bleed_mm: float, gap_mm: float) -> Grid | None:
    """best_grid dentro del rectángulo (x, y, w, h), arriba a la izquierda; None si no cabe ninguna."""
    try:
        g = best_grid(PageSize("strip", w, h, 0.0), card, bleed_mm, gap_mm)
    except ValueError:
        return None
    return Grid(g.cols, g.rows, g.rotated, g.cell_w, g.cell_h, x, y, gap=g.gap)


@dataclass(frozen=True)
class Cut:
    """Corte recto de lado a lado (coordenadas del frente): vertical en x=pos o horizontal en y=pos, de start a end."""

    vertical: bool
    pos: float
    start: float
    end: float


@dataclass(frozen=True)
class MixedLayout:
    """Hoja con `n_big` cartas grandes en un bloque y cartas pequeñas en las franjas libres (cortes de guillotina)."""

    big: Grid
    small: list[Grid]

    @property
    def capacity(self) -> int:
        return sum(g.count for g in self.small)

    @property
    def first_cut(self) -> Cut:
        """Primer corte de guillotina: separa el bloque grande de las franjas sin atravesar ninguna.

        Sale de los grids completos, no de las cartas de cada hoja: es el mismo en todas las hojas de esta maquetación.
        """
        bx0, by0, bx1, by1 = self.big.rect(self.big.count)
        strips = [g.rect(g.count) for g in self.small]
        rects = [(bx0, by0, bx1, by1), *strips]
        eps = 1e-6
        right = any(x0 >= bx1 - eps for x0, _, _, _ in strips)
        if right and not any(x0 < bx1 - eps and x1 > bx1 + eps for x0, _, x1, _ in strips):
            return Cut(True, bx1, min(r[1] for r in rects), max(r[3] for r in rects))
        return Cut(False, by1, min(r[0] for r in rects), max(r[2] for r in rects))


def mixed_layout(
    page: PageSize, big: CardSize, small: CardSize, n_big: int, bleed_mm: float, gap_mm: float = 0.0
) -> MixedLayout | None:
    """Mejor hoja con `n_big` cartas grandes + el máximo de pequeñas; None si no cabe ninguna pequeña.

    Bloque de grandes (vertical o apaisado, cols x rows ≥ n_big) arriba a la izquierda; el resto se parte con un
    corte recto en franja derecha + franja inferior (dos variantes). El conjunto se centra en la página y todas
    las regiones se espejan respecto a la página en el dorso.
    """
    uw, uh = page.width_mm - 2 * page.margin_mm, page.height_mm - 2 * page.margin_mm
    best: tuple[tuple[int, float], Grid, list[Grid]] | None = None
    for rotated in (False, True):
        bw_card = (big.height_mm if rotated else big.width_mm) + 2 * bleed_mm + gap_mm
        bh_card = (big.width_mm if rotated else big.height_mm) + 2 * bleed_mm + gap_mm
        max_cols, max_rows = int((uw + gap_mm) // bw_card), int((uh + gap_mm) // bh_card)
        for cols in range(1, max_cols + 1):
            for rows in range(1, max_rows + 1):
                if cols * rows < n_big or (cols - 1) * rows >= n_big or cols * (rows - 1) >= n_big:
                    continue  # bloque mínimo para n_big
                bw, bh = cols * bw_card, rows * bh_card
                for right_full in (True, False):
                    strips = (
                        [(bw, 0.0, uw - bw, uh), (0.0, bh, bw, uh - bh)]
                        if right_full
                        else [(bw, 0.0, uw - bw, bh), (0.0, bh, uw, uh - bh)]
                    )
                    grids = [g for sx, sy, sw, sh in strips if (g := _grid_in(sx, sy, sw, sh, small, bleed_mm, gap_mm))]
                    score = (sum(g.count for g in grids), -(bw * bh))
                    if grids and (best is None or score > best[0]):
                        best = (score, Grid(cols, rows, rotated, bw_card, bh_card, 0.0, 0.0, gap=gap_mm), grids)
    if best is None:
        return None
    _, block, grids = best
    # centrar el conjunto
    right = max([block.width] + [g.x0 + g.width for g in grids])
    bottom = max([block.height] + [g.y0 + g.height for g in grids])
    ox, oy = (page.width_mm - right) / 2, (page.height_mm - bottom) / 2

    def place(g: Grid) -> Grid:
        return Grid(g.cols, g.rows, g.rotated, g.cell_w, g.cell_h, g.x0 + ox, g.y0 + oy, page.width_mm, g.gap)

    return MixedLayout(place(block), [place(g) for g in grids])


@dataclass
class Slot:
    front: Path
    back: Path | None
    label: str = ""


def expand(items: list[tuple[Slot, int]]) -> list[Slot]:
    out: list[Slot] = []
    for slot, qty in items:
        out.extend([slot] * qty)
    return out


@dataclass
class Region:
    """Cartas de un mismo tamaño sobre una página: un grid, su carta y el dorso por defecto."""

    grid: Grid
    card: CardSize
    slots: list[Slot]
    backs: str  # none | auto | ruta a imagen: dorso de los slots sin dorso propio
    back_label: str = "PROXY"  # texto del dorso genérico (auto)


@dataclass
class Sheet:
    """Una hoja (frente y, si hay dorsos, dorso): sus regiones y, en hojas mixtas, el primer corte."""

    regions: list[Region]
    cut: Cut | None = None


# Marca en /Keywords: el PDF alterna páginas FRENTE/DORSO (printing.has_back_pages la lee).
DUPLEX_KEYWORD = "proxies:duplex"


@dataclass
class LayoutOptions:
    page: PageSize
    card: CardSize
    assets_dir: Path  # dónde se genera el dorso genérico
    bleed_mm: float = 0.0
    gap_mm: float = 0.0
    backs: str = "none"  # none | auto | ruta a imagen
    offset_back_mm: tuple[float, float] = (0.0, 0.0)
    cut_lines: str = "marks"  # marks | full | none
    jpeg_quality: int = 92
    resample_dpi: int = 0  # 0 = sin remuestrear; ver images.prepare
    sharpen: int = 0  # % de UnsharpMask; 0 = sin enfoque
    title: str = ""
    ruler: bool = True
    back_label: str = "PROXY"  # texto del dorso genérico


class Imposer:
    def __init__(self, opts: LayoutOptions):
        self.o = opts
        self.grid = best_grid(opts.page, opts.card, opts.bleed_mm, opts.gap_mm)
        self.pdf = FPDF(unit="mm", format=(opts.page.width_mm, opts.page.height_mm))
        self.pdf.set_auto_page_break(False)
        self.pdf.set_margins(0, 0, 0)
        self.pdf.set_compression(True)
        if opts.backs != "none":
            self.pdf.set_keywords(DUPLEX_KEYWORD)
        self.min_dpi = 10_000.0
        self.pages = 0

    # ---- público -------------------------------------------------------
    def add(self, slots: list[Slot]) -> None:
        """Hojas uniformes con `slots`."""
        self.add_sheets(self.sheets(slots))

    def sheets(self, slots: list[Slot]) -> list[Sheet]:
        return [Sheet([self.region(slots[i : i + self.grid.count])]) for i in range(0, len(slots), self.grid.count)]

    def region(self, slots: list[Slot], grid: Grid | None = None) -> Region:
        return Region(grid or self.grid, self.o.card, slots, self.o.backs, self.o.back_label)

    def add_sheets(self, sheets: list[Sheet]) -> None:
        total = len(sheets)
        duplex = self.o.backs != "none"
        for pi, sheet in enumerate(sheets, 1):
            self._page(sheet, front=True, pageno=pi, total=total)
            if duplex:
                self._page(sheet, front=False, pageno=pi, total=total)

    def save(self, out: Path) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        self.pdf.output(str(out))
        return out

    # ---- interno -------------------------------------------------------
    def _back_for(self, slot: Slot, region: Region) -> Path:
        if slot.back is not None:
            return slot.back
        if region.backs in ("auto", "none"):
            return generic_back(region.card.width_mm, region.card.height_mm, self.o.assets_dir, label=region.back_label)
        return Path(region.backs)

    def _page(self, sheet: Sheet, front: bool, pageno: int, total: int) -> None:
        pdf, o = self.pdf, self.o
        regions = sheet.regions
        pdf.add_page()
        self.pages += 1
        dx, dy = (0.0, 0.0) if front else o.offset_back_mm
        for reg in regions:
            g, card = reg.grid, reg.card
            rot = 0
            if g.rotated:
                rot = -90 if front else 90  # el espejo horizontal invierte el sentido de giro
            cw = card.width_mm + 2 * o.bleed_mm
            ch = card.height_mm + 2 * o.bleed_mm
            if g.rotated:
                cw, ch = ch, cw
            for i, slot in enumerate(reg.slots):
                x, y = g.cell_origin(i, mirrored=not front)
                src = slot.front if front else self._back_for(slot, reg)
                data, dpi = prepare_cached(
                    str(src), card.width_mm, card.height_mm, o.bleed_mm, rot, o.jpeg_quality, o.resample_dpi, o.sharpen
                )
                self.min_dpi = min(self.min_dpi, dpi)
                pdf.image(io.BytesIO(data), x + dx, y + dy, cw, ch)
        occupied = [r.grid.rect(len(r.slots), mirrored=not front) for r in regions]
        for i, reg in enumerate(regions):
            others = [(x0 + dx, y0 + dy, x1 + dx, y1 + dy) for j, (x0, y0, x1, y1) in enumerate(occupied) if j != i]
            self._cut_marks(reg.grid, len(reg.slots), dx, dy, mirrored=not front, avoid=others)
        # Solo en el frente: se corta con el frente arriba, y en el dorso la marca se correría con el offset.
        cut = sheet.cut if front else None
        if cut is not None and o.cut_lines != "none":
            self._first_cut_mark(cut)
        self._footer(front, pageno, total, regions, mixed=cut is not None)

    def _first_cut_mark(self, cut: Cut) -> None:
        """Marca gruesa en ambos márgenes del primer corte de la hoja mixta, con «1» arriba o a la izquierda."""
        pdf = self.pdf
        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(FIRST_CUT_W_MM)
        pdf.set_font("Helvetica", style="B", size=7)
        pdf.set_text_color(0, 0, 0)
        p, a, b = cut.pos, cut.start, cut.end
        if cut.vertical:
            pdf.line(p, a - TICK_MM, p, a - 0.3)
            pdf.line(p, b + 0.3, p, b + TICK_MM)
            pdf.text(p + 0.8, a - TICK_MM + 2.2, "1")
        else:
            pdf.line(a - TICK_MM, p, a - 0.3, p)
            pdf.line(b + 0.3, p, b + TICK_MM, p)
            pdf.text(a - 2.0, p - 0.8, "1")  # dentro del área imprimible (≥ 3 mm del borde)

    def _cut_marks(
        self,
        g: Grid,
        n: int,
        dx: float,
        dy: float,
        mirrored: bool = False,
        avoid: list[tuple[float, float, float, float]] | None = None,
    ) -> None:
        """Marcas de corte del grid; en hojas mixtas no se dibuja ningún trazo sobre otra región (`avoid`)."""
        pdf, o = self.pdf, self.o
        if o.cut_lines == "none":
            return
        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(LINE_W_MM)
        blocked = avoid or []

        def line(x0: float, y0: float, x1: float, y1: float) -> None:
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            if any(ax0 <= mx <= ax1 and ay0 <= my <= ay1 for ax0, ay0, ax1, ay1 in blocked):
                return
            pdf.line(x0, y0, x1, y1)

        b = o.bleed_mm
        left, top, right, bottom = g.rect(n, mirrored=mirrored)
        cols = round((right - left + g.gap) / g.cell_w)
        rows_used = round((bottom - top + g.gap) / g.cell_h)
        box_w, box_h = g.cell_w - g.gap, g.cell_h - g.gap  # carta + sangrado, sin la separación
        xs = sorted({x + d for c in range(cols) for x in [left + c * g.cell_w] for d in (b, box_w - b)})
        ys = sorted({y + d for r in range(rows_used) for y in [top + r * g.cell_h] for d in (b, box_h - b)})
        top, bottom, left, right = top + dy, bottom + dy, left + dx, right + dx
        if o.cut_lines == "full":
            ext_top = 0.0 if blocked else TICK_MM
            for x in xs:
                line(x + dx, top - ext_top, x + dx, bottom + ext_top)
            for y in ys:
                line(left - ext_top, y + dy, right + ext_top, y + dy)
            return
        # marcas en los márgenes (fuera de la imagen)
        for x in xs:
            line(x + dx, top - TICK_MM, x + dx, top - 0.3)
            line(x + dx, bottom + 0.3, x + dx, bottom + TICK_MM)
        for y in ys:
            line(left - TICK_MM, y + dy, left - 0.3, y + dy)
            line(right + 0.3, y + dy, right + TICK_MM, y + dy)
        # ticks en la zona de sangrado de cada esquina (se recortan con la carta)
        if b >= 1.0:
            t = b - 0.2
            for i in range(n):
                x0, y0 = g.cell_origin(i, mirrored=mirrored)
                x0, y0 = x0 + dx, y0 + dy
                x1, y1 = x0 + g.cell_w - g.gap, y0 + g.cell_h - g.gap
                for cx, cy, sx, sy in (
                    (x0 + b, y0 + b, -1, -1),
                    (x1 - b, y0 + b, 1, -1),
                    (x0 + b, y1 - b, -1, 1),
                    (x1 - b, y1 - b, 1, 1),
                ):
                    pdf.line(cx, cy, cx + sx * t, cy)
                    pdf.line(cx, cy, cx, cy + sy * t)

    def _footer(self, front: bool, pageno: int, total: int, regions: list[Region], mixed: bool = False) -> None:
        pdf, o = self.pdf, self.o
        x_text = min(r.grid.x0 for r in regions)
        free_bottom = o.page.height_mm - max(r.grid.y0 + r.grid.height for r in regions)
        cards = " + ".join(dict.fromkeys(f"{r.card.name} {r.card.width_mm:g}x{r.card.height_mm:g}" for r in regions))
        # el pie ya roza el ancho de A4: en la hoja mixta el aviso de corte sustituye a los tamaños
        what = MIXED_HINT if mixed else f"{cards} mm"
        pdf.set_font("Helvetica", size=6)
        pdf.set_text_color(0, 0, 0)
        side = "FRENTE" if front else "DORSO (volteo por borde largo)"
        txt = (
            f"{o.title}  |  {side}  |  pág. {pageno}/{total}  |  "
            f"{what}"
            f"  |  sangrado {o.bleed_mm:g} mm  |  {o.page.name}  |  imprimir al 100 %, sin 'ajustar a página'"
        )
        y_text = o.page.height_mm - 1.5
        pdf.text(x_text, y_text, txt)
        if o.ruler and free_bottom >= 7.0:
            y = o.page.height_mm - 4.5
            x = x_text
            pdf.set_line_width(0.2)
            pdf.line(x, y, x + RULER_MM, y)
            for i in range(0, int(RULER_MM) + 1, 10):
                pdf.line(x + i, y, x + i, y - (2.0 if i % 50 == 0 else 1.2))
            pdf.text(x + RULER_MM + 1.5, y + 0.5, "= 100 mm")


def build_calibration(
    page: PageSize, card: CardSize, out: Path, offset_back_mm: tuple[float, float] = (0.0, 0.0)
) -> Path:
    """Hoja de calibración dúplex: marcos numerados al frente, mismos marcos espejados al dorso."""
    grid = best_grid(page, card, 0.0)
    pdf = FPDF(unit="mm", format=(page.width_mm, page.height_mm))
    pdf.set_auto_page_break(False)
    pdf.set_margins(0, 0, 0)
    pdf.set_keywords(DUPLEX_KEYWORD)
    for front in (True, False):
        pdf.add_page()
        dx, dy = (0.0, 0.0) if front else offset_back_mm
        pdf.set_line_width(0.2)
        pdf.set_font("Helvetica", size=8)
        for i in range(grid.count):
            x, y = grid.cell_origin(i, mirrored=not front)
            x, y = x + dx, y + dy
            pdf.rect(x, y, grid.cell_w, grid.cell_h)
            pdf.line(x, y + grid.cell_h / 2, x + grid.cell_w, y + grid.cell_h / 2)
            pdf.line(x + grid.cell_w / 2, y, x + grid.cell_w / 2, y + grid.cell_h)
            pdf.text(x + 2, y + 5, f"{i + 1}{'F' if front else 'D'}")
        pdf.set_font("Helvetica", size=5.5)
        # Al voltear por el borde largo se refleja X. El ajuste se aplica en las coordenadas del dorso.
        lines = [
            f"CALIBRACION {'FRENTE' if front else 'DORSO'} | {page.name} | {card.name} | "
            f"Doble cara, borde largo, 100 % | offset {offset_back_mm[0]:g},{offset_back_mm[1]:g} mm (X,Y)",
            "Desde el FRENTE a contraluz, mide el desvío del dorso en mm. Suma a X lo que se va a la derecha "
            "y resta de Y lo que baja. Usa proxies profile <perfil> --offset-back=X,Y",
        ]
        y_line = page.height_mm - 5.6
        for ln in lines:
            pdf.text(grid.x0, y_line, ln)
            y_line += 2.0
        free_bottom = page.height_mm - (grid.y0 + grid.height)
        if free_bottom >= 8.0:
            pdf.set_line_width(0.2)
            y = page.height_mm - 9.5
            pdf.line(grid.x0, y, grid.x0 + RULER_MM, y)
            for i in range(0, 101, 10):
                pdf.line(grid.x0 + i, y, grid.x0 + i, y + (1.5 if i % 50 == 0 else 1.0))
            pdf.text(grid.x0 + RULER_MM + 1.5, y + 0.5, "= 100 mm")
    out.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out))
    return out
