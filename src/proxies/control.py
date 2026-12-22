"""¿Hace falta una hoja de control antes de imprimir?

Dos hojas posibles:
- mantenimiento (inyectores): la impresora lleva ≥ umbral días sin imprimir. El dato lo mantiene el proyecto hermano
  `impresora` (timer diario) en `$XDG_STATE_HOME/impresora/state.json`; aquí solo se lee, sin importarlo ni lanzarlo.
- calibración: el perfil de papel nunca se calibró (regla de 100 mm y, con dorsos, offset del dorso).

`control_needs` es puro; `read_idle` es la única función que toca disco.
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from .printing import PaperProfile

ControlKind = Literal["mantenimiento", "calibracion"]

# Valores por defecto de impresora/config.py
IMPRESORA_THRESHOLD_DAYS = 7
IMPRESORA_PRINTER = "L8180"


class ControlNeed(BaseModel):
    kind: ControlKind
    reason: str  # para el usuario, con cifras
    command: str  # comando exacto que imprime la hoja


@dataclass(frozen=True)
class IdleInfo:
    last_used: datetime  # con zona horaria
    threshold_days: int
    printer: str  # cola CUPS que vigila impresora


def control_needs(
    profile_name: str, profile: PaperProfile, *, duplex: bool, idle: IdleInfo | None, now: datetime
) -> list[ControlNeed]:
    """Hojas de control pendientes para imprimir con `profile`; `duplex` = el PDF lleva dorsos."""
    needs: list[ControlNeed] = []
    queue = profile.printer.split("/")[0] if profile.printer else None  # instancia L8180/bond → cola L8180
    if idle is not None and queue in (None, idle.printer):
        days = (now - idle.last_used).total_seconds() / 86400
        if days >= idle.threshold_days:  # misma regla que `impresora check`
            needs.append(
                ControlNeed(
                    kind="mantenimiento",
                    reason=f"{int(days)} días sin imprimir (umbral {idle.threshold_days})",
                    command="impresora maintenance",
                )
            )
    if profile.calibrated_on is None:
        what = "escala (regla de 100 mm)"
        if duplex and profile.duplex != "none":
            what += " y offset del dorso"
        needs.append(
            ControlNeed(
                kind="calibracion",
                reason=f"perfil {profile_name} sin calibrar: {what}; "
                f"luego proxies profile {profile_name} --offset-back dx,dy",
                command=f"proxies calib --profile {profile_name} --print",
            )
        )
    return needs


# ---------------------------------------------------------------- estado de impresora


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


def impresora_state_path() -> Path:
    return _xdg("XDG_STATE_HOME", ".local/state") / "impresora" / "state.json"


def impresora_config_path() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "impresora" / "config.toml"


def _impresora_config(path: Path) -> tuple[int, str]:
    """(umbral, cola) de config.toml; lo que falte o no valga → valores por defecto de impresora."""
    try:
        data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError, tomllib.TOMLDecodeError, UnicodeDecodeError:
        data = {}
    threshold, printer = data.get("threshold_days"), data.get("printer")
    if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold < 1:
        threshold = IMPRESORA_THRESHOLD_DAYS
    if not isinstance(printer, str) or not printer:
        printer = IMPRESORA_PRINTER
    return threshold, printer


def read_idle(state: Path | None = None, config: Path | None = None) -> IdleInfo | None:
    """Último uso según `impresora`; None si no hay datos legibles (sin `impresora`, archivo roto…)."""
    try:
        raw = json.loads((state or impresora_state_path()).read_text(encoding="utf-8"))
        last_used = datetime.fromisoformat(raw["last_used"])
    except OSError, ValueError, KeyError, TypeError:
        return None
    if last_used.tzinfo is None:
        last_used = last_used.replace(tzinfo=UTC)
    threshold, printer = _impresora_config(config or impresora_config_path())
    return IdleInfo(last_used, threshold, printer)
