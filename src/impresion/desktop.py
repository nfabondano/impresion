"""Aplicación de escritorio: un servidor local por modo y una ventana propia. Sin puertos públicos."""

import argparse
import errno
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Sequence
from pathlib import Path
from socket import AF_INET, SOCK_STREAM, socket
from typing import TextIO

import uvicorn

from impresion import system
from impresion.api.app import VERSION, WEB, create_app

HOST = "127.0.0.1"
SECTIONS = {"cartas": "Cartas", "documentos": "Documentos", "fotos": "Fotos"}
# Identificador que Chromium asigna en Wayland a una ventana --app abierta en 127.0.0.1.
WINDOW_CLASS = "brave-127.0.0.1__-Default"


class DesktopServer(uvicorn.Server):
    def __init__(
        self,
        config: uvicorn.Config,
        on_ready: Callable[[], None],
        unused: Callable[[], bool] = lambda: False,
    ) -> None:
        super().__init__(config)
        self.on_ready = on_ready
        self.unused = unused

    async def startup(self, sockets: list[socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started:
            self.on_ready()

    async def on_tick(self, counter: int) -> bool:
        # Uvicorn llama diez veces por segundo. Basta con mirar una vez.
        return await super().on_tick(counter) or (counter % 10 == 0 and self.unused())


def bind_port(listener: socket, preferred: int) -> int:
    """Mantener el puerto reservado hasta entregarle el mismo socket a Uvicorn."""
    try:
        listener.bind((HOST, preferred))
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE or preferred == 0:
            raise
        listener.bind((HOST, 0))
    return int(listener.getsockname()[1])


def published_port(lock: TextIO) -> int | None:
    lock.seek(0)
    value = lock.read().strip()
    return int(value) if value.isdigit() and 0 < int(value) <= 65535 else None


def acquire(lock: TextIO) -> int | None:
    """Tomar la sesión (None) o devolver el puerto de la que ya está abierta.

    Una segunda apertura puede coincidir con el arranque o con el cierre de la primera.
    """
    for _ in range(200):
        if system.hold(lock):
            return None
        if port := published_port(lock):
            return port
        time.sleep(0.05)
    raise SystemExit("Impresión está ocupada en otra operación. Inténtalo de nuevo en unos segundos.")


def announce(mode: str, port: int, section: str | None = None) -> str:
    url = f"http://{HOST}:{port}/" + (f"#{SECTIONS[section]}" if section else "")
    print(f"Impresión ({mode}) · {url}", flush=True)
    return url


def open_window(url: str, root: Path) -> None:
    """Ventana sin pestañas y con perfil propio. Sin Chromium instalado, el navegador habitual."""
    browser = system.browser()
    if not browser:
        webbrowser.open(url)
        return
    subprocess.Popen(
        [
            browser,
            f"--app={url}",
            f"--user-data-dir={root / 'ventana'}",
            "--class=impresion",
            "--window-size=1360,900",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-mode",
            "--disable-extensions",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def install(directory: Path, root: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    icon = directory.parent / "icons/hicolor/scalable/apps/impresion.svg"
    icon.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(WEB / "icon.svg", icon)
    entry = directory / "impresion.desktop"
    command = f'"{Path(sys.executable).parent / "impresion"}" --data "{root}"'
    actions = "".join(
        f"\n[Desktop Action {key}]\nName={name}\nExec={command} --section {key}\n" for key, name in SECTIONS.items()
    )
    entry.write_text(
        f"""[Desktop Entry]
Type=Application
Name=Impresión
GenericName=Estudio de impresión
Comment=Preparar cartas, fotos y documentos para la Epson L8180
Exec={command}
Icon={icon}
Terminal=false
Categories=Graphics;
Keywords=Epson;PDF;Magic;Planechase;Imprimir;
StartupNotify=true
StartupWMClass={WINDOW_CLASS}
Actions={";".join(SECTIONS)};
{actions}""",
        encoding="utf-8",
    )
    print(entry)


def serve(args: argparse.Namespace, root: Path, preferred: int, mode: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with (root / f"servidor-{mode}.lock").open("a+") as lock:
        if port := acquire(lock):
            url = announce(mode, port, args.section)
            if not args.no_browser:
                open_window(url, root)
            return
        lock.truncate(0)
        with socket(AF_INET, SOCK_STREAM) as listener:
            port = bind_port(listener, preferred)
            app = create_app(root, simulated=args.simulate)
            # Las ventanas mantienen una conexión abierta que no debe retrasar el cierre.
            config = uvicorn.Config(app, host=HOST, port=port, access_log=False, timeout_graceful_shutdown=2)

            def ready() -> None:
                lock.write(str(port))
                lock.flush()
                url = announce(mode, port, args.section)
                if not args.no_browser:
                    threading.Thread(target=open_window, args=(url, root), daemon=True).start()

            def unused() -> bool:
                if args.no_browser or not app.state.presence.abandoned() or app.state.queue.current():
                    return False
                lock.truncate(0)
                return True

            try:
                DesktopServer(config, ready, unused).run(sockets=[listener])
            finally:
                lock.truncate(0)


def main(argv: Sequence[str] | None = None) -> None:
    words = list(sys.argv[1:] if argv is None else argv)
    if sys.stderr is None or sys.stdout is None:
        # Instalada en Windows no hay consola: lo que se escribiría en ella va a un registro.
        system.data_dir().mkdir(parents=True, exist_ok=True)
        log = (system.data_dir() / "impresion.log").open("w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    if words[:1] == ["agente"]:
        from impresion.agent import main as agent

        raise SystemExit(agent(words[1:]))
    parser = argparse.ArgumentParser(prog="impresion", epilog="Para agentes y scripts: impresion agente --help")
    parser.add_argument("--data", type=Path, default=system.data_dir(), help="Carpeta de los proyectos")
    parser.add_argument("--simulate", action="store_true", help="Usar exclusivamente la impresora simulada")
    parser.add_argument("--port", type=int, help="Puerto preferido (0 para elegir uno libre)")
    parser.add_argument("--no-browser", action="store_true", help="Solo el servidor, sin ventana ni apagado automático")
    parser.add_argument("--section", choices=SECTIONS, help="Sección que se abre al iniciar")
    parser.add_argument(
        "--desktop",
        type=Path,
        nargs="?",
        const=Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications",
        help="Crear la entrada del menú de aplicaciones",
    )
    parser.add_argument("--version", action="version", version=f"Impresión {VERSION}")
    args = parser.parse_args(words)
    root = args.data.resolve()
    if args.desktop:
        install(args.desktop, root)
        return
    preferred = args.port if args.port is not None else (8765 if args.simulate else 8766)
    if not 0 <= preferred <= 65535:
        parser.error("El puerto debe estar entre 0 y 65535.")
    try:
        serve(args, root, preferred, "simulado" if args.simulate else "epson")
    except (Exception, SystemExit) as exc:
        # Desde el menú no hay terminal: sin aviso, el fallo sería invisible.
        if not sys.stderr.isatty() and not args.no_browser:
            system.alert(str(exc))
        raise


if __name__ == "__main__":
    main()
