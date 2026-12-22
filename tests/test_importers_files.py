from pathlib import PurePosixPath

import pytest
from conftest import FIX, png_for
from pydantic import ValidationError

from proxies.importers.files import FilesInput, UploadedFile, classify, import_files, parse_quantities

SAMPLE = FIX / "sample"


def upload(*names: str, **overrides: bytes) -> list[UploadedFile]:
    return [UploadedFile(name=n, data=overrides.get(n, png_for(n))) for n in names]


def test_sample_folder_pairs_backs_and_quantities(ctx):
    files = [
        UploadedFile(name=f"sample/{p.relative_to(SAMPLE)}", data=p.read_bytes())
        for p in sorted(SAMPLE.rglob("*"))
        if p.is_file()
    ]
    r = import_files(FilesInput(files=files, card="euro"), ctx)
    assert r.errors == []
    assert [(i.name, i.qty, i.card) for i in r.items] == [
        ("alpha", 4, "euro"),
        ("beta", 2, "euro"),
        ("gamma", 1, "euro"),
    ]
    for item in r.items:
        assert item.back is not None
        assert ctx.store.get_path(item.back.sha256).read_bytes() == (SAMPLE / "back" / f"{item.name}.png").read_bytes()
        assert item.source["back_path"] == f"sample/back/{item.name}.png"


def test_suffix_pairing_shared_back_and_orphans(ctx):
    files = upload("alpha-front.png", "alpha_back.png", "b.png", "back.png", "zeta.back.png", ".DS_Store", "Thumbs.db")
    files.append(UploadedFile(name="notas.png", data=b"no soy imagen"))
    r = import_files(FilesInput(files=files), ctx)
    items = {i.name: i for i in r.items}
    assert sorted(items) == ["alpha", "b"]
    assert items["alpha"].back.sha256 != items["b"].back.sha256
    shared = ctx.store.put(png_for("back.png")).sha256
    assert items["b"].back.sha256 == shared
    assert sorted((e.ref, e.message.split(":")[0]) for e in r.errors) == [
        ("notas.png", "no es una imagen válida"),
        ("zeta.back.png", "dorso sin frente con el mismo nombre"),
    ]


def test_same_name_in_different_folders_do_not_mix(ctx):
    r = import_files(FilesInput(files=upload("a/front/x.png", "a/back/x.png", "b/x.png")), ctx)
    items = sorted(r.items, key=lambda i: i.source["path"])
    assert [(i.source["path"], i.back is not None) for i in items] == [("a/front/x.png", True), ("b/x.png", False)]


def test_role_front_and_back(ctx):
    r = import_files(FilesInput(files=upload("x/back/a.png", "b-back.png"), role="front"), ctx)
    assert [(i.name, i.back) for i in r.items] == [("b-back", None), ("a", None)]
    r = import_files(FilesInput(files=upload("d1.png", "d2.png"), role="back"), ctx)
    assert r.items == [] and len(r.images) == 2


def test_quantities_out_of_range_are_clamped(ctx):
    files = upload("a.png", "b.png", "c.png")
    files.append(UploadedFile(name="cards.txt", data=b"0 a.png\n150 b\nbasura\n2 c.png\n"))
    r = import_files(FilesInput(files=files), ctx)
    assert [(i.name, i.qty) for i in r.items] == [("a", 1), ("b", 99), ("c", 2)]
    assert [e.ref for e in r.errors] == ["a.png", "b.png"]


def test_parse_quantities_and_classify():
    assert parse_quantities("3 Alpha.png\n x \n2 beta") == {"alpha.png": 3, "alpha": 3, "beta": 2}
    assert classify(PurePosixPath("s/Backs/Uno.JPG")) == ("back", "s/uno", "Uno")
    assert classify(PurePosixPath("s/uno_front.png")) == ("front", "s/uno", "uno")
    assert classify(PurePosixPath("back.jpg")) == ("shared", "/back", "back")
    assert classify(PurePosixPath("win\\style.png".replace("\\", "/"))) == ("front", "win/style", "style")


def test_card_validated():
    with pytest.raises(ValidationError):
        FilesInput(files=[], card="gigante")
