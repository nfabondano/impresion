"""Impresión por WiFi contra una impresora IPP simulada en la red local del propio equipo."""

import io
import shutil
import ssl
import struct
import subprocess
import threading

import pypdf
import pytest
from fake_printer import Printer
from PIL import Image

from impresion.domain.profiles import BOND, MAGIC
from impresion.layout.cards import pdf_page
from impresion.printer import direct, wire
from impresion.printer.runs import inspect
from impresion.storage.archive import Archive


def unpack(data, depth, width, height):
    """Descomprimir PWG por separado, para no comprobar el codificador contra sí mismo."""
    source = io.BytesIO(data)
    rows = []
    while len(rows) < height:
        repeat = source.read(1)[0] + 1
        line = bytearray()
        while len(line) < width * depth:
            n = source.read(1)[0]
            line += source.read(depth) * (n + 1) if n < 128 else source.read((257 - n) * depth)
        assert len(line) == width * depth
        rows += [bytes(line)] * repeat
    assert len(rows) == height
    return b"".join(rows), source.tell()


@pytest.fixture
def printer(monkeypatch):
    server = Printer()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(direct, "PORT", server.server_address[1])
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def device(tmp_path, printer):
    made = direct.Direct(Archive(tmp_path))
    made.connect("127.0.0.1")
    printer.seen.clear()
    return made


def sheet(profile, pages=1):
    pdf = pdf_page(profile)
    pdf.set_fill_color(200, 30, 40)
    pdf.rect(10, 20, 30, 40, style="F")
    for _ in range(pages - 1):
        pdf.add_page()
    return bytes(pdf.output())


def test_setup_needs_a_printer(tmp_path, printer):
    empty = direct.Direct(Archive(tmp_path))
    info = inspect(empty, MAGIC)
    assert info["setup"] and not info["ready"]
    printer.formats = ["image/jpeg"]
    with pytest.raises(ValueError, match="no acepta"):
        empty.connect("127.0.0.1")
    printer.formats = ["image/pwg-raster"]
    assert empty.connect("ipp://127.0.0.1/ipp/print")["name"] == "EPSON L8180 Series"
    assert direct.Direct(Archive(tmp_path)).host == "127.0.0.1"
    assert {op for op, _ in printer.seen} == {wire.PRINTER}


def test_asks_again_encrypted_when_required(monkeypatch):
    """La L8180 responde 426 sin cifrado. Se repite con cifrado y se recuerda."""
    schemes = []

    class Http:
        __enter__ = lambda self: self  # noqa: E731
        __exit__ = lambda self, *exc: None  # noqa: E731

        def post(self, url, **kw):
            schemes.append(url.split(":")[0])
            ok = url.startswith("https")
            return type("R", (), dict(status_code=200 if ok else 426, content=b"\2\0\0\0\0\0\0\1\3"))

    monkeypatch.setattr(direct, "web", lambda pin="": Http())
    monkeypatch.setattr(direct, "SECURE", set())
    assert direct.call("192.168.0.5", b"")[0] == 0
    direct.call("192.168.0.5", b"")
    assert schemes == ["http", "https", "https"]
    # Una impresora guardada sin huella nunca pasa a un cifrado sin comprobar: hay que conectarla otra vez.
    schemes.clear()
    with pytest.raises(direct.SSLError):
        direct.call("192.168.0.5", b"", b"hoja", pin="")
    assert schemes == ["http"]


def test_only_local_addresses():
    assert direct.clean_host(" http://192.168.0.5/ ") == "192.168.0.5"
    assert direct.clean_host("EPSON-prueba.local") == "epson-prueba.local"
    for bad in ("8.8.8.8", "ejemplo.com", "192.168.1", "1234", "", "192.168.0.5@otro.com"):
        with pytest.raises(ValueError):
            direct.clean_host(bad)


def test_state_paper_and_other_people_jobs(device, printer):
    info = device.inspect(MAGIC)
    assert info["ready"] and info["paper"] and info["markers"][1]["level"] == 40
    printer.kind = "stationery"
    assert not device.inspect(MAGIC)["paper"]
    printer.jobs.append({"job-id": 3, "job-name": "De otro equipo", "job-state": 5})
    info = device.inspect(MAGIC)
    assert not info["ready"] and "ocupada" in info["message"]
    printer.jobs.clear()
    printer.reasons = "media-jam-error"
    assert "atasco" in device.inspect(MAGIC)["message"]


@pytest.mark.parametrize(("profile", "source", "kind", "depth"), [
    (MAGIC, "rear", "photographic-glossy", 3),
    (BOND, "main", "stationery", 1),
])  # fmt: skip
def test_sheet_is_sent_at_real_size(device, printer, profile, source, kind, depth):
    number = device.submit(profile, "IMP-1", sheet(profile))
    assert [op for op, _ in printer.seen] == [wire.VALIDATE, wire.PRINT]
    head, job = printer.seen[-1][1]
    assert head["ipp-attribute-fidelity"] is True and head["document-format"] == "image/pwg-raster"
    assert job["print-scaling"] == "none" and job["copies"] == 1
    assert job["media-col"]["media-source"] == source and job["media-col"]["media-type"] == kind
    assert job["media-col"]["media-size"]["x-dimension"] == round(profile.width * 100)
    data = printer.documents[0]
    header = data[4:1800]
    width, height = struct.unpack_from(">2i", header, 372)
    assert struct.unpack_from(">2i", header, 276) == (360, 360)
    assert (width, height) == (round(profile.width / 25.4 * 360), round(profile.height / 25.4 * 360))
    raw, used = unpack(data[1800:], depth, width, height)
    assert used == len(data) - 1800
    im = Image.frombytes("RGB" if depth == 3 else "L", (width, height), raw).convert("L")
    box = im.point(lambda v: 255 * (v < 200)).getbbox()
    assert box == pytest.approx([v / 25.4 * 360 for v in (10, 20, 40, 60)], abs=1.5)
    printer.jobs[0]["job-state"] = 5
    assert device.poll(profile, {"title": "IMP-1", "cups": number})[:2] == ("Imprimiendo", [number])
    printer.reasons = "media-empty-error"
    assert device.poll(profile, {"title": "IMP-1", "cups": number})[0] == "Esperando papel"
    for state, text in {9: "Terminada", 7: "Cancelada", 8: "Cancelada"}.items():
        printer.jobs[0]["job-state"] = state
        assert device.poll(profile, {"title": "IMP-1", "cups": number})[0] == text
    # Sin acuse del envío, la hoja se encuentra por su nombre y nunca se repite sola.
    assert device.poll(profile, {"title": "IMP-1", "cups": None})[1] == [number]
    assert device.poll(profile, {"title": "Otra", "cups": None})[0] == "Revisar"


def test_rejected_or_wrong_size_is_never_sent(device, printer):
    printer.reject = True
    with pytest.raises(ValueError, match="no acepta"):
        device.submit(MAGIC, "IMP", sheet(MAGIC))
    printer.reject = False
    with pytest.raises(ValueError, match="tamaño"):
        device.submit(MAGIC, "IMP", sheet(BOND))
    assert not printer.documents


def test_two_sided_back_is_rotated():
    profile = BOND.model_copy(update={"duplex": True})
    pdf = pypdf.PdfReader(io.BytesIO(sheet(profile)))
    writer = pypdf.PdfWriter()
    for _ in range(2):
        writer.add_page(pdf.pages[0])
    out = io.BytesIO()
    writer.write(out)
    data = wire.raster(wire.pages(out.getvalue(), profile), profile, "stationery")
    width, height = struct.unpack_from(">2i", data, 4 + 372)
    front, used = unpack(data[1800:], 1, width, height)
    second = 1800 + used
    assert struct.unpack_from(">3i", data, second + 452) == (2, -1, -1)
    back, _ = unpack(data[second + 1796 :], 1, width, height)
    assert back == front[::-1]


def test_damaged_reply():
    for bad in (b"", b"\2\0\0\0", b"\2\0\0\0\0\0\0\1\1\x47\0"):
        with pytest.raises(ValueError):
            wire.decode(bad)


@pytest.mark.skipif(not shutil.which("openssl"), reason="Crea certificados de prueba con openssl")
def test_only_the_connected_printer_is_trusted(tmp_path, printer, monkeypatch):
    """La huella se guarda al conectar. Otro equipo en la misma dirección no recibe nada."""

    def certificate(name):
        files = [str(tmp_path / f"{name}.{part}") for part in ("crt", "key")]
        request = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=EPSON"]
        subprocess.run([*request, "-out", files[0], "-keyout", files[1]], check=True, capture_output=True)
        return files

    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(*certificate("propia"))
    printer.socket = context.wrap_socket(printer.socket, server_side=True)
    monkeypatch.setattr(direct, "SECURE", {"127.0.0.1"})
    device = direct.Direct(Archive(tmp_path / "datos"))
    device.connect("127.0.0.1")
    assert len(device.pin) == 64 and device.inspect(MAGIC)["ready"]
    context.load_cert_chain(*certificate("ajena"))
    printer.seen.clear()
    monkeypatch.setattr(direct, "SECURE", set())
    info = device.inspect(MAGIC)
    assert not info["ready"] and "conéctala otra vez" in info["message"]
    with pytest.raises(OSError):
        device.submit(MAGIC, "IMP", sheet(MAGIC))
    assert not printer.seen
    direct.SECURE.add("127.0.0.1")
    device.connect("127.0.0.1")
    assert device.inspect(MAGIC)["ready"]
