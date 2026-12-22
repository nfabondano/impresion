"""Papel, color y caras elegidos por la persona: reglas de la L8180, dorsos y dos pasadas."""

from io import BytesIO

import pytest
from fpdf import FPDF
from pydantic import ValidationError
from pypdf import PdfReader

from impresion.domain.profiles import PHOTO, Correction, Setup
from impresion.domain.studio import prepare_project, setup
from impresion.layout.cards import plan, reverse
from impresion.layout.paper import documents
from impresion.printer.device import GRACE, options, verdict
from impresion.storage.archive import Archive
from proxies.models import Item, Project, RenderSettings
from proxies.store import ImageStore

DUPLEX = Setup(sides="two")


def pages(count):
    pdf = FPDF(format="letter")
    pdf.set_font("Helvetica", size=40)
    for n in range(1, count + 1):
        pdf.add_page()
        pdf.text(20, 40, f"pagina{n}")
    return bytes(pdf.output())


def texts(db, snap):
    return [page.extract_text().strip() for page in PdfReader(BytesIO(db.export(snap))).pages]


def test_defaults_are_colour():
    assert Setup().profile().color and Setup().profile().slot == "Cassette2"
    assert PHOTO.profile().media == "PMPHOTO_HIGH" and PHOTO.profile().page == "A4"


@pytest.mark.parametrize("wrong", [dict(page="Legal"), dict(kind="glossy", color=False)])
def test_combinations_the_printer_rejects(wrong):
    with pytest.raises(ValidationError):
        Setup(**wrong)


@pytest.mark.parametrize(
    "chosen, automatic",
    [
        (DUPLEX, True),
        (Setup(kind="matte", sides="two"), True),
        (Setup(kind="glossy", sides="two"), False),
        (Setup(page="Legal", slot="RearPaperFeed", sides="two"), False),
        (Setup(), False),
    ],
)
def test_automatic_duplex(chosen, automatic):
    assert chosen.automatic is automatic and chosen.profile().duplex is automatic
    assert options(chosen.profile())["Duplex"] == ("DuplexNoTumble" if automatic else "None")


def test_gray_a4_in_tray_two():
    sent = options(Setup(page="A4", color=False).profile())
    assert (sent["PageSize"], sent["InputSlot"], sent["MediaType"], sent["Ink"]) == (
        "A4",
        "Cassette2",
        "PLAIN_NORMAL",
        "MONO",
    )


def test_manual_documents_keep_the_pile_in_order(tmp_path):
    db = Archive(tmp_path)
    front = documents(db, [pages(3)], Setup(page="Letter", kind="glossy", sides="two"))
    assert texts(db, front) == ["pagina1", "pagina3"]
    assert texts(db, db.get("snapshot", front["other"])) == ["pagina2", ""]
    assert "other" not in documents(db, [pages(1)], Setup(kind="glossy", sides="two"))


@pytest.fixture
def cards(tmp_path, image_bytes):
    db, store = Archive(tmp_path), ImageStore(tmp_path / "store")
    face, own, common = (store.put(image_bytes("PNG", color=(n, 9, 9))) for n in (10, 90, 200))
    items = [
        Item(name="A", front=face, back=own, paper="plain"),
        Item(name="B", front=face, qty=2, paper="plain"),
    ]
    settings = RenderSettings(gap_mm=4, bleed_mm=0.5, resample_dpi=720, backs=common.sha256)
    return db, store, Project(name="P", items=items, settings=settings), own.sha256, common.sha256


def test_backs_land_behind_their_fronts(cards):
    _, _, project, own, common = cards
    profile = DUPLEX.profile()
    (sheet,), _ = plan(project, profile, Correction(), None, "plain", True)
    behind = reverse(sheet, profile, Correction())
    assert [s.get("back") for s in sheet[:4]] == [own, common, common, None]
    for front, back in zip(sheet, behind, strict=True):
        assert front["x"] + front["w"] / 2 + back["x"] + back["w"] / 2 == pytest.approx(profile.width)
        assert back["y"] == front["y"] and back.get("sha") == front.get("back")


def test_two_sided_cards_share_one_sheet(cards):
    db, store, project, *_ = cards
    one = prepare_project(db, store, project, paper="plain")
    assert one["sheets"][0]["pages"] == 1
    db.save("settings", "setup-plain", DUPLEX.model_dump())
    two = prepare_project(db, store, project, paper="plain")
    assert two["id"] != one["id"] and two["sheets"][0]["pages"] == 2 and not two.get("other")


def test_glossy_cards_print_in_two_passes(cards):
    db, store, project, *_ = cards
    for item in project.items:
        item.paper = "glossy"
    db.save("settings", "setup-glossy", PHOTO.model_copy(update={"sides": "two"}).model_dump())
    assert setup(db, "glossy").manual
    front = prepare_project(db, store, project)
    back = db.get("snapshot", front["other"])
    assert [s["pages"] for s in front["sheets"] + back["sheets"]] == [1, 1]
    assert back["side"] == "back" and back["title"].endswith("Dorsos")
    assert prepare_project(db, store, project)["id"] == front["id"]


def job(state):
    return {"job-id": 7, "job-state": state}


@pytest.mark.parametrize(
    "sent, printing, done, attempt, expected",
    [
        (9, [], [job(9)], {}, "Terminada"),
        (9, [], [], {"epson": [7]}, "Terminada"),
        (9, [job(5)], [], {}, "Imprimiendo"),
        (5, [], [job(9)], {}, "Imprimiendo"),
        (9, [], [], {"started": 1000 - GRACE + 5}, "Imprimiendo"),
        (9, [], [], {"started": 1000 - GRACE - 5}, "Revisar"),
        (8, [], [], {}, "Cancelada"),
        (9, [], [job(8)], {}, "Cancelada"),
    ],
)
def test_only_real_doubt_asks(monkeypatch, sent, printing, done, attempt, expected):
    monkeypatch.setattr("impresion.printer.device.time", lambda: 1000)
    assert verdict(sent, printing, done, attempt) == expected
