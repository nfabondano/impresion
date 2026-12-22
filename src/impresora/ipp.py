"""Consultas IPP con `ipptool -X` (salida plist) y `lpstat`. Nada aquí escribe estado."""

from __future__ import annotations

import plistlib
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TIMEOUT_S = 10

_GET_PRINTER = """\
{{
  NAME "printer"
  OPERATION Get-Printer-Attributes
  GROUP operation-attributes-tag
  ATTR charset attributes-charset utf-8
  ATTR language attributes-natural-language en
  ATTR uri printer-uri $uri
  ATTR keyword requested-attributes {attrs}
  STATUS successful-ok
}}
"""

_GET_COMPLETED = """\
{
  NAME "jobs"
  OPERATION Get-Jobs
  GROUP operation-attributes-tag
  ATTR charset attributes-charset utf-8
  ATTR language attributes-natural-language en
  ATTR uri printer-uri $uri
  ATTR keyword which-jobs completed
  ATTR keyword requested-attributes job-id,job-state,time-at-completed
  STATUS successful-ok
}
"""

PRINTER_ATTRS = (
    "printer-state",
    "printer-state-reasons",
    "printer-make-and-model",
    "marker-names",
    "marker-levels",
    "marker-colors",
    "printer-impressions-completed",
)


_PRINTER_STATE = {3: "idle", 4: "processing", 5: "stopped"}


class IppError(RuntimeError):
    """Impresora o CUPS no alcanzable, o respuesta IPP no satisfactoria."""


@dataclass(frozen=True)
class Marker:
    name: str
    level: int  # 0–100; negativo = desconocido (IPP)
    color: str


@dataclass(frozen=True)
class PrinterStatus:
    state: str
    reasons: list[str]
    model: str
    markers: list[Marker]
    impressions: int | None  # contador de páginas de la impresora (None si no lo anuncia)


def parse_plist(text: str) -> list[dict[str, Any]]:
    """Grupos de atributos de la respuesta. ipptool intercala líneas de texto en el plist: se descartan."""
    xml = "\n".join(line for line in text.splitlines() if line.lstrip().startswith("<"))
    try:
        doc = plistlib.loads(xml.encode())
    except Exception as e:  # plistlib lanza ExpatError/ValueError/InvalidFileException
        raise IppError(f"salida de ipptool ilegible: {e}") from e
    tests = doc.get("Tests") or []
    if not tests:
        raise IppError("ipptool no ejecutó la prueba")
    test = tests[0]
    if not test.get("Successful"):
        groups = test.get("ResponseAttributes") or [{}]
        msg = groups[0].get("status-message") or test.get("StatusCode") or "sin respuesta"
        raise IppError(str(msg))
    return list(test.get("ResponseAttributes") or [])


def run_ipptool(uri: str, test: str) -> list[dict[str, Any]]:
    with tempfile.NamedTemporaryFile("w", suffix=".test", encoding="utf-8") as f:
        f.write(test)
        f.flush()
        try:
            res = subprocess.run(
                ["ipptool", "-X", "-T", str(TIMEOUT_S), uri, f.name],
                capture_output=True,
                text=True,
                timeout=TIMEOUT_S + 5,
                check=False,
            )
        except FileNotFoundError as e:
            raise IppError("no está instalado ipptool (paquete cups-ipp-utils)") from e
        except subprocess.TimeoutExpired as e:
            raise IppError(f"{uri} no respondió en {TIMEOUT_S} s") from e
    if not res.stdout.lstrip().startswith("<?xml"):
        raise IppError((res.stderr or res.stdout).strip() or f"ipptool salió con código {res.returncode}")
    return parse_plist(res.stdout)


def _as_list(v: Any) -> list[Any]:
    if v is None:
        return []
    return list(v) if isinstance(v, list) else [v]


def printer_status_from(groups: list[dict[str, Any]]) -> PrinterStatus:
    attrs: dict[str, Any] = {}
    for g in groups:
        attrs.update(g)
    names = [str(n) for n in _as_list(attrs.get("marker-names"))]
    levels = [int(v) for v in _as_list(attrs.get("marker-levels"))]
    colors = [str(c) for c in _as_list(attrs.get("marker-colors"))]
    markers = [
        Marker(n, levels[i] if i < len(levels) else -1, colors[i] if i < len(colors) else "")
        for i, n in enumerate(names)
    ]
    impressions = attrs.get("printer-impressions-completed")
    state = attrs.get("printer-state", "unknown")
    return PrinterStatus(
        state=_PRINTER_STATE.get(state, str(state)) if isinstance(state, int) else str(state),
        reasons=[str(r) for r in _as_list(attrs.get("printer-state-reasons"))],
        model=str(attrs.get("printer-make-and-model", "")),
        markers=markers,
        impressions=int(impressions) if isinstance(impressions, int) else None,
    )


def printer_status(uri: str) -> PrinterStatus:
    return printer_status_from(run_ipptool(uri, _GET_PRINTER.format(attrs=",".join(PRINTER_ATTRS))))


def last_completed_from(groups: list[dict[str, Any]]) -> datetime | None:
    times = [g["time-at-completed"] for g in groups if isinstance(g.get("time-at-completed"), int)]
    return datetime.fromtimestamp(max(times), UTC) if times else None


def last_completed_job(cups_uri: str) -> datetime | None:
    """Fin del último trabajo completado en la cola CUPS local (None si no hay historial)."""
    return last_completed_from(run_ipptool(cups_uri, _GET_COMPLETED))


def device_uri(queue: str) -> str | None:
    """URI ipp(s):// de la impresora detrás de la cola CUPS (`lpstat -v`), o None."""
    try:
        res = subprocess.run(["lpstat", "-v", queue], capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
    except FileNotFoundError, subprocess.TimeoutExpired:
        return None
    m = re.search(r"(ipps?://\S+)", res.stdout)
    return m.group(1) if m else None


def write_test(path: Path, attrs: tuple[str, ...] = PRINTER_ATTRS) -> Path:
    """Guarda el .test usado, para depurar a mano con `ipptool -tv <uri> <path>`."""
    path.write_text(_GET_PRINTER.format(attrs=",".join(attrs)), encoding="utf-8")
    return path
