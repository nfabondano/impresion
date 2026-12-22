import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from pypdf import PdfReader

from proxies.cli import main
from proxies.images import add_bleed, effective_dpi, prepare
from proxies.layout import build_calibration
from proxies.presets import CARD_PRESETS, PAGE_PRESETS

FIX = Path(__file__).parent / "fixtures"
PT_PER_MM = 72 / 25.4


def page_size_mm(reader: PdfReader, i: int = 0) -> tuple[float, float]:
    box = reader.pages[i].mediabox
    return float(box.width) / PT_PER_MM, float(box.height) / PT_PER_MM


class ImagesTest(unittest.TestCase):
    def test_bleed_and_dpi(self):
        im = Image.new("RGB", (745, 1040), (10, 20, 30))
        out = add_bleed(im, 18)
        self.assertEqual(out.size, (745 + 36, 1040 + 36))
        self.assertEqual(out.getpixel((0, 0)), (10, 20, 30))
        self.assertAlmostEqual(effective_dpi(745, 1040, 63, 88), 300.0, delta=1.0)

    def test_prepare_rotates_landscape_plane(self):
        data, dpi = prepare(FIX / "plane.png", 88.9, 127.0, 1.5)
        im = Image.open(__import__("io").BytesIO(data))
        self.assertGreater(im.height, im.width)  # enderezado a vertical
        self.assertAlmostEqual(dpi, 297, delta=2)

    def test_prepare_resamples_to_raster_dpi(self):
        # CUPS rasteriza la L8180 a 360 ppp sin interpolar: la imagen debe llegar a 360 exactos.
        data, dpi = prepare(FIX / "plane.png", 88.9, 127.0, 0.5, resample_dpi=360)
        im = Image.open(__import__("io").BytesIO(data))
        self.assertEqual(im.size, (round(89.9 / 25.4 * 360), round(128.0 / 25.4 * 360)))
        self.assertEqual(im.info["dpi"], (360, 360))
        self.assertAlmostEqual(dpi, 297, delta=2)  # se informa la resolución de la fuente

    def test_prepare_without_resample_keeps_source_pixels(self):
        data, _ = prepare(FIX / "plane.png", 88.9, 127.0, 0.0, resample_dpi=0)
        src = Image.open(FIX / "plane.png")
        self.assertEqual(sorted(Image.open(__import__("io").BytesIO(data)).size), sorted(src.size))


class CliPdfTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = os.getcwd()
        os.chdir(self.tmp.name)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def test_dir_premium_with_backs(self):
        out = Path("out/sample.pdf")
        rc = main(["layout", str(FIX / "sample"), "--page", "carta", "--quality", "premium", "--out", str(out)])
        self.assertEqual(rc, 0)
        r = PdfReader(str(out))
        # 7 cartas → 1 página de frentes + 1 de dorsos
        self.assertEqual(len(r.pages), 2)
        w, h = page_size_mm(r)
        self.assertAlmostEqual(w, 215.9, places=1)
        self.assertAlmostEqual(h, 279.4, places=1)

    def test_dir_normal_no_backs_a3(self):
        out = Path("out/n.pdf")
        rc = main(["layout", str(FIX / "sample"), "--page", "a3", "--quality", "normal", "--out", str(out)])
        self.assertEqual(rc, 0)
        r = PdfReader(str(out))
        self.assertEqual(len(r.pages), 1)
        w, h = page_size_mm(r)
        self.assertAlmostEqual(w, 297, places=1)
        self.assertAlmostEqual(h, 420, places=1)

    def test_deck_with_local_images_and_oversized_split(self):
        deck = Path("d.txt")
        deck.write_text(
            f"2 {FIX / 'sample' / 'front' / 'alpha.png'}\n"
            f"1 {FIX / 'sample' / 'front' / 'beta.png'} | {FIX / 'sample' / 'back' / 'beta.png'}\n",
            encoding="utf-8",
        )
        rc = main(["layout", str(deck), "--quality", "premium", "--out", "out/d.pdf"])
        self.assertEqual(rc, 0)
        self.assertTrue(Path("out/d.pdf").exists())
        self.assertEqual(len(PdfReader("out/d.pdf").pages), 2)

    def test_calib(self):
        out = build_calibration(PAGE_PRESETS["carta"], CARD_PRESETS["mtg"], Path("out/c.pdf"))
        self.assertEqual(len(PdfReader(str(out)).pages), 2)

    def test_presets_cmd(self):
        self.assertEqual(main(["presets"]), 0)


class SharpenTest(unittest.TestCase):
    def test_sharpen_raises_edge_contrast(self):
        import io

        from PIL import ImageFilter, ImageStat

        soft, _ = prepare(FIX / "plane.png", 88.9, 127.0, 0.0, resample_dpi=720)
        sharp, _ = prepare(FIX / "plane.png", 88.9, 127.0, 0.0, resample_dpi=720, sharpen=80)
        a, b = Image.open(io.BytesIO(soft)), Image.open(io.BytesIO(sharp))
        self.assertEqual(a.size, b.size)
        edges = [ImageStat.Stat(im.convert("L").filter(ImageFilter.FIND_EDGES)).mean[0] for im in (a, b)]
        self.assertGreater(edges[1], edges[0])
