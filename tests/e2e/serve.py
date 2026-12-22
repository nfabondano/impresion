"""Servidor aislado para el navegador: simulador, datos sintéticos y carpeta temporal.

Con EJEMPLOS=1 añade copias de los proyectos privados para revisar el aspecto. No se usa en las pruebas.
"""

import io
import os
import shutil
import sys
import threading
from pathlib import Path
from socket import AF_INET, SOCK_STREAM, socket
from tempfile import TemporaryDirectory

import uvicorn
from fpdf import FPDF
from PIL import Image, ImageDraw

from impresion.api.app import create_app
from proxies.models import Item, Project, RenderSettings


def card(n: int) -> bytes:
    hue = n * 31 % 255
    im = Image.new("HSV", (745, 1040), (hue, 110, 190)).convert("RGB")
    draw = ImageDraw.Draw(im)
    for y in range(120, 560, 8):
        draw.line((60, y, 685, y + n * 7 % 60), fill=(hue, 255 - hue, 120), width=3)
    draw.rectangle((50, 600, 695, 960), fill=(245, 240, 225), outline=(20, 20, 20), width=4)
    draw.text((90, 40), f"Carta {n}", fill=(10, 10, 10), font_size=54)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class Shop:
    """Scryfall de mentira: tres cartas con dos ediciones cada una. Sin red."""

    def __init__(self, catalog) -> None:
        self.cards = []
        for n, name in enumerate(("Alfa", "Beta", "Gama"), 1):
            for edition, number in (("tst", n), ("otr", n + 10)):
                self.cards.append(
                    {
                        "id": f"0000000{n}-0000-4000-8000-0000000000{number:02}",
                        "name": name,
                        "set": edition,
                        "set_name": {"tst": "Prueba", "otr": "Otra"}[edition],
                        "collector_number": str(n),
                        "released_at": "2026-01-01" if edition == "tst" else "2020-01-01",
                        "lang": "en",
                        "type_line": "Basic Land" if name == "Beta" else "Instant",
                        "image_status": "highres_scan",
                        "games": ["paper"],
                        "image_uris": {"png": f"https://cards.scryfall.io/{number}.png", "normal": "/icon.svg"},
                    }
                )
        catalog.collection = lambda keys: [self.find(k) for k in keys]
        catalog.newest = lambda names: [c for c in self.cards if c["name"] in names and c["set"] == "tst"]
        catalog.prints = lambda name, lang="any": [c for c in self.cards if c["name"] == name]
        catalog.autocomplete = lambda q: [c["name"] for c in self.cards if q.lower() in c["name"].lower()]
        catalog.image = lambda url: card(int(url.rsplit("/", 1)[1].split(".")[0]))

    def find(self, key):
        fields = {k: str(v).lower() for k, v in key.items()}
        return next((c for c in self.cards if all(str(c.get(k, "")).lower() == v for k, v in fields.items())), None)


def seed(app, root: Path, downloads: Path) -> None:
    store, repo = app.state.queue.store, app.state.queue.repo
    items = [Item(name=f"Carta {n}", front=store.put(card(n))) for n in range(1, 12)]
    items[3].back = store.put(card(40))
    settings = RenderSettings(gap_mm=4, bleed_mm=0.5, resample_dpi=720, back_mode="separate", backs="none")
    repo.save(Project(id="prueba", name="Mazo de prueba", items=items, settings=settings))
    downloads.mkdir()
    for i in range(1, 4):
        doc = FPDF(format="A4" if i % 2 else "Letter")
        for page in range(i):
            doc.add_page()
            doc.set_font("Helvetica", size=18)
            doc.text(25, 35, f"Documento de prueba {i} - {page + 1}")
            doc.rect(25, 45, 160, 190)
        doc.output(str(downloads / f"prueba-{i}.pdf"))


def connection() -> None:
    """Equipo recién instalado: sin colas de CUPS y con una impresora IPP de mentira como única de la red."""
    sys.path.insert(0, str(Path(__file__).parents[1]))
    from fake_printer import Printer

    from impresion.api import app as api
    from impresion.printer import direct

    fake = Printer()
    fake.quick = True
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    direct.PORT = fake.server_address[1]
    api.cups_ready = lambda: False
    api.search = lambda: [direct.describe("127.0.0.1")]


if __name__ == "__main__":
    with TemporaryDirectory(prefix="impresion-e2e-") as temp:
        root = Path(temp)
        if os.environ.get("CONEXION"):
            connection()
        app = create_app(root, downloads=root / "descargas", simulated=not os.environ.get("CONEXION"))
        seed(app, root, root / "descargas")
        if not os.environ.get("EJEMPLOS"):
            Shop(app.state.proxies.scryfall)
        if os.environ.get("EJEMPLOS"):
            source = Path(__file__).parents[2] / "local"
            for file in (source / "proyectos").glob("*.json"):
                shutil.copyfile(file, root / "proyectos" / file.name)
            shutil.copytree(source / "imagenes", root / "imagenes", dirs_exist_ok=True)
        with socket(AF_INET, SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            print(f"http://127.0.0.1:{listener.getsockname()[1]}/", flush=True)
            config = uvicorn.Config(app, access_log=False, log_level="warning", timeout_graceful_shutdown=1)
            uvicorn.Server(config).run(sockets=[listener])
