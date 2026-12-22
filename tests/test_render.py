from pathlib import Path

import pytest
from pypdf import PdfReader

from proxies.models import Item, Project, RenderSettings
from proxies.render import default_filename, render_project
from proxies.store import ImageStore, NotFoundError

FIX = Path(__file__).parent / "fixtures"
SAMPLE = FIX / "sample"


@pytest.fixture
def store(tmp_path):
    return ImageStore(tmp_path / "data")


@pytest.fixture
def out(tmp_path, monkeypatch):
    # cwd vacío: nada debe escribirse relativo al directorio actual
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    return tmp_path / "out"


def put(store, path: Path):
    return store.put(path.read_bytes())


def sample_items(store, with_backs: bool = True) -> list[Item]:
    qty = {"alpha": 4, "beta": 2, "gamma": 1}
    return [
        Item(
            name=n,
            qty=q,
            front=put(store, SAMPLE / "front" / f"{n}.png"),
            back=put(store, SAMPLE / "back" / f"{n}.png") if with_backs else None,
        )
        for n, q in qty.items()
    ]


def pdf_pages(path: Path) -> int:
    return len(PdfReader(str(path)).pages)


def test_standard_and_oversized_groups(store, out):
    plane = Item(name="plano", front=put(store, FIX / "plane.png"), card="oversized", oversized=True)
    items = sample_items(store)
    project = Project(name="Mazo", items=[items[0], plane, *items[1:]])
    settings = RenderSettings(page="a4", fill_mixed=False)
    results = render_project(project, settings, store, out)

    std, over = results
    assert (std.kind, std.cards, std.card, std.per_page) == ("standard", 7, "mtg", 9)
    assert (std.cols, std.rows, std.rotated) == (3, 3, False)
    assert (over.kind, over.cards, over.card, over.per_page) == ("oversized", 1, "oversized", 4)
    assert std.pdf_path == out / "Mazo-a4-premium.pdf"
    assert over.pdf_path == out / "Mazo-a4-premium-oversized.pdf"
    assert (std.pages, over.pages) == (2, 2)  # frente + dorso
    assert (pdf_pages(std.pdf_path), pdf_pages(over.pdf_path)) == (2, 2)
    assert std.bleed_mm == 1.5 and std.warnings == []
    assert std.min_dpi == pytest.approx(300, abs=1)
    # el plano no tiene dorso propio → dorso genérico en store.root/generated, nunca en cwd
    assert (store.root / "generated" / "back-planechase-88.9x127.png").exists()
    assert not any(Path.cwd().iterdir())


def test_filename_and_assets_dir(store, out, tmp_path):
    project = Project(name="x", items=[Item(name="a", front=put(store, SAMPLE / "front" / "alpha.png"))])
    (r,) = render_project(project, RenderSettings(), store, out, filename="final.pdf", assets_dir=tmp_path / "assets")
    assert r.pdf_path == out / "final.pdf"
    assert (tmp_path / "assets" / "back-generic-63x88.png").exists()
    assert not (store.root / "generated").exists()


def test_backs_none_and_sha(store, out):
    items = sample_items(store, with_backs=False)
    (r,) = render_project(Project(name="n", items=items), RenderSettings(backs="none", quality="normal"), store, out)
    assert (r.pages, pdf_pages(r.pdf_path), r.bleed_mm) == (1, 1, 0.0)

    back = put(store, SAMPLE / "back" / "alpha.png")
    (r,) = render_project(Project(name="s", items=items), RenderSettings(backs=back.sha256), store, out)
    assert r.pages == 2
    assert not (store.root / "generated").exists()


def test_warnings_bleed_and_low_dpi(store, out, image_bytes):
    tiny = store.put(image_bytes("PNG", (200, 280)))
    project = Project(name="w", items=[Item(name="t", front=tiny)])
    (r,) = render_project(project, RenderSettings(page="carta", backs="none"), store, out)
    assert (r.per_page, r.rotated) == (8, True)
    assert any("sin sangrado cabrían 9/pág" in w for w in r.warnings)
    assert any("250 DPI" in w for w in r.warnings)
    (r,) = render_project(project, RenderSettings(page="carta", backs="none", bleed_mm=0.75), store, out)
    assert r.per_page == 9 and not any("sangrado" in w for w in r.warnings)


def test_empty_project_renders_nothing(store, out):
    assert render_project(Project(name="vacío"), RenderSettings(), store, out) == []
    assert not out.exists()


def test_mixed_card_sizes_rejected(store, out):
    front = put(store, SAMPLE / "front" / "alpha.png")
    project = Project(name="m", items=[Item(name="a", front=front), Item(name="b", front=front, card="euro")])
    with pytest.raises(ValueError, match="mezcla tamaños de carta"):
        render_project(project, RenderSettings(), store, out)


def test_missing_image_and_bad_filename(store, out, image_bytes):
    ghost = store.put(image_bytes("PNG", (10, 10)))
    store.get_path(ghost.sha256).unlink()
    project = Project(name="g", items=[Item(name="g", front=ghost)])
    with pytest.raises(NotFoundError):
        render_project(project, RenderSettings(), store, out)
    with pytest.raises(ValueError, match="directorios"):
        render_project(project, RenderSettings(), store, out, filename="../fuera.pdf")


def test_default_filename_is_safe():
    p = Project(name="../Mi mazo/2")
    name = default_filename(p, RenderSettings(page="carta", quality="normal"))
    assert name == "Mi_mazo_2-carta-normal.pdf"
    nameless = Project(name="///")
    assert default_filename(nameless, RenderSettings()) == f"{nameless.id}-a4-premium.pdf"


# ---------------------------------------------------------------- hoja mixta y dorso de planos

from proxies.render import plan_project  # noqa: E402


def mixed_project(store, planes: int, normals: int) -> Project:
    plane = Item(name="plano", qty=planes, front=put(store, FIX / "plane.png"), card="oversized", oversized=True)
    normal = Item(name="alpha", qty=normals, front=put(store, SAMPLE / "front" / "alpha.png"))
    return Project(name="Mixto", items=[normal, plane])


def summary(results):
    return [(r.kind, r.cards, r.pages, r.filler_cards) for r in results]


def test_mixed_sheet_saves_one_sheet(store, out):
    # 10 planos (4+4+2) y 40 normales (9x4 + 4): las 4 sueltas van con los 2 últimos planos → 7 hojas, no 8
    project = mixed_project(store, 10, 40)
    settings = RenderSettings(page="a4")
    results = render_project(project, settings, store, out)
    assert summary(results) == [("standard", 36, 8, 0), ("oversized", 10, 6, 4)]
    assert summary(plan_project(project, settings, store)) == summary(results)
    assert pdf_pages(results[0].pdf_path) == 8 and pdf_pages(results[1].pdf_path) == 6

    off = render_project(project, settings.model_copy(update={"fill_mixed": False}), store, out / "off")
    assert summary(off) == [("standard", 40, 10, 0), ("oversized", 10, 6, 0)]


def test_mixed_sheet_absorbs_whole_standard_group(store, out):
    project = mixed_project(store, 2, 5)
    results = render_project(project, RenderSettings(page="a4"), store, out)
    assert summary(results) == [("oversized", 2, 2, 5)]
    assert not (out / "Mixto-a4-premium.pdf").exists()


def test_mixed_sheet_only_when_it_saves_a_sheet(store, out):
    # último resto de normales = 6 > 5 que caben junto a 2 planos → sin cambios
    project = mixed_project(store, 2, 15)
    results = render_project(project, RenderSettings(page="a4"), store, out)
    assert summary(results) == [("standard", 15, 4, 0), ("oversized", 2, 2, 0)]
    # dorsos en un grupo y no en el otro: un PDF no puede alternar frente/dorso solo en una hoja
    settings = RenderSettings(page="a4", backs="none", oversized_backs="auto")
    assert summary(render_project(mixed_project(store, 2, 5), settings, store, out / "b")) == [
        ("standard", 5, 1, 0),
        ("oversized", 2, 2, 0),
    ]


def test_oversized_backs_planechase_and_image_warning(store, out, image_bytes):
    project = mixed_project(store, 1, 1)
    project.items = [i for i in project.items if i.oversized]
    (r,) = render_project(project, RenderSettings(page="a4"), store, out)
    assert (store.root / "generated" / "back-planechase-88.9x127.png").exists()
    assert r.pages == 2 and r.warnings == []
    square = store.put(image_bytes("PNG", (500, 500))).sha256
    (r,) = render_project(project, RenderSettings(page="a4", oversized_backs=square), store, out / "sq")
    assert any("se deformará" in w for w in r.warnings)
    (p,) = plan_project(project, RenderSettings(page="a4", oversized_backs=square), store)
    assert p.warnings == r.warnings
    (r,) = render_project(project, RenderSettings(page="a4", oversized_backs="none"), store, out / "none")
    assert r.pages == 1


def page_texts(path: Path) -> list[str]:
    return [p.extract_text() for p in PdfReader(str(path)).pages]


def test_mixed_across_all_sheets(store, out):
    # A4: 3 planos + 3 normales por hoja → 12 + 12 en 4 hojas (antes 3 de planos + 2 de normales)
    project = mixed_project(store, 12, 12)
    settings = RenderSettings(page="a4")
    results = render_project(project, settings, store, out)
    assert summary(results) == [("oversized", 12, 8, 12)]
    assert results[0].mixed_sheets == 4
    plan = plan_project(project, settings, store)
    assert summary(plan) == summary(results) and plan[0].mixed_sheets == 4
    assert not (out / "Mixto-a4-premium.pdf").exists()
    texts = page_texts(results[0].pdf_path)
    assert ["hoja mixta" in t for t in texts] == [True, False] * 4  # aviso de corte solo en los frentes


def test_mixed_sheets_grouped_at_the_end(store, out):
    # 40 planos + 20 normales: 8 hojas solo de planos, luego mixtas (3, 3, 2) con 11 normales; 9 al PDF estándar
    project = mixed_project(store, 40, 20)
    results = render_project(project, RenderSettings(page="a4", backs="none", oversized_backs="none"), store, out)
    assert summary(results) == [("standard", 9, 1, 0), ("oversized", 40, 11, 11)]
    assert results[1].mixed_sheets == 3
    texts = page_texts(results[1].pdf_path)
    assert ["hoja mixta" in t for t in texts] == [False] * 8 + [True] * 3
    assert all("oversized 88.9x127 mm" in t for t in texts[:8])  # hojas normales: tamaños en el pie
