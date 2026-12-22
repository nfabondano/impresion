"""Impresora IPP de mentira, compartida por las pruebas de Python y del navegador. Guarda las hojas; no imprime."""

import struct
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from impresion.printer import wire


class Printer(ThreadingHTTPServer):
    """Responde como la L8180: estado, papel registrado, validación y trabajos."""

    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.jobs, self.seen, self.documents = [], [], []
        self.state, self.reasons, self.reject, self.kind = 3, "none", False, "photographic-glossy"
        self.quick = False  # terminar cada hoja al recibirla
        self.formats = ["image/pwg-raster", "image/jpeg"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        p = self.server
        body = self.rfile.read(int(self.headers["Content-Length"]))
        operation = struct.unpack_from(">H", body, 2)[0]
        at = body.find(b"RaS2")
        asked = wire.decode(body[: at if at > 0 else None])[1]
        p.seen.append((operation, asked))
        groups, status = b"", 0
        if operation == wire.PRINTER:
            size = [(wire.INTEGER, "x-dimension", 21000), (wire.INTEGER, "y-dimension", 29700)]
            media = [
                (wire.BEGIN, "media-size", [size]),
                (wire.KEYWORD, "media-type", p.kind),
                (wire.KEYWORD, "media-source", "rear"),
            ]
            values = [
                (wire.ENUM, "printer-state", p.state),
                (wire.KEYWORD, "printer-state-reasons", p.reasons),
                (0x41, "printer-make-and-model", "EPSON L8180 Series"),
                (wire.NAME, "marker-names", ["Black ink", "Cyan ink"]),
                (wire.INTEGER, "marker-levels", [80, 40]),
                (wire.NAME, "marker-colors", ["#000000", "#00FFFF"]),
                (wire.BEGIN, "media-col-ready", [media, media]),
                (wire.MIME, "document-format-supported", p.formats),
            ]
            groups = bytes([4]) + b"".join(wire._attribute(*v) for v in values)
        elif operation == wire.VALIDATE:
            status = 0x040B if p.reject else 0
        elif operation == wire.PRINT:
            job = {"job-id": 7 + len(p.jobs), "job-name": asked[0]["job-name"], "job-state": 5}
            p.jobs.append(job)
            p.documents.append(body[at:])
            groups = bytes([2]) + wire._attribute(wire.INTEGER, "job-id", job["job-id"])
            if p.quick:
                job["job-state"] = 9
        elif operation == wire.JOBS:
            active = asked[0]["which-jobs"] == "not-completed"
            for job in p.jobs:
                if (job["job-state"] < 7) == active:
                    groups += bytes([2]) + wire._attribute(wire.INTEGER, "job-id", job["job-id"])
                    groups += wire._attribute(wire.NAME, "job-name", job["job-name"])
                    groups += wire._attribute(wire.ENUM, "job-state", job["job-state"])
        reply = (
            struct.pack(">BBHi", 2, 0, status, 1) + b"\1" + wire._attribute(wire.CHARSET, "attributes-charset", "utf-8")
        )
        reply += groups + b"\3"
        self.send_response(200)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)
