"""Estado compartido de la app y errores HTTP uniformes: {"error": {"code", "message", "details"}}."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import requests
from fastapi import Request

from ..importers import ImportContext
from ..models import Project, utcnow
from ..scryfall import ScryfallClient
from ..store import ImageStore, NotFoundError, ProjectRepo


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def error_body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details}}


@dataclass
class AppState:
    data_dir: Path
    store: ImageStore
    repo: ProjectRepo
    scryfall: ScryfallClient
    http: requests.Session
    _locks: dict[str, threading.Lock] = field(default_factory=dict)
    _locks_guard: threading.Lock = field(default_factory=threading.Lock)

    @property
    def out_dir(self) -> Path:
        return self.data_dir / "out"

    def import_context(self) -> ImportContext:
        return ImportContext(store=self.store, scryfall=self.scryfall, http=self.http)

    def lock(self, project_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(project_id, threading.Lock())

    def load(self, project_id: str) -> Project:
        try:
            return self.repo.load(project_id)
        except NotFoundError as e:
            raise ApiError(404, "project_not_found", str(e)) from e

    def mutate(self, project_id: str, fn: Callable[[Project], None]) -> Project:
        """Carga, aplica `fn` y guarda bajo el lock del proyecto (sin pérdidas entre peticiones concurrentes)."""
        with self.lock(project_id):
            project = self.load(project_id)
            fn(project)
            project.updated_at = utcnow()
            self.repo.save(project)
            return project


def get_state(request: Request) -> AppState:
    return cast(AppState, request.app.state.proxies)
