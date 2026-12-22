"""Lo que cambia entre Linux, Windows y Mac: carpetas, bloqueo de sesión, ventana y avisos."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import IO

WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
FAR = 1 << 30  # Windows bloquea bytes concretos: uno lejano deja leer el puerto anotado al principio


def data_dir() -> Path:
    """Carpeta de proyectos: la indicada, la del repositorio si se trabaja desde él, o la propia del sistema."""
    if chosen := os.environ.get("IMPRESION_DATOS"):
        return Path(chosen)
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "pyproject.toml").exists() and not getattr(sys, "frozen", False):
        return checkout / "local"
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Impresion"
    if MAC:
        return Path.home() / "Library/Application Support/Impresion"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "impresion"


if sys.platform == "win32":
    import msvcrt

    def hold(file: IO[str]) -> bool:
        file.seek(FAR)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        file.seek(0)
        return True

    def release(file: IO[str]) -> None:
        file.seek(FAR)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def hold(file: IO[str]) -> bool:
        """Tomar la sesión. Se libera sola si el programa termina, incluso por un fallo."""
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def release(file: IO[str]) -> None:
        fcntl.flock(file, fcntl.LOCK_UN)


def browser() -> str | None:
    """Navegador capaz de abrir una ventana propia. En Windows, Edge ya viene instalado."""
    if WINDOWS:
        roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        edge_first = (
            "Microsoft/Edge/Application/msedge.exe",
            "Google/Chrome/Application/chrome.exe",
            "BraveSoftware/Brave-Browser/Application/brave.exe",
        )
        return next((str(p) for e in edge_first for r in roots if r and (p := Path(r) / e).exists()), None)
    if MAC:
        apps = ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")
        places = (Path("/Applications"), Path.home() / "Applications")
        return next((str(p) for n in apps for r in places if (p := r / f"{n}.app/Contents/MacOS/{n}").exists()), None)
    names = ("brave-browser", "brave", "google-chrome", "chromium", "chromium-browser", "microsoft-edge")
    return next(filter(None, map(shutil.which, names)), None)


def alert(message: str) -> None:
    """Avisar cuando no hay terminal. Sin esto, un fallo al abrir sería invisible."""
    title = "Impresión no pudo abrirse"
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
    elif MAC:
        script = "on run a\ndisplay alert (item 1 of a) message (item 2 of a)\nend run"
        subprocess.run(["osascript", "-e", script, title, message], check=False)
    elif shutil.which("notify-send"):
        subprocess.run(["notify-send", "-i", "impresion", title, message], check=False)
