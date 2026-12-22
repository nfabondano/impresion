"""El comando para agentes: JSON estable, sin sesión previa y sin imprimir."""

import json
import threading

import pytest

from impresion import agent, desktop
from impresion.session import Presence


@pytest.fixture
def run(tmp_path, capsys):
    def call(*args):
        code = agent.main(["--data", str(tmp_path / "datos"), "--simulate", *map(str, args)])
        return code, json.loads(capsys.readouterr().out)

    return call


def test_project_to_pdf(run, tmp_path, image_bytes):
    image = tmp_path / "carta.png"
    image.write_bytes(image_bytes("PNG"))
    code, project = run("crear", "Mazo", "--formato", "mtg")
    assert code == 0 and project["cards"] == 0
    assert run("importar", project["id"], "--archivos", image)[1]["added"][0]["name"] == "carta"
    assert run("proyectos")[1][0]["count"] == 1
    assert run("proyectos", project["id"])[1]["items"][0]["qty"] == 1
    code, plan = run("preparar", project["id"])
    sheet = plan["brillante"]["sheets"][0]
    assert code == 0 and sheet["cards"] == ["carta"] and sheet["free"] == 8
    output = tmp_path / "mazo.pdf"
    assert run("exportar", project["id"], output)[0] == 0
    assert output.read_bytes().startswith(b"%PDF")
    code, error = run("exportar", project["id"], output)
    assert code == 1 and "Ya existe" in error["error"]


def test_status_and_errors(run):
    code, state = run("estado")
    assert code == 0 and state["simulated"] and state["printer"]["cartas"]["ready"]
    code, error = run("preparar", "inexistente")
    assert code == 1 and error["error"]


def test_uses_open_session(run, tmp_path, monkeypatch, capsys):
    ready, stop = threading.Event(), threading.Event()
    monkeypatch.setattr(Presence, "abandoned", lambda self: stop.is_set())
    monkeypatch.setattr(desktop, "open_window", lambda url, root: ready.set())
    args = ["--data", str(tmp_path / "datos"), "--simulate", "--port", "0"]
    thread = threading.Thread(target=desktop.main, args=(args,), daemon=True)
    thread.start()
    assert ready.wait(10)
    capsys.readouterr()  # el anuncio del servidor no es salida del agente
    monkeypatch.setattr(agent.uvicorn, "Server", None)
    try:
        assert run("crear", "Compartido")[0] == 0
    finally:
        stop.set()
        thread.join(10)
    assert not thread.is_alive()


def test_no_print_command():
    assert not {"imprimir", "print"} & set(agent.parser()._subparsers._group_actions[0].choices)


def test_share_and_export_by_paper(run, tmp_path, image_bytes):
    images = []
    for n, name in enumerate(("Bosque", "Anillo", "Rayo")):
        images.append(tmp_path / f"{name}.png")
        images[-1].write_bytes(image_bytes("PNG", color=(n * 60, 20, 30)))
    pid = run("crear", "Mazo")[1]["id"]
    assert len(run("importar", pid, "--archivos", *images, "--papel", "normal")[1]["added"]) == 3
    code, error = run("repartir", pid, "--brillante", "Bosque", "--tengo", "bosque")
    assert code == 1 and "dos papeles" in error["error"]
    assert run("repartir", pid, "--tengo", "Inexistente")[0] == 1
    code, state = run("repartir", pid, "--brillante", "bosque", "--tengo", "Rayo")
    assert code == 0 and state["papers"] == {"brillante": 1, "normal": 1, "tengo": 1}
    assert run("nombrar", pid, "Rayo", "Relámpago")[1]["name"] == "Relámpago"
    code, result = run("exportar", pid, tmp_path / "mazo.pdf")
    assert code == 0 and set(result) == {"brillante", "normal"}
    assert (tmp_path / "mazo-brillante.pdf").exists() and (tmp_path / "mazo-normal.pdf").exists()
    code, error = run("exportar", pid, tmp_path / "mazo.pdf")
    assert code == 1 and "Ya existe" in error["error"]
    text = run("lista", pid, "--papel", "normal")[1]
    assert text["count"] == 1 and "Anillo" in text["text"]


def test_filters():
    items = [
        dict(
            id="a", name="Isla", paper="glossy", source={"type_line": "Basic Land — Island", "categories": ["Tierra"]}
        ),
        dict(id="b", name="Opt", paper="plain", source={"type_line": "Instant // Land", "label": "Have"}),
    ]
    quality = {"a": {"level": "baja"}, "b": {"level": "nitida"}}
    for selector, expected in {
        "tipo:land": "a", "categoria:tierra": "a", "etiqueta:have": "b", "calidad:baja": "a", "papel:normal": "b",
        "OPT": "b", "a": "a",
    }.items():  # fmt: skip
        assert [i["id"] for i in agent.choose(items, quality, selector)] == [expected]


def test_change_edition_by_set_and_number(monkeypatch):
    item = dict(id="a", name="Isla", qty=1, paper="plain", back=None, source={})
    project = dict(id="p", name="M", settings={"default_card": "mtg"}, items=[item])
    sent = []

    class Studio:
        def json(self, path, method="GET", **kw):
            if path.startswith("editions"):
                return {
                    "prints": [
                        dict(id="uno", set="tst", collector_number="7"),
                        dict(id="dos", set="otr", collector_number="7"),
                    ]
                }
            sent.append(kw.get("json")) if method == "POST" else None
            return project

    args = agent.parser().parse_args(["cambiar", "p", "isla", "OTR 7"])
    agent.change(Studio(), args)
    assert sent == [{"choices": {"a": "dos"}}]
    args.edition = "zzz 1"
    with pytest.raises(agent.AgentError):
        agent.change(Studio(), args)
