from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from impresion.api.app import create_app
from impresion.domain.profiles import MAGIC, Correction
from impresion.layout.paper import ruler
from impresion.printer.device import Simulator
from impresion.printer.runs import Queue
from impresion.storage.archive import Archive
from impresion.storage.repository import stores


def setup(root, case="normal", count=1):
    store, repo = stores(root)
    db = Archive(root)
    q = Queue(db, Simulator(case), repo, store)
    s = db.snapshot(MAGIC, "test", [(ruler(MAGIC, Correction()), [])] * count, [])
    return q, s


def test_restart(tmp_path):
    queue, snap = setup(tmp_path, "reinicio", 7)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: queue.start(snap["id"], True), range(4)))
    key = results[0]["id"]
    assert {r["id"] for r in results} == {key}
    for _ in range(12):
        queue.tick()
    queue.change(key, "pause")
    assert len(queue.device.sent) == 4
    with pytest.raises(ValueError):
        queue.change(key, "recover", 4, "retry")
    queue = Queue(Archive(tmp_path), queue.device, queue.repo, queue.store)
    for _ in range(4):
        queue.tick()
    assert len(queue.device.sent) == 4
    queue.change(key, "resume")
    for _ in range(15):
        queue.tick()
    r = queue.db.get("run", key)
    assert len(queue.device.sent) == 7 and r["state"] == "Terminada"
    assert len(r["sheets"][3]["attempts"]) == 1 and len(r["sheets"][3]["attempts"][0]["epson"]) == 2


@pytest.mark.parametrize(
    ("case", "state"),
    [
        ("cancelacion", "Cancelada"),
        ("incompleta", "Incompleta"),
        ("papel", "Esperando papel"),
        ("comunicacion", "Sin comunicación"),
        ("sin_avance", "Sin avance"),
    ],
)
def test_errors(tmp_path, case, state):
    q, s = setup(tmp_path, case)
    key = q.start(s["id"], True)["id"]
    for _ in range(3):
        q.tick()
    assert q.current()["sheets"][0]["state"] == state
    if case in ("cancelacion", "incompleta"):
        q.change(key, "recover", 1, "retry")
    q.device.scenario = "normal"
    for _ in range(5):
        q.tick()
    assert q.db.get("run", key)["state"] == "Terminada"
    assert len(q.device.sent) == (2 if case in ("cancelacion", "incompleta") else 1)


def test_disconnect_and_integrity(tmp_path):
    q, s = setup(tmp_path, "desconexion")
    with pytest.raises(ValueError):
        q.start(s["id"], True)
    q.device.scenario = "normal"
    (tmp_path / "impresiones" / (s["sheets"][0]["hash"] + ".pdf")).write_bytes(b"alterado")
    with pytest.raises(ValueError):
        q.start(s["id"], True)
    assert not q.device.sent


def test_api_flow(tmp_path, image_bytes):
    app = create_app(tmp_path, worker=False, downloads=tmp_path)
    q = app.state.queue
    with TestClient(app, base_url="http://127.0.0.1", headers={"x-estudio": "1"}) as api:
        assert api.post("/api/maintenance", headers={"origin": "https://example.com"}).status_code == 403
        p = api.post("/api/projects", json={"name": "P"}).json()
        url = "/api/projects/" + p["id"]
        assert p["settings"]["gap_mm"] == 4
        api.post(url + "/import/files", files={"files": ("a.png", image_bytes("PNG"))})
        assert api.post(url + "/preflight").json()["sheets"][0][0]["name"] == "a"
        s = api.post(url + "/prepare").json()
        original = api.get("/api/snapshots/" + s["id"] + "/pdf?n=1").content
        assert original == q.db.read(s, 1)
        body = {"snapshot": s["id"], "approved": True}
        p = api.get(url).json()
        p["name"] = "Copia"
        api.put(url, json=p)
        assert api.post("/api/runs", json=body).status_code == 422
        s = api.post(url + "/prepare").json()
        body["snapshot"] = s["id"]
        r = api.post("/api/runs", json=body).json()
        for _ in range(4):
            q.tick()
        path = "/api/runs/" + r["id"] + "/replace"
        assert api.post(path, json={"n": 1, "source": 0, "dest": 0}).status_code == 422
        rep = api.post(path, json={"n": 1, "source": 0, "dest": 8}).json()
        assert rep["sheets"][0]["slots"][0]["x"] == 141
        pdf = PdfReader(BytesIO(q.db.read(rep, 1)))
        assert len(pdf.pages[0].images) == 1
        assert api.get("/api/costs/" + rep["id"]).json()["budget"]["papel"] == 0
        assert api.post("/api/maintenance").json()["profile"]["page"] == "Letter"
        assert api.post("/api/calibration", json={"correction": {"x": 1, "y": 0.85}}).status_code == 200
