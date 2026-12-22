"""Último uso conocido y decisión de avisar. Funciones puras + carga/guardado atómico."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path

# No repetir el aviso antes de esto aunque siga sin usarse (el timer corre a diario y al iniciar sesión).
QUIET = timedelta(hours=20)


@dataclass(frozen=True)
class State:
    counter: int | None = None  # último printer-impressions-completed visto
    last_used: datetime | None = None
    last_notified: datetime | None = None


class Decision(StrEnum):
    OK = "ok"
    QUIET = "quiet"  # habría que avisar, pero ya se avisó hace poco
    PRINT = "print"  # avisar con acción «imprimir hoja de mantenimiento»
    POWER_ON = "power_on"  # sin uso y la impresora no responde: avisar que se encienda


def observe(state: State, now: datetime, *, counter: int | None, last_job: datetime | None) -> State:
    """Actualiza el último uso con lo observado ahora.

    - El contador cambió desde la última vez → se usó (desde cualquier dispositivo) entre medias: `now`.
    - Un trabajo completado en CUPS más reciente que `last_used` → esa fecha.
    - Primera observación sin datos → el reloj empieza ahora (no avisar el primer día).
    """
    last_used = state.last_used
    if counter is not None and state.counter is not None and counter != state.counter:
        last_used = now
    if last_job is not None and (last_used is None or last_job > last_used):
        last_used = last_job
    return replace(
        state,
        counter=counter if counter is not None else state.counter,
        last_used=last_used or now,
    )


def idle_days(state: State, now: datetime) -> float:
    return 0.0 if state.last_used is None else (now - state.last_used).total_seconds() / 86400


def decide(state: State, now: datetime, *, threshold_days: int, reachable: bool) -> Decision:
    if idle_days(state, now) < threshold_days:
        return Decision.OK
    if state.last_notified is not None and now - state.last_notified < QUIET:
        return Decision.QUIET
    return Decision.PRINT if reachable else Decision.POWER_ON


def load_state(path: Path) -> State:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return State()

    def dt(key: str) -> datetime | None:
        v = raw.get(key)
        return datetime.fromisoformat(v) if v else None

    counter = raw.get("counter")
    return State(
        counter=counter if isinstance(counter, int) else None,
        last_used=dt("last_used"),
        last_notified=dt("last_notified"),
    )


def save_state(state: State, path: Path) -> None:
    data = {k: v.isoformat() if isinstance(v, datetime) else v for k, v in asdict(state).items()}
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
