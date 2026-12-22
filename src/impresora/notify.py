"""Avisos de escritorio.

- `notify`: notificación sin botones (`notify-send`).
- `ask`: pregunta sí/no. `zenity --question` primero: en GNOME 50 + libnotify 0.8.8 `notify-send --action`
  responde «Actions are not supported» aunque gnome-shell anuncia la capacidad (verificado 2026-09-29).
  Sin zenity, se intenta `notify-send --action`.
"""

from __future__ import annotations

import contextlib
import subprocess

# Sin respuesta, el diálogo se cierra solo a las 8 h para que el servicio termine.
WAIT_S = 8 * 3600
_ZENITY_YES = 0


def notify(summary: str, body: str) -> None:
    with contextlib.suppress(FileNotFoundError, subprocess.TimeoutExpired):
        subprocess.run(
            ["notify-send", "--app-name=Impresora", "--icon=printer", summary, body],
            capture_output=True,
            timeout=30,
            check=False,
        )


def ask(summary: str, body: str, ok_label: str, *, wait_s: int = WAIT_S) -> bool:
    """True si el usuario acepta. Cierre, «Ahora no», timeout o sin interfaz → False."""
    zenity = [
        "zenity",
        "--question",
        "--title=Impresora",
        "--icon=printer",
        f"--text=<b>{summary}</b>\n\n{body}",
        f"--ok-label={ok_label}",
        "--cancel-label=Ahora no",
        f"--timeout={wait_s}",
    ]
    try:
        res = subprocess.run(zenity, capture_output=True, text=True, timeout=wait_s + 60, check=False)
        return res.returncode == _ZENITY_YES
    except subprocess.TimeoutExpired:
        return False
    except FileNotFoundError:
        pass
    args = ["notify-send", "--app-name=Impresora", "--icon=printer", f"--action=yes={ok_label}", summary, body]
    try:
        res = subprocess.run(args, capture_output=True, text=True, timeout=wait_s, check=False)
    except FileNotFoundError, subprocess.TimeoutExpired:
        return False
    return res.stdout.strip() == "yes"
