from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from impresion.domain.profiles import MAGIC
from impresion.importers.catalog import Catalog
from impresion.printer import device
from impresion.storage.archive import Archive
from proxies.scryfall import ScryfallError


def test_catalog_alias_pages_cache_and_429(tmp_path):
    session = requests.Session()
    client = Catalog(Archive(tmp_path), session)
    results = iter(
        [
            {"has_more": True, "data": [{"name": "Urborg", "lang": "es"}]},
            {"has_more": False, "data": [{"name": "Urborg", "lang": "en", "image_status": "highres_scan"}]},
        ]
    )
    responses = []

    def get(url, params, **kwargs):
        responses.append(dict(params))
        return SimpleNamespace(json=lambda: next(results), status_code=200)

    session.get = get
    cards = client.prints("The Dead Marshes")
    assert cards[0]["lang"] == "en" and cards == client.prints("Urborg")
    assert len(responses) == 2 and responses[1]["page"] == 2 and "Tomb of Yawgmoth" in responses[0]["q"]
    with pytest.raises(ScryfallError):
        client.check(SimpleNamespace(status_code=429, headers={}))
    with pytest.raises(ScryfallError):
        client._throttle("api")


def test_cups_without_network(monkeypatch):
    def response(*args, data=None):
        return {
            "lpoptions": "PageSize: A4\nMediaType: PMPHOTO_HIGH\nInputSlot: RearPaperFeed\nInk: COLOR\nDuplex: None",
            "lpstat": "printer L8180wifi is idle" if "-p" in args else "",
            "systemctl": "",
            "lp": "request id is L8180wifi-92 (1 file(s))",
        }[args[0]]

    run = Mock(side_effect=response)
    monkeypatch.setattr(device, "command", run)
    monkeypatch.setattr(device.ipp, "device_uri", lambda q: "ipp://test-simulated")

    def ipp(uri, query):
        if "Get-Printer-Attributes" in query:
            return [
                {
                    "printer-state": 3,
                    "media-col-ready": [
                        {
                            "media-source": "rear",
                            "media-type": "photographic-glossy",
                            "media-size": {"x-dimension": 21000, "y-dimension": 29700},
                        }
                    ],
                }
            ]
        if "not-completed" in query:
            return []
        if "localhost" in uri:
            return [{"job-name": "IMP-1", "job-id": 92, "job-state": 9, "job-media-sheets-completed": 2}]
        return [{"job-name": "IMP-1", "job-id": i, "job-state": 9} for i in (5, 6)]

    monkeypatch.setattr(device.ipp, "run_ipptool", ipp)
    cups = device.Cups()
    assert cups.inspect(MAGIC)["ready"]
    assert cups.submit(MAGIC, "IMP-1", b"pdf") == 92
    assert run.call_args.kwargs["data"] == b"pdf"
    for option in ("L8180wifi/glossy240", "InputSlot=RearPaperFeed", "Resolution=720dpi", "print-scaling=none"):
        assert option in run.call_args.args
    assert cups.poll(MAGIC, {"title": "IMP-1"}) == ("Terminada", [5, 6], 2)
