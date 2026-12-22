"""El papel registrado en el panel avisa; solo la impresora bloquea. Respuesta real de la L8180."""

import json
from pathlib import Path

import pytest

from impresion.domain.profiles import BOND, MAGIC, Correction
from impresion.layout.paper import ruler
from impresion.printer import device
from impresion.printer.runs import Queue
from impresion.storage.archive import Archive
from impresion.storage.repository import stores

REAL = json.loads((Path(__file__).parents[1] / "fixtures/l8180_media_ready.json").read_text("utf-8"))


@pytest.fixture
def cups(monkeypatch):
    state = {"printer-state": 3, "printer-state-reasons": "none", "media-col-ready": REAL}
    sent = []

    def command(*args, data=None):
        if args[0] == "lp":
            sent.append(args)
            return "request id is L8180wifi-93 (1 file(s))"
        if args[0] == "lpoptions":
            return (
                "PageSize: A4 Letter\nMediaType: PMPHOTO_HIGH PLAIN_NORMAL\n"
                "InputSlot: RearPaperFeed Cassette2\nInk: COLOR MONO\nDuplex: None"
            )
        return "printer L8180wifi is idle\nprinter L8180 is idle" if "-p" in args else ""

    monkeypatch.setattr(device, "command", command)
    monkeypatch.setattr(device.ipp, "device_uri", lambda q: "ipp://prueba")
    monkeypatch.setattr(device.ipp, "run_ipptool", lambda uri, q: [state] if "Get-Printer" in q else [])
    return device.Cups(), state, sent


def start(tmp_path, printer, checked):
    store, repo = stores(tmp_path)
    db = Archive(tmp_path)
    queue = Queue(db, printer, repo, store)
    snap = db.snapshot(MAGIC, "Prueba", [(ruler(MAGIC, Correction()), [])], [])
    run = queue.start(snap["id"], True, checked)
    queue.tick()
    return run


def test_real_panel_reports_swapped_trays(cups):
    rear, bottom = cups[0].inspect(MAGIC), cups[0].inspect(BOND)
    assert rear["ready"] and not rear["paper"] and rear["message"] == "Disponible"
    assert rear["tray"] == {
        "name": "Alimentador posterior",
        "needs": "A4 · fotográfico brillante",
        "panel": "Carta · papel normal",
        "match": False,
    }
    assert bottom["ready"] and bottom["tray"]["panel"] == "A4 · papel normal"


def test_mismatch_needs_confirmation(tmp_path, cups):
    with pytest.raises(ValueError, match="Confirma que hay A4"):
        start(tmp_path, cups[0], False)
    assert not cups[2]
    start(tmp_path, cups[0], True)
    assert len(cups[2]) == 1


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"printer-state-reasons": ["media-jam-error"]}, "atasco"),
        ({"printer-state-reasons": ["media-empty-error"]}, "no tiene papel"),
        ({"printer-state": 5}, "detenida"),
        ({"printer-state": 4}, "ocupada"),
    ],
)
def test_printer_problem_blocks_even_confirmed(tmp_path, cups, change, text):
    cups[1].update(change)
    with pytest.raises(ValueError, match=text):
        start(tmp_path, cups[0], True)
    assert not cups[2]


def test_matching_panel(tmp_path, cups):
    cups[1]["media-col-ready"] = [REAL[0] | {"media-size": REAL[1]["media-size"], "media-type": "photographic-glossy"}]
    start(tmp_path, cups[0], False)
    assert len(cups[2]) == 1


def test_disconnected(tmp_path, cups, monkeypatch):
    def fail(*args):
        raise device.ipp.IppError("sin respuesta")

    monkeypatch.setattr(device.ipp, "run_ipptool", fail)
    with pytest.raises(ValueError, match="Sin conexión"):
        start(tmp_path, cups[0], True)
