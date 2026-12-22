"""Lanzador de escritorio (freedesktop.org): icono que abre `proxies ui` sin terminal.

`proxies desktop` escribe dos archivos bajo `$XDG_DATA_HOME` (por defecto `~/.local/share`):

    applications/proxies.desktop                      entrada de menú, Exec con la ruta absoluta del ejecutable
    icons/hicolor/scalable/apps/proxies.svg           icono

La ruta absoluta es obligatoria: el menú del escritorio no hereda el PATH del shell, así que `Exec=proxies ui`
no encontraría el binario instalado en `~/.local/bin` por `uv tool install`.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

APP_ID = "proxies"
ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">
  <rect width="64" height="64" rx="10" fill="#1d1f24"/>
  <rect x="12" y="8" width="26" height="38" rx="3" fill="#e8e2d6" stroke="#0f1013" stroke-width="2"/>
  <rect x="26" y="18" width="26" height="38" rx="3" fill="#b4532a" stroke="#0f1013" stroke-width="2"/>
  <path d="M30 24h18M30 30h18M30 36h12" stroke="#f7e9dd" stroke-width="2.5" stroke-linecap="round"/>
</svg>
"""


@dataclass(frozen=True)
class DesktopFiles:
    entry: Path
    icon: Path

    def as_list(self) -> list[Path]:
        return [self.entry, self.icon]


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def executable() -> Path:
    """Ruta del ejecutable `proxies` instalado; si se ejecuta sin instalar, `python -m proxies.cli`."""
    found = shutil.which(APP_ID)
    return Path(found) if found else Path(sys.executable)


def exec_line(program: Path) -> str:
    """Valor de `Exec=`: si el programa es un intérprete, se lanza el módulo del CLI.

    Las rutas con espacios van entre comillas dobles, como pide la especificación de freedesktop.org.
    """
    quoted = f'"{program}"' if " " in str(program) else str(program)
    if program.name.startswith("python"):
        return f"{quoted} -m proxies.cli ui"
    return f"{quoted} ui"


def entry_text(program: Path, icon: str = APP_ID) -> str:
    return "\n".join(
        [
            "[Desktop Entry]",
            "Type=Application",
            "Name=proxies",
            "GenericName=Generador de PDFs de proxies",
            "Comment=Abre la interfaz local para montar e imprimir proxies",
            f"Exec={exec_line(program)}",
            f"Icon={icon}",
            "Terminal=false",
            "Categories=Graphics;",
            "Keywords=mtg;proxy;pdf;cartas;",
            "StartupNotify=false",
            "",
        ]
    )


def paths(root: Path | None = None) -> DesktopFiles:
    base = root or data_home()
    return DesktopFiles(
        entry=base / "applications" / f"{APP_ID}.desktop",
        icon=base / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg",
    )


def install(root: Path | None = None, program: Path | None = None) -> DesktopFiles:
    """Escribe (o sobrescribe) la entrada y el icono. Devuelve las rutas escritas."""
    files = paths(root)
    files.entry.parent.mkdir(parents=True, exist_ok=True)
    files.icon.parent.mkdir(parents=True, exist_ok=True)
    files.icon.write_text(ICON_SVG, encoding="utf-8")
    files.entry.write_text(entry_text(program or executable()), encoding="utf-8")
    files.entry.chmod(0o755)
    return files


def uninstall(root: Path | None = None) -> list[Path]:
    """Borra los archivos que existan; devuelve los borrados."""
    removed = []
    for path in paths(root).as_list():
        if path.exists():
            path.unlink()
            removed.append(path)
    return removed
