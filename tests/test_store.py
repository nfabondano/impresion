import json
import os
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image

from proxies import store as store_mod
from proxies.models import Project
from proxies.store import ImageStore, NotFoundError, ProjectRepo


@pytest.fixture
def images(tmp_path):
    return ImageStore(tmp_path)


@pytest.fixture
def repo(tmp_path):
    return ProjectRepo(tmp_path)


@pytest.mark.parametrize(("fmt", "ext"), [("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp")])
def test_put_detects_format(images, image_bytes, fmt, ext):
    data = image_bytes(fmt, (40, 60))
    ref = images.put(data, source_url="https://example.test/x")
    assert (ref.ext, ref.width, ref.height, ref.source_url) == (ext, 40, 60, "https://example.test/x")
    path = images.get_path(ref.sha256)
    assert path == images.images_dir / f"{ref.sha256}.{ext}"
    assert path.read_bytes() == data


def test_put_is_idempotent(images, image_bytes):
    data = image_bytes("PNG", (10, 10))
    assert images.put(data).sha256 == images.put(data).sha256
    assert len(list(images.images_dir.iterdir())) == 1


@pytest.mark.parametrize("kind", ["texto", "vacío", "png truncado"])
def test_put_rejects_non_image(images, image_bytes, kind):
    data = {"texto": b"hola", "vacío": b"", "png truncado": image_bytes("PNG")[:100]}[kind]
    with pytest.raises(ValueError, match="no es una imagen"):
        images.put(data)
    assert not images.images_dir.exists() or not any(images.images_dir.iterdir())


def test_put_rejects_unsupported_format(images, image_bytes):
    with pytest.raises(ValueError, match="no soportado: GIF"):
        images.put(image_bytes("GIF", (10, 10)))


@pytest.mark.parametrize("sha", ["0" * 64, "../../etc/passwd", "ABC"])
def test_get_path_missing_or_invalid(images, sha):
    with pytest.raises(NotFoundError):
        images.get_path(sha)
    with pytest.raises(KeyError):  # contrato: NotFoundError es KeyError
        images.thumb(sha)


def test_thumb_height_cached_and_no_upscale(images, image_bytes, monkeypatch):
    tall = images.put(image_bytes("PNG", (745, 1040)))
    small = images.put(image_bytes("PNG", (50, 70)))
    t = images.thumb(tall.sha256)
    with Image.open(t) as im:
        assert (im.format, im.size) == ("JPEG", (215, 300))
    with Image.open(images.thumb(small.sha256)) as im:
        assert im.size == (50, 70)

    def fail(*_a, **_k):
        raise AssertionError("no debe regenerarse")

    monkeypatch.setattr(store_mod, "atomic_write", fail)
    assert images.thumb(tall.sha256) == t


def test_repo_roundtrip_list_delete(repo):
    now = datetime.now(UTC)
    old = Project(name="viejo", updated_at=now - timedelta(days=1))
    new = Project(name="nuevo", updated_at=now)
    repo.save(old)
    repo.save(new)
    assert repo.load(old.id) == old
    assert [p.name for p in repo.list()] == ["nuevo", "viejo"]
    repo.delete(old.id)
    assert [p.id for p in repo.list()] == [new.id]
    with pytest.raises(NotFoundError):
        repo.load(old.id)
    with pytest.raises(NotFoundError):
        repo.delete(old.id)


def test_repo_list_empty_and_skips_corrupt(repo, caplog):
    assert repo.list() == []
    p = Project(name="ok")
    repo.save(p)
    (repo.dir / "roto.json").write_text("{no json", encoding="utf-8")
    (repo.dir / "ajeno.json").write_text(json.dumps({"x": 1}), encoding="utf-8")
    assert [x.id for x in repo.list()] == [p.id]
    assert caplog.text.count("proyecto ilegible") == 2


@pytest.mark.parametrize("bad", ["../fuera", "a/b", "", "x" * 65])
def test_repo_rejects_invalid_ids(repo, bad):
    with pytest.raises(NotFoundError):
        repo.load(bad)
    with pytest.raises(NotFoundError):
        repo.delete(bad)


def test_repo_save_is_atomic(repo, monkeypatch):
    p = Project(name="original")
    repo.save(p)
    path = repo.dir / f"{p.id}.json"
    before = path.read_bytes()

    def boom(*_a, **_k):
        raise OSError("disco lleno")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="disco lleno"):
        repo.save(p.model_copy(update={"name": "cambiado"}))
    assert path.read_bytes() == before
    assert sorted(x.name for x in repo.dir.iterdir()) == [f"{p.id}.json"]  # sin .tmp huérfanos


def test_remember_recall_url(images, image_bytes):
    url = "https://cards.scryfall.io/png/front/a/b/x.png?1700000000"
    assert images.recall(url) is None
    ref = images.put(image_bytes("PNG"), source_url=url)
    images.remember(url, ref)
    again = images.recall(url)
    assert again == ref and again.source_url == url
    assert images.recall(url.replace("1700000000", "1800000000")) is None  # otra versión de la imagen

    images.get_path(ref.sha256).unlink()
    assert images.recall(url) is None  # la imagen desapareció del store
    images._url_path(url).write_text("basura")
    assert images.recall(url) is None
