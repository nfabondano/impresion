import unittest
from pathlib import Path

from proxies.decklist import parse_decklist, parse_line

SAMPLE = """
// Commander
1 Atraxa, Praetors' Voice (CM2) 10
Deck
4x Lightning Bolt (2x2) 117 [Instant] ^Have,#37d67d^
2 Counterspell *F*
1 Fable of the Mirror-Breaker // Reflection of Kiki-Jiki (NEO) 141
# comentario
1 Plains
1 ./custom/frente.png | ./custom/dorso.png
3 imgs/plane.png
"""


class DecklistTest(unittest.TestCase):
    def test_parse(self):
        es = parse_decklist(SAMPLE, base=Path("/deck"))
        self.assertEqual(len(es), 7)
        self.assertEqual(
            (es[0].qty, es[0].name, es[0].set_code, es[0].collector_number), (1, "Atraxa, Praetors' Voice", "cm2", "10")
        )
        self.assertEqual(
            (es[1].qty, es[1].name, es[1].set_code, es[1].collector_number), (4, "Lightning Bolt", "2x2", "117")
        )
        self.assertEqual((es[2].qty, es[2].name, es[2].set_code), (2, "Counterspell", None))
        self.assertEqual(es[3].name, "Fable of the Mirror-Breaker // Reflection of Kiki-Jiki")
        self.assertEqual(es[3].set_code, "neo")
        self.assertEqual(es[4].name, "Plains")
        self.assertTrue(es[5].is_local)
        self.assertEqual(es[5].local_front, Path("/deck/custom/frente.png"))
        self.assertEqual(es[5].local_back, Path("/deck/custom/dorso.png"))
        self.assertEqual((es[6].qty, es[6].local_back), (3, None))

    def test_name_with_parentheses_keeps_last_group_as_set(self):
        e = parse_line("1 Imaginary Friends (Plane) (PSSC) 3")
        assert e is not None
        self.assertEqual((e.name, e.set_code, e.collector_number), ("Imaginary Friends (Plane)", "pssc", "3"))

    def test_headers_ignored(self):
        self.assertIsNone(parse_line("Sideboard"))
        self.assertIsNone(parse_line("   "))
        self.assertIsNone(parse_line("# x"))
