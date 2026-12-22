"""Configuración (`~/.config/impresora/config.toml`) y rutas XDG. Todo tiene valor por defecto."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Page = Literal["letter", "a4"]
PAGES: tuple[Page, ...] = ("letter", "a4")

EXAMPLE = """\
# Cola CUPS de la impresora (`lpstat -e`)
printer = "L8180"
# URI IPP de la propia impresora para leer tintas y contador. Por defecto: la de `lpstat -v <printer>`.
# uri = "ipp://192.168.1.50/ipp/print"
# Días sin imprimir antes de avisar
threshold_days = 7
# Tamaño de la hoja de mantenimiento: letter | a4
page = "letter"
"""


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


def config_path() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "impresora" / "config.toml"


def state_path() -> Path:
    return _xdg("XDG_STATE_HOME", ".local/state") / "impresora" / "state.json"


@dataclass(frozen=True)
class Config:
    printer: str = "L8180"
    uri: str | None = None
    threshold_days: int = 7
    page: Page = "letter"

    @property
    def cups_uri(self) -> str:
        """Cola en el CUPS local: historial de trabajos de este PC."""
        return f"ipp://localhost/printers/{self.printer}"


def load_config(path: Path | None = None) -> Config:
    path = path or config_path()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config()
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"{path}: {e}") from e
    unknown = set(data) - {"printer", "uri", "threshold_days", "page"}
    if unknown:
        raise ValueError(f"{path}: claves desconocidas {sorted(unknown)}")
    cfg = Config(**data)
    if not isinstance(cfg.threshold_days, int) or cfg.threshold_days < 1:
        raise ValueError(f"{path}: threshold_days debe ser un entero ≥ 1")
    if cfg.page not in PAGES:
        raise ValueError(f"{path}: page debe ser uno de {PAGES}")
    return cfg
