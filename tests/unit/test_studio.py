from datetime import datetime
from io import BytesIO
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader

from impresion.domain.profiles import BOND, MAGIC, PHOTO, Correction, Setup
from impresion.images.normalize import clean
from impresion.importers.grid import extract
from impresion.layout.cards import plan
from impresion.layout.paper import documents, photos, ruler
from impresion.printer.device import options, paper_match
from impresion.storage.archive import Archive
from impresion.storage.repository import stores
from impresora.maintenance import build_pdf
from proxies.models import Item, Project, RenderSettings


def test_word_and_alpha():
    original = Image.new("RGB", (204, 284), (119,) * 3)
    d = ImageDraw.Draw(original)
    d.rectangle((2, 2, 201, 281), fill="white")
    d.rounded_rectangle((2, 2, 201, 281), radius=10, fill=(10, 20, 30))
    d.point((100, 100), fill="white")
    result, review = clean(original)
    assert result.size == (200, 280) and not review
    assert result.getpixel((0, 0)) == (10, 20, 30) and result.getpixel((98, 98)) == (255,) * 3
    transparent = Image.new("RGBA", (200, 280), (0, 0, 0, 0))
    ImageDraw.Draw(transparent).rounded_rectangle((0, 0, 199, 279), radius=10, fill=(44, 90, 55, 255))
    result, review = clean(transparent)
    assert not review and result.getpixel((199, 279)) == (44, 90, 55)
    transparent.putpixel((80, 170), (0, 0, 0, 0))
    assert clean(transparent)[1]


def test_fixed_grid_and_faces(tmp_path, image_bytes):
    store, _ = stores(tmp_path)
    f = store.put(image_bytes("PNG"))
    p = Project(
        name="Test",
        items=[Item(name="Magic", qty=61, front=f), Item(name="Ral", front=f, back=f)],
        settings=RenderSettings(gap_mm=4, bleed_mm=0.5),
    )
    sheets, _ = plan(p, MAGIC, Correction())
    assert len(sheets) == 7 and not sheets[-1][-1].get("sha")
    assert [tuple(s[k] for k in ("x", "y", "w", "h")) for s in sheets[0]] == [
        (5 + 68 * (i % 3), 11 + 93 * (i // 3), 64, 89) for i in range(9)
    ]
    p.settings.back_mode = "separate"
    second, _ = plan(p, MAGIC, Correction())
    assert second[:-1] == sheets[:-1] and second[-1][:-1] == sheets[-1][:-1]
    assert second[-1][-1]["face"] == "Dorso"
    assert second[-1][-1]["id"] == second[-1][-2]["id"]
    p.items = [Item(name="A", qty=56, front=f, card="oversized")] * 1
    p.items.append(Item(name="B", qty=56, front=f, card="oversized"))
    p.settings.gap_mm = 10
    planes, _ = plan(p, MAGIC, Correction())
    assert len(planes) == 28 and len(planes[0]) == 4
    assert planes[0][1]["x"] - planes[0][0]["x"] == pytest.approx(99.9)


def test_media():
    assert options(MAGIC)["InputSlot"] == "RearPaperFeed" and options(MAGIC)["Duplex"] == "None"
    assert options(BOND)["Ink"] == "MONO" and options(BOND)["PageSize"] == "Letter"
    media = [
        {
            "media-size": {"x-dimension": 21590, "y-dimension": 27940},
            "media-type": "stationery",
            "media-source": "tray-2",
        }
    ]
    assert paper_match(BOND, media) and not paper_match(MAGIC, media)


def test_ruler_100():
    page = PdfReader(BytesIO(ruler(BOND, Correction()))).pages[0]
    ops = page.get_contents().operations
    coords = [float(a[0]) for a, op in ops if op in (b"m", b"l")]
    assert (coords[1] - coords[0]) * 25.4 / 72 == pytest.approx(100, abs=0.01)


def test_mixed_documents(tmp_path):
    db = Archive(tmp_path)
    files = [build_pdf(fmt, datetime.now()) for fmt in ["letter", "a4"] * 2]
    s = documents(db, files, Setup())
    assert len(s["sheets"]) == 4 and s["profile"]["color"]
    assert sum("ajustada" in w for w in s["warnings"]) == 2
    assert all(float(page.mediabox.width) == pytest.approx(612) for page in PdfReader(BytesIO(db.export(s))).pages)
    assert not (tmp_path / "impresiones").exists()
    assert len(documents(db, files, Setup(sides="two"))["sheets"]) == 2
    db.forget(s["id"])
    with pytest.raises(ValueError):
        db.read(s, 1)


@pytest.mark.parametrize("mode", ["fit", "crop", "real"])
def test_photo(tmp_path, image_bytes, mode):
    s = photos(Archive(tmp_path), [image_bytes("PNG", (600, 800))], mode, 50, 70, 4, PHOTO)
    assert len(s["sheets"]) == 1


def test_docx(tmp_path, image_bytes):
    store, _ = stores(tmp_path)
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("word/media/image1.png", image_bytes("PNG", (2232, 3117)))
    items = extract(buf.getvalue(), store)
    assert len(items) == 9 and items[0].front.width == 744


def test_pin_specific_empty_slot(tmp_path, image_bytes):
    store, _ = stores(tmp_path)
    f = store.put(image_bytes("PNG"))
    p = Project(
        name="P",
        items=[Item(name="A", front=f, qty=2), Item(name="B", front=f, target=(1, 7))],
        settings=RenderSettings(gap_mm=4, bleed_mm=0.5),
    )
    sheets, _ = plan(p, MAGIC, Correction())
    assert sheets[0][7]["name"] == "B"
    assert sheets[0][0]["name"] == "A" and "sha" not in sheets[0][2]


def test_mixed_sizes(tmp_path, image_bytes):
    store, _ = stores(tmp_path)
    f = store.put(image_bytes("PNG"))
    p = Project(
        name="Mix",
        items=[Item(name="Magic", front=f, qty=2), Item(name="Plane", front=f, card="oversized")],
        settings=RenderSettings(gap_mm=4, bleed_mm=0.5),
    )
    sheets, _ = plan(p, MAGIC, Correction())
    assert len(sheets) == 1 and sum(1 for s in sheets[0] if s.get("sha")) == 3
