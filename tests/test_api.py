import io
import json
import re
from pathlib import Path

import pytest
from conftest import FIX, FakeResponse, png_for
from fastapi.testclient import TestClient
from pypdf import PdfReader

from proxies.cli import build_parser
from proxies.scryfall import ScryfallClient
from proxies.web import create_app

SAMPLE = FIX / "sample"


@pytest.fixture
def app(tmp_path, http, scryfall_fake):
    client = ScryfallClient(http, intervals={"api": 0, "collection": 0, "image": 0})
    return create_app(tmp_path / "data", http=http, scryfall=client)


@pytest.fixture
def api(app):
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        yield c


@pytest.fixture
def project(api):
    r = api.post("/api/projects", json={"name": "Mazo"})
    assert r.status_code == 201
    return r.json()


def error_code(r):
    return r.json()["error"]["code"]


def upload_sample(api, pid, **form):
    files = [
        ("files", (f"sample/{p.relative_to(SAMPLE)}", p.read_bytes(), "application/octet-stream"))
        for p in sorted(SAMPLE.rglob("*"))
        if p.is_file()
    ]
    return api.post(f"/api/projects/{pid}/import/files", files=files, data=form)


def test_presets_and_static_root(api):
    r = api.get("/api/presets")
    assert r.status_code == 200
    body = r.json()
    assert {"name": "a4", "width_mm": 210.0, "height_mm": 297.0, "margin_mm": 5.0} in body["pages"]
    assert any(c["name"] == "oversized" for c in body["cards"])
    assert api.get("/").headers["content-type"].startswith("text/html")


def test_static_ui_references_resolve(api):
    """Cada src/href local de index.html y cada import relativo de los módulos JS se sirve con el tipo correcto."""
    html = api.get("/").text
    refs = set(re.findall(r'(?:src|href)="(/[^"]*)"', html)) - {"/api/calibration.pdf"}
    modules = {"/app.js"}
    seen: set[str] = set()
    while modules:
        path = modules.pop()
        seen.add(path)
        r = api.get(path)
        assert r.status_code == 200, path
        assert r.headers["content-type"].startswith("text/javascript"), path
        for dep in re.findall(r'from\s+"\./([\w.-]+\.js)"', r.text):
            if f"/{dep}" not in seen:
                modules.add(f"/{dep}")
        refs |= set(re.findall(r'"(/vendor/[^"]+)"', r.text))
    assert {"/app.js", "/api.js", "/state.js", "/dnd.js", "/preview.js"} <= seen
    for path in refs:
        r = api.get(path)
        assert r.status_code == 200, path
    assert api.get("/styles.css").headers["content-type"].startswith("text/css")
    assert api.get("/vendor/pdfjs/pdf.worker.min.mjs").headers["content-type"].startswith("text/javascript")


def test_project_crud(api, project, tmp_path):
    pid = project["id"]
    assert project["items"] == [] and project["settings"]["page"] == "a4"
    assert (tmp_path / "data" / "projects" / f"{pid}.json").exists()
    assert [p["id"] for p in api.get("/api/projects").json()] == [pid]

    project["name"] = "Renombrado"
    project["settings"]["page"] = "carta"
    r = api.put(f"/api/projects/{pid}", json=project)
    assert r.status_code == 200 and r.json()["name"] == "Renombrado"
    assert r.json()["updated_at"] > project["updated_at"]
    assert api.get(f"/api/projects/{pid}").json()["settings"]["page"] == "carta"

    dup = api.post(f"/api/projects/{pid}/duplicate").json()
    assert dup["id"] != pid and dup["name"] == "Renombrado (copia)"
    assert len(api.get("/api/projects").json()) == 2

    assert api.delete(f"/api/projects/{pid}").status_code == 204
    r = api.get(f"/api/projects/{pid}")
    assert r.status_code == 404 and error_code(r) == "project_not_found"
    assert api.delete(f"/api/projects/{pid}").status_code == 404


def test_put_validation(api, project):
    pid = project["id"]
    assert error_code(api.put(f"/api/projects/{pid}", json={**project, "id": "otro"})) == "id_mismatch"
    bad = {**project, "settings": {**project["settings"], "page": "b5"}}
    r = api.put(f"/api/projects/{pid}", json=bad)
    assert r.status_code == 422 and error_code(r) == "validation_error"
    ghost = {"sha256": "0" * 64, "ext": "png", "width": 1, "height": 1}
    r = api.put(f"/api/projects/{pid}", json={**project, "items": [{"name": "x", "front": ghost}]})
    assert (r.status_code, error_code(r), r.json()["error"]["details"]) == (422, "image_not_found", ["0" * 64])
    assert api.post("/api/projects", json={"name": ""}).status_code == 422
    assert api.get("/api/projects/..%2F..%2Fetc").status_code == 404


def test_import_text_and_errors(api, project):
    pid = project["id"]
    r = api.post(f"/api/projects/{pid}/import/text", json={"text": "2 Agyrem\n1 Mischievous Catgeist\n1 Nada\n"})
    assert r.status_code == 200
    body = r.json()
    assert [(i["name"], i["qty"], i["oversized"]) for i in body["added"]] == [
        ("Agyrem", 2, True),
        ("Mischievous Catgeist // Catlike Curiosity", 1, False),
    ]
    assert body["errors"] == [{"line": 3, "ref": "Nada", "message": "no encontrada en Scryfall"}]
    assert [i["id"] for i in api.get(f"/api/projects/{pid}").json()["items"]] == [i["id"] for i in body["added"]]

    r = api.post(f"/api/projects/{pid}/import/nope", json={})
    assert (r.status_code, error_code(r)) == (404, "importer_not_found")
    r = api.post(f"/api/projects/{pid}/import/text", json={"texto": "x"})
    assert (r.status_code, error_code(r)) == (422, "validation_error")
    assert api.post("/api/projects/noexiste/import/text", json={"text": "1 Agyrem"}).status_code == 404


def test_import_archidekt_and_url_errors(api, project, http):
    pid = project["id"]
    r = api.post(f"/api/projects/{pid}/import/archidekt", json={"ref": "https://moxfield.com/decks/x"})
    assert (r.status_code, error_code(r)) == (422, "invalid_input")
    r = api.post(f"/api/projects/{pid}/import/archidekt", json={"ref": "999"})
    assert (r.status_code, error_code(r)) == (404, "upstream_error")
    http.route("GET", r"example\.test/", FakeResponse(content=b"<html>", headers={"Content-Type": "text/html"}))
    r = api.post(f"/api/projects/{pid}/import/url", json={"url": "https://example.test/page"})
    assert (r.status_code, error_code(r)) == (422, "invalid_input")
    http.route("POST", "collection", FakeResponse(500))
    r = api.post(f"/api/projects/{pid}/import/text", json={"text": "1 Agyrem"})
    assert (r.status_code, error_code(r)) == (502, "upstream_error")
    assert api.get(f"/api/projects/{pid}").json()["items"] == []


def test_import_moxfield(api, project, scryfall_fake):
    scryfall_fake.synthesize_unknown_ids = True  # los ids del fixture no están en scryfall_collection.json
    pid = project["id"]
    r = api.post(f"/api/projects/{pid}/import/moxfield", json={"ref": "mazo_de_prueba_0000001"})
    assert r.status_code == 200
    body = r.json()
    assert (len(body["added"]), body["errors"]) == (6, [])
    assert body["added"][0]["source"]["board"] == "commanders"
    assert [i["id"] for i in api.get(f"/api/projects/{pid}").json()["items"]] == [i["id"] for i in body["added"]]

    r = api.post(f"/api/projects/{pid}/import/moxfield", json={"ref": "https://archidekt.com/decks/1"})
    assert (r.status_code, error_code(r)) == (422, "invalid_input")
    r = api.post(f"/api/projects/{pid}/import/moxfield", json={"ref": "noSuchDeck"})
    assert (r.status_code, error_code(r)) == (404, "upstream_error")


def test_import_mpcfill(api, project, http):
    http.route(
        "GET",
        r"drive\.usercontent\.google\.com/download",
        lambda url, m, **kw: FakeResponse(content=png_for(url), headers={"Content-Type": "image/png"}),
    )
    pid = project["id"]
    xml = (FIX / "mpcfill_order.xml").read_text("utf-8")
    r = api.post(f"/api/projects/{pid}/import/mpcfill", json={"xml": xml, "card": "euro"})
    assert r.status_code == 200
    body = r.json()
    assert [(i["name"], i["qty"], i["card"]) for i in body["added"]] == [
        ("Island (Unsanctioned)", 9, "euro"),
        ("Rite of Flame", 1, "euro"),
    ]
    assert body["errors"] == [] and body["added"][0]["back"]["sha256"] == body["added"][1]["back"]["sha256"]

    r = api.post(f"/api/projects/{pid}/import/mpcfill", json={"xml": "<order>"})
    assert (r.status_code, error_code(r)) == (422, "invalid_input")


def test_import_url_scryfall(api, project, scryfall_fake):
    url = scryfall_fake.by_name("Gaea's Gift")["image_uris"]["large"]
    r = api.post(f"/api/projects/{project['id']}/import/url", json={"url": url, "html": "<img src=x>"})
    assert r.status_code == 200 and r.json()["added"][0]["name"] == "Gaea's Gift"


def test_import_files_multipart(api, project):
    pid = project["id"]
    r = upload_sample(api, pid, card="euro")
    assert r.status_code == 200, r.text
    added = r.json()["added"]
    assert [(i["name"], i["qty"], i["card"], i["back"] is not None) for i in added] == [
        ("alpha", 4, "euro", True),
        ("beta", 2, "euro", True),
        ("gamma", 1, "euro", True),
    ]
    r = api.post(
        f"/api/projects/{pid}/import/files",
        files=[("files", ("dorso.png", png_for("d"), "image/png"))],
        data={"role": "back"},
    )
    assert r.json()["added"] == [] and len(r.json()["images"]) == 1
    r = api.post(
        f"/api/projects/{pid}/import/files", files=[("files", ("a.png", b"x", "image/png"))], data={"role": "x"}
    )
    assert r.status_code == 422


def test_items_patch_delete_reorder_clear(api, project):
    pid = project["id"]
    items = upload_sample(api, pid).json()["added"]
    back = api.post(
        f"/api/projects/{pid}/import/files",
        files=[("files", ("d.png", png_for("d"), "image/png"))],
        data={"role": "back"},
    ).json()["images"][0]

    a = items[0]["id"]
    r = api.patch(
        f"/api/projects/{pid}/items/{a}", json={"qty": 9, "name": "Alfa", "card": "euro", "back": back["sha256"]}
    )
    assert r.status_code == 200
    assert (r.json()["qty"], r.json()["name"], r.json()["card"], r.json()["back"]) == (9, "Alfa", "euro", back)
    r = api.patch(f"/api/projects/{pid}/items/{a}", json={"back": None})
    assert r.json()["back"] is None and r.json()["qty"] == 9
    assert api.patch(f"/api/projects/{pid}/items/{a}", json={"qty": 0}).status_code == 422
    assert api.patch(f"/api/projects/{pid}/items/{a}", json={"qty": None}).status_code == 422
    assert api.patch(f"/api/projects/{pid}/items/{a}", json={"card": "gigante"}).status_code == 422
    assert error_code(api.patch(f"/api/projects/{pid}/items/{a}", json={"back": "1" * 64})) == "image_not_found"
    assert error_code(api.patch(f"/api/projects/{pid}/items/nope", json={"qty": 2})) == "item_not_found"

    ids = [i["id"] for i in items]
    assert api.post(f"/api/projects/{pid}/items/reorder", json={"ids": ids[::-1]}).status_code == 204
    assert [i["id"] for i in api.get(f"/api/projects/{pid}").json()["items"]] == ids[::-1]
    r = api.post(f"/api/projects/{pid}/items/reorder", json={"ids": ids[:2]})
    assert (r.status_code, error_code(r)) == (422, "invalid_order")
    assert api.post(f"/api/projects/{pid}/items/reorder", json={"ids": [ids[0]] * 3}).status_code == 422

    assert api.delete(f"/api/projects/{pid}/items/{ids[1]}").status_code == 204
    assert len(api.get(f"/api/projects/{pid}").json()["items"]) == 2
    assert api.delete(f"/api/projects/{pid}/items/{ids[1]}").status_code == 404
    assert api.delete(f"/api/projects/{pid}/items").status_code == 204
    assert api.get(f"/api/projects/{pid}").json()["items"] == []


def test_render_dry_and_pdf(api, project, tmp_path):
    pid = project["id"]
    upload_sample(api, pid)
    api.post(f"/api/projects/{pid}/import/text", json={"text": "1 Agyrem"})
    separate = {**project["settings"], "fill_mixed": False}
    assert api.post(f"/api/projects/{pid}/render?dry=1", json=separate).status_code == 200  # la guarda

    body = api.post(f"/api/projects/{pid}/render?dry=1").json()
    dry = body["results"]
    assert [(g["kind"], g["cards"], g["per_page"], g["pages"], g["url"]) for g in dry] == [
        ("standard", 7, 9, 2, None),
        ("oversized", 1, 4, 2, None),
    ]
    assert not (tmp_path / "data" / "out").exists()
    # las 7 de la muestra traen dorso propio y el plano es oversized: ninguna carta normal con precio
    assert (body["quote"]["cards"], body["quote"]["unpriced"]) == (0, 8)

    r = api.post(f"/api/projects/{pid}/render")
    assert r.status_code == 200, r.text
    assert r.json()["quote"] == body["quote"]
    results = r.json()["results"]
    assert [(g["kind"], g["pages"], g["cols"], g["rows"]) for g in results] == [
        ("standard", 2, 3, 3),
        ("oversized", 2, 2, 2),
    ]
    assert [g["min_dpi"] for g in results] != [None, None] and "pdf_path" not in results[0]
    for g, d in zip(results, dry, strict=True):
        assert (g["pages"], g["per_page"]) == (d["pages"], d["per_page"])
        pdf = api.get(g["url"])
        assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
        assert pdf.headers["content-disposition"].startswith("inline")
        assert len(PdfReader(io.BytesIO(pdf.content)).pages) == g["pages"]

    # settings en el cuerpo: se usan y se guardan; un grupo que desaparece borra su PDF viejo
    only_std = api.get(f"/api/projects/{pid}").json()
    only_std["items"] = [i for i in only_std["items"] if not i["oversized"]]
    api.put(f"/api/projects/{pid}", json=only_std)
    settings = {**project["settings"], "page": "carta", "backs": "none", "quality": "normal"}
    (g,) = api.post(f"/api/projects/{pid}/render", json=settings).json()["results"]
    assert (g["pages"], g["per_page"]) == (1, 9)
    assert api.get(f"/api/projects/{pid}").json()["settings"]["page"] == "carta"
    r = api.get(f"/api/projects/{pid}/pdf/oversized")
    assert (r.status_code, error_code(r)) == (404, "pdf_not_found")
    assert api.get(f"/api/projects/{pid}/pdf/otro").status_code == 422

    # último render: restaura la preview tras recargar; stale si el proyecto cambia; 404 si faltan los PDFs
    last = api.get(f"/api/projects/{pid}/render/last").json()
    assert (last["backs"], last["stale"], [x["url"] for x in last["results"]]) == ("none", False, [g["url"]])
    api.patch(f"/api/projects/{pid}/items/{only_std['items'][0]['id']}", json={"qty": 2})
    assert api.get(f"/api/projects/{pid}/render/last").json()["stale"] is True
    (tmp_path / "data" / "out" / pid / "standard.pdf").unlink()
    r = api.get(f"/api/projects/{pid}/render/last")
    assert (r.status_code, error_code(r)) == (404, "render_not_found")


def test_render_errors(api, project):
    pid = project["id"]
    assert error_code(api.get(f"/api/projects/{pid}/render/last")) == "render_not_found"
    assert error_code(api.get("/api/projects/noexiste/render/last")) == "project_not_found"
    empty = api.post(f"/api/projects/{pid}/render").json()
    assert (empty["results"], empty["quote"]["cards"], empty["quote"]["unpriced"]) == ([], 0, 0)
    upload_sample(api, pid, card="euro")
    api.post(f"/api/projects/{pid}/import/text", json={"text": "1 Gaea's Gift"})
    r = api.post(f"/api/projects/{pid}/render")
    assert (r.status_code, error_code(r)) == (422, "render_error")
    assert "mezcla tamaños" in r.json()["error"]["message"]
    r = api.post(f"/api/projects/{pid}/render?dry=1", json={"page": "b5"})
    assert (r.status_code, error_code(r)) == (422, "validation_error")


def test_render_quote_prices_normal_cards(api, project):
    pid = project["id"]
    beta = (SAMPLE / "front" / "beta.png").read_bytes()
    r = api.post(f"/api/projects/{pid}/import/files", files=[("files", ("solo.png", beta, "image/png"))])
    assert r.status_code == 200, r.text
    q = api.post(f"/api/projects/{pid}/render?dry=1").json()["quote"]
    assert (q["cards"], q["unpriced"], q["cost"]) == (1, 0, 301)
    assert [(p["key"], p["total"]) for p in q["prices"]] == [("hermano", 350), ("amigos", 600), ("desconocidos", 1_500)]


def test_images_thumbs_calibration_autocomplete(api, project):
    item = upload_sample(api, project["id"]).json()["added"][0]
    sha = item["front"]["sha256"]
    r = api.get(f"/api/images/{sha}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content == (SAMPLE / "front" / "alpha.png").read_bytes()
    assert "immutable" in r.headers["cache-control"]
    t = api.get(f"/api/images/{sha}/thumb")
    assert t.status_code == 200 and t.headers["content-type"] == "image/jpeg"
    assert (api.get(f"/api/images/{'0' * 64}").status_code, api.get("/api/images/zzz/thumb").status_code) == (404, 404)

    c = api.get("/api/calibration.pdf?page=carta&card=mtg&dx=0.5")
    assert c.headers["content-type"] == "application/pdf" and len(PdfReader(io.BytesIO(c.content)).pages) == 2
    assert error_code(api.get("/api/calibration.pdf?page=b5")) == "invalid_input"

    assert api.get("/api/scryfall/autocomplete?q=Agy").json() == {"names": ["Agyrem"]}
    assert api.get("/api/scryfall/autocomplete?q=A").json() == {"names": []}


def test_prints_and_item_art(api, project, scryfall_fake):
    """Arte alternativo: listar impresiones por nombre y cambiar la de un item conservando la cantidad."""
    pid = project["id"]
    alt_id = "11111111-2222-3333-4444-555555555555"
    other = {
        **scryfall_fake.by_name("Agyrem"),
        "id": alt_id,
        "set": "otro",
        "image_uris": {"png": f"https://cards.scryfall.io/png/front/1/1/{alt_id}.png"},
    }
    scryfall_fake.cards.append(other)

    r = api.get("/api/scryfall/prints?name=Agyrem")
    assert r.status_code == 200
    got = r.json()["prints"]
    assert [(p["set"], p["oversized"], p["two_faced"]) for p in got] == [("opca", True, False), ("otro", True, False)]
    assert got[0]["preview"].startswith("https://cards.scryfall.io/")
    assert api.get("/api/scryfall/prints?name=No%20Existe").json() == {"prints": []}
    scryfall_fake.cards.append({"id": "0" * 8 + "-0000-0000-0000-000000000000", "name": "Sin Imagen", "set": "x"})
    sin_imagen = api.get("/api/scryfall/prints?name=Sin%20Imagen").json()["prints"][0]
    assert (sin_imagen["preview"], sin_imagen["two_faced"]) == (None, False)
    assert api.get("/api/scryfall/prints").status_code == 422

    item = api.post(f"/api/projects/{pid}/import/text", json={"text": "3 Agyrem"}).json()["added"][0]
    r = api.post(f"/api/projects/{pid}/items/{item['id']}/art", json={"scryfall_id": other["id"]})
    assert r.status_code == 200
    changed = r.json()
    assert (changed["qty"], changed["source"]["set"], changed["card"]) == (3, "otro", "oversized")
    assert changed["front"]["sha256"] != item["front"]["sha256"]
    assert api.get(f"/api/projects/{pid}").json()["items"][0]["source"]["scryfall_id"] == other["id"]

    bad = api.post(f"/api/projects/{pid}/items/{item['id']}/art", json={"scryfall_id": "no-es-uuid"})
    assert (bad.status_code, error_code(bad)) == (422, "validation_error")
    missing = api.post(f"/api/projects/{pid}/items/nadie/art", json={"scryfall_id": other["id"]})
    assert (missing.status_code, error_code(missing)) == (404, "item_not_found")
    gone = api.post(
        f"/api/projects/{pid}/items/{item['id']}/art", json={"scryfall_id": "99999999-9999-9999-9999-999999999999"}
    )
    assert (gone.status_code, error_code(gone)) == (502, "upstream_error")


def test_error_format_and_local_only(app, api, http):
    r = api.get("/api/nada")
    assert r.status_code == 404 and set(r.json()["error"]) == {"code", "message", "details"}
    assert api.put("/api/presets").status_code == 405
    with TestClient(app, base_url="http://evil.test") as evil:
        assert error_code(evil.get("/api/presets")) == "forbidden_host"
    r = api.post("/api/projects", json={"name": "x"}, headers={"Origin": "https://evil.test"})
    assert (r.status_code, error_code(r)) == (403, "forbidden_origin")
    r = api.post("/api/projects", json={"name": "x"}, headers={"Origin": "http://localhost:8765"})
    assert r.status_code == 201
    assert api.get("/api/presets", headers={"Origin": "https://evil.test"}).status_code == 200


def test_unhandled_errors_are_json(tmp_path, http, scryfall_fake, monkeypatch):
    app = create_app(tmp_path / "d", http=http)
    monkeypatch.setattr(app.state.proxies.repo, "list", lambda: 1 / 0)
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as c:
        r = c.get("/api/projects")
    assert (r.status_code, error_code(r)) == (500, "internal_error")
    assert json.loads(r.text)["error"]["message"].startswith("ZeroDivisionError")


def test_cli_ui_parser():
    args = build_parser().parse_args(["ui", "--port", "9000", "--no-browser", "--data", "x"])
    assert (args.port, args.no_browser, args.data, args.fn.__name__) == (9000, True, "x", "cmd_ui")
    assert Path(build_parser().parse_args(["ui"]).data) == Path("data")


def test_print_setup_plan_and_send(api, project, monkeypatch):
    from proxies import printing

    monkeypatch.setattr(printing, "list_printers", lambda: (["L8180"], "L8180"))
    setup = api.get("/api/print/setup").json()
    assert (setup["printers"], setup["default_printer"], setup["cups_error"]) == (["L8180"], "L8180", None)
    assert setup["default_profile"] == "bond" and setup["profiles"]["mate220"]["duplex"] == "manual"

    pid = project["id"]
    r = api.get(f"/api/projects/{pid}/print/standard?profile=bond")
    assert (r.status_code, error_code(r)) == (404, "pdf_not_found")
    upload_sample(api, pid)
    assert api.post(f"/api/projects/{pid}/render").status_code == 200  # premium: con dorsos

    plan = api.get(f"/api/projects/{pid}/print/standard?profile=mate220").json()
    assert plan["profile"] == "mate220" and [s.split(" ")[0] for s in plan["steps"]] == ["1.", "2."]
    assert len(api.get(f"/api/projects/{pid}/print/standard").json()["steps"]) == 1  # bond: dúplex automático
    r = api.get(f"/api/projects/{pid}/print/standard?profile=foto")
    assert (r.status_code, error_code(r)) == (422, "invalid_input")

    sent: list[list[str]] = []
    monkeypatch.setattr(printing, "submit", lambda step: sent.append(step.args) or "L8180-7")
    r = api.post(f"/api/projects/{pid}/print/standard", json={"profile": "mate220", "step": 1})
    assert r.status_code == 200 and r.json()["job"] == "L8180-7" and "Dorsos" in r.json()["label"]
    assert "page-set=even" in sent[0] and sent[0][-1].endswith("standard.pdf")
    r = api.post(f"/api/projects/{pid}/print/standard", json={"profile": "mate220", "step": 2})
    assert (r.status_code, error_code(r)) == (422, "invalid_input")

    def fail(step):
        raise printing.PrintError("lp: Error - No default destination.")

    monkeypatch.setattr(printing, "submit", fail)
    r = api.post(f"/api/projects/{pid}/print/standard", json={})
    assert (r.status_code, error_code(r)) == (503, "print_error")

    def down():
        raise printing.PrintError("scheduler is not running")

    monkeypatch.setattr(printing, "list_printers", down)
    assert api.get("/api/print/setup").json()["cups_error"] == "scheduler is not running"


def test_print_plan_control(api, project, tmp_path, monkeypatch):
    import json
    import os
    from datetime import UTC, datetime, timedelta

    from proxies import printing

    pid = project["id"]
    upload_sample(api, pid)
    assert api.post(f"/api/projects/{pid}/render").status_code == 200  # premium: con dorsos
    assert api.get("/api/print/setup").json()["profiles"]["mate220"]["calibrated_on"] is None

    url = f"/api/projects/{pid}/print/standard?profile=mate220"
    calib = "proxies calib --profile mate220 --print"
    assert [(n["kind"], n["command"]) for n in api.get(url).json()["control"]] == [("calibracion", calib)]

    state = os.path.join(os.environ["XDG_STATE_HOME"], "impresora", "state.json")
    os.makedirs(os.path.dirname(state), exist_ok=True)
    last = (datetime.now(UTC) - timedelta(days=9)).isoformat()
    with open(state, "w", encoding="utf-8") as f:
        json.dump({"last_used": last}, f)
    control = api.get(url).json()["control"]
    assert [n["kind"] for n in control] == ["mantenimiento", "calibracion"]
    assert control[0]["reason"] == "9 días sin imprimir (umbral 7)" and "offset del dorso" in control[1]["reason"]

    cfg = printing.load_config()
    cfg.profiles["mate220"] = cfg.profiles["mate220"].model_copy(update={"calibrated_on": datetime.now(UTC).date()})
    printing.save_config(cfg)
    assert [n["kind"] for n in api.get(url).json()["control"]] == ["mantenimiento"]
    os.remove(state)
    assert api.get(url).json()["control"] == []
