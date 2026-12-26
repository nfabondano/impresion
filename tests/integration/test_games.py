"""Cartas escritas y tableros partidos: del texto a la hoja, por la API y por el comando para agentes."""

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from impresion import agent
from impresion.api.app import create_app
from impresion.domain.profiles import MAGIC

sys.path.insert(0, str(Path(__file__).parents[1] / "unit"))
from test_design import board, deck  # noqa: E402


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "datos", worker=False)
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-Estudio": "1"}) as api:
        yield api


@pytest.fixture
def base(client):
    return "/api/projects/" + client.post("/api/projects", json={"name": "Juego"}).json()["id"]


def design(**fields):
    return {"kind": "carta", "title": "Turno", "text": "# Uno\n- Dos"} | fields


def test_write_edit_and_print(client, base):
    back = {"kind": "dorso", "title": "Atrás"}
    body = dict(design=design(), back=back, card="65x100", qty=3)
    project = client.post(base + "/designs", json=body).json()
    [item] = project["items"]
    assert (item["name"], item["qty"], item["card"]) == ("Turno", 3, "65x100") and item["back"]
    assert project["settings"]["back_mode"] == "front", "El dorso no debe ocupar otra casilla"
    client.put(base, json=project | {"items": [item | {"paper": "plain", "target": [1, 2]}]})
    again = client.post(base + "/designs", json=body | dict(design=design(title="Otro"), item=item["id"], qty=1))
    [changed] = again.json()["items"]
    assert changed["id"] == item["id"] and changed["front"]["sha256"] != item["front"]["sha256"]
    assert (changed["name"], changed["paper"], changed["target"]) == ("Otro", "plain", [1, 2])
    layout = client.get(base + "/layout").json()
    assert layout["quality"][item["id"]]["level"] == "nitida" and not layout["quality"][item["id"]]["bleeding"]
    snap = client.post(base + "/prepare?paper=plain").json()
    assert len(snap["sheets"]) == 1 and not snap["review"]


def test_board_fills_the_sheet_of_its_paper(client, base):
    for paper, card in (("glossy", "198x285"), ("plain", "203x267")):
        body = dict(design=design(kind="tablero"), card="hoja", paper=paper)
        project = client.post(base + "/designs", json=body).json()
        assert project["items"][-1]["card"] == card
        snap = client.post(f"{base}/prepare?paper={paper}").json()
        assert len(snap["sheets"]) == 1 and len(snap["sheets"][0]["slots"]) == 1


def test_toml_import_and_bad_text(client, base):
    files = [("files", ("eventos.toml", deck().encode()))]
    result = client.post(base + "/import/any", files=files).json()
    assert (result["title"], result["cards"], result["problems"]) == ("Eventos", 4, [])
    assert all(i["source"]["categories"] == ["Eventos"] and i["back"] for i in result["project"]["items"])
    long = client.post(base + "/import/any", files=[("files", ("x.toml", deck(text="palabra " * 900).encode()))])
    assert long.status_code == 422 and "no cabe" in long.json()["error"]["message"]
    assert client.post("/api/designs/preview", json=dict(design=design(text="⚔"))).status_code == 422
    assert client.post(base + "/designs", json=dict(design=design(), item="otra")).status_code == 422
    assert client.post(base + "/better", json=dict(ids=[i["id"] for i in result["project"]["items"]])).json() == {
        "proposals": []
    }


def test_two_sided_deck_pairs_every_back(client, base):
    client.post(base + "/import/any", files=[("files", ("eventos.toml", deck().encode()))])
    setup = client.get("/api/profiles").json()["setups"]["glossy"]
    client.put("/api/setups/glossy", json=setup | {"sides": "two"})
    front = client.post(base + "/prepare").json()
    behind = client.get("/api/snapshots/" + front["other"]).json()
    ahead = [s for s in front["sheets"][0]["slots"] if "sha" in s]
    after = [s for s in behind["sheets"][0]["slots"] if "sha" in s]
    assert len(ahead) == len(after) == 4
    for a, b in zip(ahead, after, strict=True):
        assert a["x"] + a["w"] + b["x"] == pytest.approx(MAGIC.width) and a["y"] == b["y"]


def test_split_preview_then_add(client, base):
    send = {"files": {"file": ("mapa.pdf", board())}}
    look = client.post(base + "/split", **send, data={"look": "true"}).json()
    assert look["sheets"] == 2 and look["image"] and not client.get(base).json()["items"]
    made = client.post(base + "/split", **send, data={"credit": "Alguien"}).json()
    assert [i["name"] for i in made["project"]["items"]] == ["mapa · 1 de 2", "mapa · 2 de 2"]
    snap = client.post(base + "/prepare").json()
    assert len(snap["sheets"]) == 2 and not snap["review"]


def test_agent_writes_and_splits(tmp_path, capsys):
    def run(*args):
        code = agent.main(["--data", str(tmp_path / "datos"), "--simulate", *map(str, args)])
        return code, json.loads(capsys.readouterr().out)

    text = tmp_path / "carta.txt"
    text.write_text("# Fase\n- Uno", "utf-8")
    pid = run("crear", "Juego")[1]["id"]
    made = run("escribir", pid, text, "--titulo", "Turno", "--tamano", "65x100", "--dorso", "Juego")[1]
    assert made["name"] == "Turno" and made["two_sided"]
    text.write_text("# Fase\n- Dos", "utf-8")
    again = run("escribir", pid, text, "--carta", "Turno", "--cantidad", "4")[1]
    assert (again["id"], again["qty"], again["two_sided"]) == (made["id"], 4, True)
    (tmp_path / "mapa.pdf").write_bytes(board())
    cut = run("partir", pid, tmp_path / "mapa.pdf", "--hojas", 3)[1]
    assert cut["sheets"] == 3 and len(cut["added"]) == 3
