import pytest
from pydantic import ValidationError

from proxies.models import ImageRef, Item, Project, RenderSettings

SHA = "a" * 64


def ref(sha: str = SHA) -> ImageRef:
    return ImageRef(sha256=sha, ext="png", width=745, height=1040)


def test_defaults():
    s = RenderSettings()
    assert (s.page, s.quality, s.bleed_mm) == ("a4", "premium", None)
    assert (s.backs, s.cut_lines, s.margin_mm) == ("auto", "marks", 5.0)
    p = Project(name="x")
    assert p.items == [] and p.settings == RenderSettings()
    assert p.created_at.tzinfo is not None
    assert Item(name="a", front=ref()).id != Item(name="a", front=ref()).id


@pytest.mark.parametrize("backs", ["none", "auto", SHA])
def test_backs_accepts(backs):
    assert RenderSettings(backs=backs).backs == backs


@pytest.mark.parametrize("backs", ["ruta/dorso.png", "A" * 64, "a" * 63, ""])
def test_backs_rejects(backs):
    with pytest.raises(ValidationError):
        RenderSettings(backs=backs)


def test_page_and_card_validated():
    assert RenderSettings(page="210x297").page == "210x297"
    with pytest.raises(ValidationError, match="tamaño de página desconocido"):
        RenderSettings(page="b5")
    assert Item(name="a", front=ref(), card="59x92r3").card == "59x92r3"
    with pytest.raises(ValidationError, match="tamaño de carta desconocido"):
        Item(name="a", front=ref(), card="gigante")


@pytest.mark.parametrize("qty", [0, 100])
def test_qty_bounds(qty):
    with pytest.raises(ValidationError):
        Item(name="a", front=ref(), qty=qty)


def test_image_ref_rejects_bad_sha_and_ext():
    with pytest.raises(ValidationError):
        ImageRef(sha256="../../etc/passwd", ext="png", width=1, height=1)
    with pytest.raises(ValidationError):
        ImageRef(sha256=SHA, ext="gif", width=1, height=1)


def test_project_json_roundtrip():
    p = Project(
        name="Mazo",
        items=[Item(name="a", qty=3, front=ref(), back=ref("b" * 64), oversized=True, card="oversized")],
        settings=RenderSettings(page="carta", bleed_mm=0.75, offset_back_mm=(0.5, -0.3), backs=SHA),
    )
    again = Project.model_validate_json(p.model_dump_json())
    assert again == p
    assert again.settings.offset_back_mm == (0.5, -0.3)
