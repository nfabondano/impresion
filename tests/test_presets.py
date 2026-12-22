import unittest

from proxies.presets import CARD_PRESETS, PAGE_PRESETS, parse_card, parse_page


class PresetsTest(unittest.TestCase):
    def test_mtg_and_oversized(self):
        self.assertEqual((CARD_PRESETS["mtg"].width_mm, CARD_PRESETS["mtg"].height_mm), (63.0, 88.0))
        self.assertEqual((CARD_PRESETS["oversized"].width_mm, CARD_PRESETS["oversized"].height_mm), (88.9, 127.0))
        self.assertTrue(CARD_PRESETS["oversized"].is_oversized)

    def test_custom_card(self):
        c = parse_card("59x92r3.5")
        self.assertEqual((c.width_mm, c.height_mm, c.corner_mm), (59.0, 92.0, 3.5))
        self.assertEqual(parse_card("70X120").corner_mm, 3.0)

    def test_unknown(self):
        with self.assertRaises(ValueError):
            parse_card("gigante")
        with self.assertRaises(ValueError):
            parse_page("b5")

    def test_pages(self):
        self.assertEqual((PAGE_PRESETS["carta"].width_mm, PAGE_PRESETS["carta"].height_mm), (215.9, 279.4))
        self.assertEqual(parse_page("a3", margin_mm=3).margin_mm, 3)
        self.assertEqual(parse_page("carta").margin_mm, 5.0)
