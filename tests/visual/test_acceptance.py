"""Comparación con los ejemplos locales. No incorporar los originales a Git."""

import io
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader

from impresion.domain.profiles import MAGIC, Correction
from impresion.domain.studio import prepare_project
from impresion.layout.cards import plan
from impresion.storage.archive import Archive
from impresion.storage.repository import stores

ROOT = Path(__file__).resolve().parents[2] / "local"
PT = 72 / 25.4


@pytest.mark.parametrize(
    ("name", "pages", "total", "w", "h", "gap"),
    [
        ("storm", 7, 62, 64, 89, 4),
        ("planechase", 28, 112, 89.9, 128, 10),
    ],
)
def test_pdf_and_corners(tmp_path, name, pages, total, w, h, gap):
    pdf = ROOT / (name + ".pdf")
    if not pdf.exists():
        pytest.skip("Ejemplo local ausente")
    db = Archive(tmp_path)  # los originales solo se leen
    store, repo = stores(ROOT)
    project = repo.load(name)
    project.settings.numbers = False
    snap = prepare_project(db, store, project)
    assert len(snap["sheets"]) == pages
    actual = PdfReader(pdf)
    assert len(actual.pages) == pages
    observed = 0
    for i, (page, sheet) in enumerate(zip(actual.pages, snap["sheets"], strict=True), 1):
        assert float(page.mediabox.width) / PT == pytest.approx(210, abs=0.01)
        assert float(page.mediabox.height) / PT == pytest.approx(297, abs=0.01)
        slots = sheet["slots"]
        assert len(slots) == (9 if name == "storm" else 4)
        assert slots[1]["x"] - slots[0]["x"] == pytest.approx(w + gap)
        assert slots[-1]["y"] - slots[-2]["y"] == pytest.approx(0)
        assert slots[-1]["y"] - slots[0]["y"] == pytest.approx((h + gap) * (2 if name == "storm" else 1))
        occupied = [s for s in slots if "sha" in s]
        original = PdfReader(io.BytesIO(db.read(snap, i))).pages[0]
        assert original.get_contents().get_data() == page.get_contents().get_data()
        matrices = [[float(c) for c in values] for values, op in page.get_contents().operations if op == b"cm"]
        assert len(matrices) == len(occupied)
        observed += len(matrices)
        for slot, matrix in zip(occupied, matrices, strict=True):
            assert matrix == pytest.approx([w * PT, 0, 0, h * PT, slot["x"] * PT, (297 - h - slot["y"]) * PT], abs=0.02)
            assert slot["bleed"] == 0.5
        for obj in page["/Resources"]["/XObject"].values():
            xobj = obj.get_object()
            assert not xobj.get("/SMask")
            im = Image.open(io.BytesIO(xobj.get_data()))
            assert im.size == (round(w * 720 / 25.4), round(h * 720 / 25.4))
            for x in (1, im.width - 2):
                for y in (1, im.height - 2):
                    rgb = im.getpixel((x, y))
                    assert min(rgb) < 240 and rgb != (119, 119, 119)
    assert observed == total
    if name == "storm":
        assert project.items[33].back and project.items[33].name.startswith("Ral")
        assert project.items[53].name == "Brain Freeze"
        assert slots[0]["name"] == "Underworld Breach" and slots[7]["name"] == "The One Ring"
        assert slots[8]["x"] + w / 2 == 173 and slots[8]["y"] + h / 2 == 241.5
        assert "sha" not in slots[8] and any("lowres" in w for w in snap["warnings"])
        project.items[33].back_target = (7, 8)
        sheets, _ = plan(project, MAGIC, Correction())
        assert sheets[-1][-1]["sha"] == project.items[33].back.sha256
        assert [s["sha"] for sh in sheets for s in sh if s["face"] == "Frente"] == [
            t.front.sha256 for t in project.items
        ]
