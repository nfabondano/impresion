"""Persistencia en disco sin base de datos.

    <root>/images/<sha256>.<ext>   imágenes direccionadas por contenido (ImageStore)
    <root>/thumbs/<sha256>.jpg     miniaturas JPEG de THUMB_HEIGHT px de alto
    <root>/urls/<sha256(url)>      sha256 de la imagen bajada de esa URL (ImageStore.remember/recall)
    <root>/projects/<id>.json      proyectos (ProjectRepo)

Toda escritura es atómica: fichero temporal `.tmp` en el mismo directorio + fsync + os.replace.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import tempfile
from pathlib import Path
from typing import get_args

from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError

from .models import ID_RE, SHA256_RE, ImageExt, ImageRef, Project

log = logging.getLogger(__name__)

THUMB_HEIGHT = 300
_FORMAT_EXT: dict[str, ImageExt] = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
_EXTS: tuple[ImageExt, ...] = get_args(ImageExt)


class NotFoundError(KeyError):
    """Imagen o proyecto inexistente."""

    def __str__(self) -> str:  # KeyError.__str__ añade comillas
        return str(self.args[0]) if self.args else ""


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class ImageStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.images_dir = root / "images"
        self.thumbs_dir = root / "thumbs"
        self.urls_dir = root / "urls"

    def remember(self, url: str, ref: ImageRef) -> None:
        """Asocia `url` a una imagen ya guardada. Solo para URLs versionadas (Scryfall añade `?<timestamp>`)."""
        atomic_write(self._url_path(url), ref.sha256.encode())

    def recall(self, url: str) -> ImageRef | None:
        """ImageRef de lo bajado antes desde `url`, o None si no consta o la imagen ya no está en el store."""
        try:
            sha = self._url_path(url).read_text().strip()
            return self.ref(sha).model_copy(update={"source_url": url})
        except OSError, NotFoundError:
            return None

    def _url_path(self, url: str) -> Path:
        return self.urls_dir / hashlib.sha256(url.encode()).hexdigest()

    def put(self, data: bytes, source_url: str | None = None) -> ImageRef:
        """Guarda la imagen (idempotente). ValueError si no es PNG, JPEG o WebP legible."""
        try:
            with Image.open(io.BytesIO(data)) as im:
                fmt, (width, height) = im.format, im.size
                im.verify()
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as e:
            raise ValueError(f"no es una imagen válida: {e}") from e
        ext = _FORMAT_EXT.get(fmt or "")
        if ext is None:
            raise ValueError(f"formato de imagen no soportado: {fmt} (usa PNG, JPEG o WebP)")
        sha = hashlib.sha256(data).hexdigest()
        path = self.images_dir / f"{sha}.{ext}"
        if not path.exists():
            atomic_write(path, data)
        return ImageRef(sha256=sha, ext=ext, width=width, height=height, source_url=source_url)

    def get_path(self, sha256: str) -> Path:
        _check_sha(sha256)
        for ext in _EXTS:
            path = self.images_dir / f"{sha256}.{ext}"
            if path.exists():
                return path
        raise NotFoundError(f"imagen no encontrada: {sha256}")

    def ref(self, sha256: str) -> ImageRef:
        """ImageRef de una imagen ya guardada (lee solo la cabecera)."""
        path = self.get_path(sha256)
        with Image.open(path) as im:
            width, height = im.size
        ext = path.suffix.lstrip(".")
        assert ext in _EXTS
        return ImageRef(sha256=sha256, ext=ext, width=width, height=height)

    def thumb(self, sha256: str) -> Path:
        """JPEG de THUMB_HEIGHT px de alto (sin ampliar), generado una vez."""
        src = self.get_path(sha256)
        out = self.thumbs_dir / f"{sha256}.jpg"
        if out.exists():
            return out
        with Image.open(src) as im:
            rgb = im.convert("RGB")
        h = min(THUMB_HEIGHT, rgb.height)
        w = max(1, round(rgb.width * h / rgb.height))
        buf = io.BytesIO()
        rgb.resize((w, h), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=85)
        atomic_write(out, buf.getvalue())
        return out


class ProjectRepo:
    def __init__(self, root: Path) -> None:
        self.dir = root / "projects"

    def _path(self, project_id: str) -> Path:
        if not ID_RE.match(project_id):
            raise NotFoundError(f"id de proyecto inválido: {project_id!r}")
        return self.dir / f"{project_id}.json"

    def save(self, project: Project) -> None:
        atomic_write(self._path(project.id), project.model_dump_json(indent=2).encode())

    def load(self, project_id: str) -> Project:
        path = self._path(project_id)
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            raise NotFoundError(f"proyecto no encontrado: {project_id}") from None
        return Project.model_validate_json(raw)

    def list(self) -> list[Project]:
        """Proyectos legibles, del más reciente al más antiguo. Los JSON corruptos se registran y se omiten."""
        out: list[Project] = []
        for path in sorted(self.dir.glob("*.json")):
            try:
                out.append(Project.model_validate_json(path.read_bytes()))
            except (OSError, ValidationError) as e:
                log.warning("proyecto ilegible %s: %s", path, e)
        return sorted(out, key=lambda p: p.updated_at, reverse=True)

    def delete(self, project_id: str) -> None:
        try:
            self._path(project_id).unlink()
        except FileNotFoundError:
            raise NotFoundError(f"proyecto no encontrado: {project_id}") from None


def _check_sha(sha256: str) -> None:
    if not SHA256_RE.match(sha256):
        raise NotFoundError(f"sha256 inválido: {sha256!r}")
