"""Abrir el programa ya empaquetado con la impresora simulada y pedirle la portada, el visor y una hoja."""

import json
import subprocess
import sys
import tempfile
import time
import urllib.request

PORT = 8799


def ask(path: str, data: bytes | None = None) -> bytes:
    headers = {"X-Estudio": "1", "Content-Type": "application/json"}
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}/{path}", data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as reply:
        return reply.read()


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    args = [sys.argv[1], "--data", folder, "--simulate", "--no-browser", "--port", str(PORT)]
    program = subprocess.Popen(args)
    try:
        for _ in range(120):
            try:
                board = json.loads(ask("api/dashboard"))
                break
            except OSError:
                if program.poll() is not None:
                    raise SystemExit(f"El programa terminó con código {program.returncode}") from None
                time.sleep(0.5)
        else:
            raise SystemExit("El programa no respondió en un minuto")
        assert board["simulated"], "Debe ser el simulador"
        assert b"<html" in ask("").lower() and len(ask("pdfjs/pdf.min.mjs")) > 100_000
        sheet = json.loads(ask("api/calibration", b'{"profile":"magic","duplex":false,"correction":null}'))
        assert ask(f"api/snapshots/{sheet['id']}/pdf").startswith(b"%PDF")
        print("Programa empaquetado correcto · versión", board["version"])
    finally:
        program.terminate()
        program.wait(20)
