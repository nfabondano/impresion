import unittest

from proxies.layout import best_grid
from proxies.presets import CARD_PRESETS, PAGE_PRESETS

MTG, OVER = CARD_PRESETS["mtg"], CARD_PRESETS["oversized"]
CARTA, A4, A3 = PAGE_PRESETS["carta"], PAGE_PRESETS["a4"], PAGE_PRESETS["a3"]


class GridTest(unittest.TestCase):
    def test_carta_mtg_9up(self):
        g = best_grid(CARTA, MTG, 0.0)
        self.assertEqual((g.cols, g.rows, g.rotated), (3, 3, False))

    def test_carta_bleed_1_5_drops_to_8_rotated(self):
        # 3 filas x 91 mm = 273 > 269.4 útiles → 2x4 apaisado
        g = best_grid(CARTA, MTG, 1.5)
        self.assertEqual((g.count, g.rotated), (8, True))

    def test_carta_bleed_0_75_keeps_9up(self):
        self.assertEqual(best_grid(CARTA, MTG, 0.75).count, 9)

    def test_carta_full_mpc_bleed_drops_to_6(self):
        g = best_grid(CARTA, MTG, 3.0)
        self.assertEqual(g.count, 6)

    def test_a4_mtg_9up(self):
        self.assertEqual(best_grid(A4, MTG, 1.5).count, 9)

    def test_a3_mtg_18up_rotated(self):
        g = best_grid(A3, MTG, 0.0)
        self.assertEqual((g.count, g.rotated), (18, True))

    def test_oversized(self):
        self.assertEqual(best_grid(CARTA, OVER, 0.0).count, 4)
        self.assertGreaterEqual(best_grid(A3, OVER, 0.0).count, 8)

    def test_centered(self):
        g = best_grid(CARTA, MTG, 0.0)
        self.assertAlmostEqual(g.x0 * 2 + g.width, CARTA.width_mm, places=6)
        self.assertAlmostEqual(g.y0 * 2 + g.height, CARTA.height_mm, places=6)

    def test_mirror(self):
        g = best_grid(CARTA, MTG, 0.0)
        x_front, _ = g.cell_origin(0)
        x_back, _ = g.cell_origin(0, mirrored=True)
        self.assertAlmostEqual(x_front + x_back + g.cell_w, CARTA.width_mm, places=6)
        self.assertEqual(g.cell_origin(4), g.cell_origin(4, mirrored=True))  # centro

    def test_too_big(self):
        with self.assertRaises(ValueError):
            best_grid(PAGE_PRESETS["carta"], CARD_PRESETS["oversized"].__class__("x", 300, 300), 0)


# ---------------------------------------------------------------- hoja mixta (planos + normales)

import pytest  # noqa: E402

from proxies.layout import mixed_layout  # noqa: E402

CARTA_P, OFICIO = PAGE_PRESETS["carta"], PAGE_PRESETS["oficio"]


@pytest.mark.parametrize(
    ("page", "n_big", "capacity"),
    [(A4, 1, 7), (A4, 2, 5), (A4, 3, 3), (CARTA_P, 2, 4), (OFICIO, 4, 2)],
)
def test_mixed_layout_capacity(page, n_big, capacity):
    m = mixed_layout(page, OVER, MTG, n_big, 1.5)
    assert m is not None and m.capacity == capacity
    assert m.big.count >= n_big
    usable = (page.margin_mm, page.margin_mm, page.width_mm - page.margin_mm, page.height_mm - page.margin_mm)
    rects = [m.big.rect(m.big.count)] + [g.rect(g.count) for g in m.small]
    for x0, y0, x1, y1 in rects:  # todo dentro del área imprimible
        assert usable[0] - 1e-6 <= x0 and x1 <= usable[2] + 1e-6 and usable[1] - 1e-6 <= y0 and y1 <= usable[3] + 1e-6
    for i, a in enumerate(rects):  # regiones sin solaparse
        for b in rects[i + 1 :]:
            assert a[2] <= b[0] + 1e-6 or b[2] <= a[0] + 1e-6 or a[3] <= b[1] + 1e-6 or b[3] <= a[1] + 1e-6


def test_mixed_layout_full_page_has_no_room():
    assert mixed_layout(A4, OVER, MTG, 4, 1.5) is None


@pytest.mark.parametrize("gap", [0.0, 3.0])
def test_mixed_regions_mirror_across_page(gap):
    m = mixed_layout(A4, OVER, MTG, 2, 1.5, gap)
    assert m is not None
    for g in [m.big, *m.small]:
        for i in range(g.count):
            x, y = g.cell_origin(i)
            xb, yb = g.cell_origin(i, mirrored=True)
            assert yb == y and xb == pytest.approx(A4.width_mm - x - (g.cell_w - gap))
        x0, _, x1, _ = g.rect(g.count)
        xb0, _, xb1, _ = g.rect(g.count, mirrored=True)
        assert (xb0, xb1) == (pytest.approx(A4.width_mm - x1), pytest.approx(A4.width_mm - x0))


A3 = PAGE_PRESETS["a3"]


@pytest.mark.parametrize(
    ("page", "n_big", "vertical"),
    [
        (A4, 1, False),
        (A4, 2, False),
        (A4, 3, True),
        (CARTA_P, 1, True),
        (CARTA_P, 2, True),
        (OFICIO, 1, True),
        (OFICIO, 3, False),
        (OFICIO, 4, False),
        (A3, 4, True),
    ],
)
def test_first_cut_separates_block_from_strips(page, n_big, vertical):
    m = mixed_layout(page, OVER, MTG, n_big, 1.5)
    assert m is not None
    cut = m.first_cut
    assert cut.vertical is vertical
    eps = 1e-6
    lo, hi = (0, 2) if vertical else (1, 3)  # índices (x0, x1) o (y0, y1) de rect
    block = m.big.rect(m.big.count)
    strips = [g.rect(g.count) for g in m.small]
    assert block[hi] == pytest.approx(cut.pos)  # el bloque queda a un lado
    assert any(s[lo] >= cut.pos - eps for s in strips)  # al menos una franja al otro
    assert not any(s[lo] < cut.pos - eps and s[hi] > cut.pos + eps for s in strips)  # ninguna atravesada
    across = (1, 3) if vertical else (0, 2)
    assert cut.start == pytest.approx(min(r[across[0]] for r in [block, *strips]))
    assert cut.end == pytest.approx(max(r[across[1]] for r in [block, *strips]))


# ---------------------------------------------------------------- separación entre cartas


def test_gap_is_not_part_of_the_grid_extent():
    g = best_grid(A4, OVER, 0.5, 10.0)
    assert (g.cols, g.rows, g.rotated) == (2, 2, False)
    x0, y0, x1, y1 = g.rect(g.count)
    assert (x1 - x0, y1 - y0) == (pytest.approx(2 * 89.9 + 10), pytest.approx(2 * 128 + 10))
    assert (x0 + x1, y0 + y1) == (pytest.approx(A4.width_mm), pytest.approx(A4.height_mm))  # centrado
    assert (g.width, g.height) == (pytest.approx(x1 - x0), pytest.approx(y1 - y0))
    assert g.rect(g.count, mirrored=True) == pytest.approx((x0, y0, x1, y1))


@pytest.mark.parametrize(("bleed", "gap"), [(0.5, 10.0), (1.5, 4.0), (1.5, 0.0)])
def test_cut_marks_sit_on_card_edges(tmp_path, bleed, gap):
    from proxies.layout import Imposer, LayoutOptions

    imp = Imposer(LayoutOptions(page=A4, card=OVER, assets_dir=tmp_path, bleed_mm=bleed, gap_mm=gap))
    g = imp.grid
    lines: list[tuple[float, float, float, float]] = []
    imp.pdf.line = lambda x0, y0, x1, y1: lines.append((x0, y0, x1, y1))  # type: ignore[method-assign]
    imp._cut_marks(g, g.count, 0.0, 0.0)
    edges_x, edges_y = set(), set()
    for i in range(g.count):
        x, y = g.cell_origin(i)
        edges_x |= {round(x + bleed, 6), round(x + bleed + OVER.width_mm, 6)}
        edges_y |= {round(y + bleed, 6), round(y + bleed + OVER.height_mm, 6)}
    assert {round(a, 6) for a, _, c, _ in lines if a == c} == edges_x  # verticales
    assert {round(b, 6) for _, b, _, d in lines if b == d} == edges_y  # horizontales
    left, top, right, bottom = g.rect(g.count)
    assert all(not (left < a < right and top < b < bottom) for a, b, _, _ in lines if bleed < 1.0)  # solo márgenes
