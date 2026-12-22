"""Metadatos persistentes y PDF por contenido. Los PDF privados solo viven en RAM."""

import json
import sqlite3
import time
from collections.abc import Iterable
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from pypdf import PdfReader, PdfWriter

from impresion.domain.profiles import Profile
from proxies.store import NotFoundError, atomic_write

Record = dict[str, Any]


class Archive:
    def __init__(self, root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.lock = RLock()
        self.volatile: dict[tuple[str, int], bytes] = {}
        self.expires: dict[str, float] = {}
        with closing(self.connect()) as c:
            c.execute("CREATE TABLE IF NOT EXISTS records(kind TEXT,id TEXT,value TEXT,PRIMARY KEY(kind,id))")

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.root / "estudio.sqlite", timeout=15, autocommit=True)

    def save(self, kind: str, key: str, value: Record) -> Record:
        with closing(self.connect()) as c:
            c.execute("INSERT OR REPLACE INTO records VALUES(?,?,?)", (kind, key, json.dumps(value, allow_nan=False)))
        return value

    def get(self, kind: str, key: str, default: Record | None = None) -> Record:
        with closing(self.connect()) as c:
            row = c.execute("SELECT value FROM records WHERE kind=? AND id=?", (kind, key)).fetchone()
        if row:
            value: Record = json.loads(row[0])
            return value
        if default is not None:
            return default
        raise NotFoundError("No se encontró el registro solicitado.")

    def all(self, kind: str) -> list[Record]:
        with closing(self.connect()) as c:
            return [
                json.loads(r[0])
                for r in c.execute("SELECT value FROM records WHERE kind=? ORDER BY rowid DESC", (kind,))
            ]

    def snapshot(
        self,
        profile: Profile,
        title: str,
        outputs: Iterable[tuple[bytes, list[Record]]],
        warnings: list[str],
        *,
        private: bool = False,
        **meta: Any,
    ) -> Record:
        sheets = []
        key = uuid4().hex
        if private:
            self.expire()
            self.expires[key] = time.monotonic() + (14400 if meta.get("side") == "back" else 1800)
        for n, (data, slots) in enumerate(outputs, 1):
            pages = PdfReader(BytesIO(data)).pages
            if not 1 <= len(pages) <= 1 + int(profile.duplex):
                raise ValueError("Número de caras incompatible.")
            for page in pages:
                box = page.mediabox
                if any(
                    abs(float(pt) * 25.4 / 72 - mm) > 0.05
                    for pt, mm in zip((box.width, box.height), (profile.width, profile.height), strict=True)
                ):
                    raise ValueError("El tamaño del PDF no coincide con el perfil.")
            digest = sha256(data).hexdigest()
            if private:
                self.volatile[key, n] = data
            else:
                file = self.root / "impresiones" / f"{digest}.pdf"
                if not file.exists():
                    atomic_write(file, data)
            sheets.append(dict(n=n, slots=slots, hash=digest, pages=len(pages)))
        if not sheets:
            raise ValueError("No hay hojas para preparar.")
        return self.save(
            "snapshot",
            key,
            dict(
                id=key,
                title=title,
                sheets=sheets,
                warnings=warnings,
                private=private,
                profile=profile.model_dump(),
                created=time.time(),
                **meta,
            ),
        )

    def read(self, snap: Record, n: int) -> bytes:
        if not 1 <= n <= len(snap["sheets"]):
            raise ValueError("Hoja fuera de rango.")
        digest = snap["sheets"][n - 1]["hash"]
        if snap["private"]:
            self.expire()
            data = self.volatile.get((snap["id"], n))
            if not data:
                raise ValueError("Documento privado caducado. Vuelve a cargar el original.")
        else:
            data = (self.root / "impresiones" / f"{digest}.pdf").read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError("El PDF cambió. Prepara una copia nueva.")
        return data

    def export(self, snap: Record) -> bytes:
        writer = PdfWriter()
        for s in snap["sheets"]:
            writer.append(BytesIO(self.read(snap, s["n"])))
        out = BytesIO()
        writer.write(out)
        return out.getvalue()

    def expire(self) -> None:
        for key, limit in list(self.expires.items()):
            if limit < time.monotonic():
                active = any(
                    r["snapshot"] == key and r["state"] not in ("Confirmada", "Terminada", "Cerrada")
                    for r in self.all("run")
                )
                if not active:
                    self.forget(key)

    def forget(self, key: str) -> None:
        self.expires.pop(key, None)
        for k in list(self.volatile):
            if k[0] == key:
                self.volatile.pop(k, None)
