"""De cualquier fuente al papel elegido: importar, repartir, cambiar de edición y preparar. Sin red."""

import io
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from impresion.api.app import create_app
from impresion.images.normalize import prepare
from impresion.images.quality import quality
from impresion.importers.word import read_word
from impresion.layout.cards import cut_order
from proxies.models import ImageRef, Item
from proxies.store import ImageStore

sys.path.insert(0, str(Path(__file__).parents[1] / "e2e"))
from serve import Shop, card  # noqa: E402

NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
)


def drawing(rel, w=63.5, h=88.9, caption="", crop=""):
    return (
        f'<w:p><w:r><w:drawing><wp:inline><wp:extent cx="{round(w * 36000)}" cy="{round(h * 36000)}"/>'
        f'<wp:docPr id="1" name="i" descr="{caption}"/><a:graphic><a:graphicData><pic:pic><pic:blipFill>'
        f'<a:blip r:embed="{rel}"/>{crop}</pic:blipFill><pic:spPr/></pic:pic></a:graphicData></a:graphic>'
        "</wp:inline></w:drawing></w:r></w:p>"
    )


def word(body, images=()):
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {NS}><w:body>{body}</w:body></w:document>")
        rels = "".join(f'<Relationship Id="r{n}" Target="media/{n}.png"/>' for n in range(len(images)))
        z.writestr("word/_rels/document.xml.rels", f"<Relationships>{rels}</Relationships>")
        for n, data in enumerate(images):
            z.writestr(f"word/media/{n}.png", data)
    return out.getvalue()


@pytest.fixture
def api(tmp_path):
    (tmp_path / "descargas").mkdir()
    app = create_app(tmp_path / "datos", simulated=True, downloads=tmp_path / "descargas", worker=False)
    Shop(app.state.proxies.scryfall)
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-Estudio": "1"}) as client:
        yield client


def project(api):
    return api.post("/api/projects", json={"name": "Mazo"}).json()["id"]


def bring(api, pid, text="", files=(), **data):
    uploads = [("files", f) for f in files] or {"text": (None, text)}
    return api.post(f"/api/projects/{pid}/import/any", files=uploads, data={"text": text, **data})


def test_word_repeats_crops_and_captions(tmp_path):
    crop = '<a:srcRect l="10000" r="10000"/>'
    body = drawing("r0", caption="Guardián de prueba (tst) 146") * 2 + drawing("r1") + drawing("r0", caption="Otra")
    body += drawing("r1", crop=crop) + drawing("r2", w=60, h=12)
    logo = io.BytesIO()
    Image.new("RGB", (600, 120), "red").save(logo, "PNG")
    data = word(body, [card(1), card(2), logo.getvalue()])
    items, problems, text = read_word(data, ImageStore(tmp_path), "mtg", "plain")
    assert [(i.name, i.qty) for i in items][:2] == [("Guardián de prueba", 2), ("Carta sin nombre", 1)]
    assert items[0].source["set"] == "tst" and items[0].source["collector_number"] == "146"
    assert all(i.paper == "plain" and i.card == "mtg" for i in items) and not text
    assert "proporción" in problems[-1]["message"]
    again = read_word(data, ImageStore(tmp_path), "mtg", "plain")[0]
    assert [(i.name, i.qty, i.front) for i in again] == [(i.name, i.qty, i.front) for i in items]


def test_word_with_only_a_list(api):
    body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in ("2 Alfa (tst) 1", "1 Beta"))
    result = bring(api, project(api), files=[("lista.docx", word(body))]).json()
    assert result["cards"] == 3 and result["title"] == "lista"
    damaged = bring(api, project(api), files=[("malo.doc", b"\xd0\xcf\x11\xe0aaaa")])
    assert damaged.status_code >= 400 and ".docx" in damaged.json()["error"]["message"]


def test_same_input_gives_same_result(api):
    text = "2 Alfa\n1 Beta (otr) 2\n1 No existe\n1 Gama (zzz) 9\n1 Beta [Maybeboard{noDeck}]\n"
    results = []
    for _ in range(2):
        pid = project(api)
        r = bring(api, pid, text).json()
        sheets = api.get(f"/api/projects/{pid}/layout").json()["papers"]["glossy"]["sheets"]
        order = [i["id"] for i in r["project"]["items"]]
        results.append(
            (
                [(i["name"], i["qty"], i["source"]["scryfall_id"], i["front"]) for i in r["project"]["items"]],
                [[order.index(s["id"]) for s in sheet if s["id"]] for sheet in sheets],
                r["problems"],
                r["notes"],
            )
        )
        assert r["outside"] == [{"name": "Beta", "qty": 1}]
    assert results[0] == results[1]
    assert [p["name"] for p in results[0][2]] == ["No existe"]
    assert "ZZZ" in results[0][3][0]["message"]


def test_mixed_files_and_blocked_link(api):
    pid = project(api)
    files = [("a.png", card(5)), ("mazo.txt", b"1 Alfa\n"), (".DS_Store", b"x"), ("viejo.xls", b"PK\3\4zz")]
    result = bring(api, pid, files=files, paper="plain").json()
    assert result["cards"] == 2 and len(result["problems"]) == 1
    assert {i["paper"] for i in result["project"]["items"]} == {"plain"}
    blocked = bring(api, pid, "https://tappedout.net/mtg-decks/prueba/")
    assert blocked.status_code >= 400 and "TappedOut" in blocked.json()["error"]["message"]


def test_two_papers_two_versions_and_stale_preview(api):
    pid = project(api)
    p = bring(api, pid, "9 Alfa\n2 Beta\n1 Gama\n").json()["project"]
    p["items"][0]["paper"], p["items"][2]["paper"] = "plain", "none"
    p = api.put(f"/api/projects/{pid}", json=p).json()
    papers = api.get(f"/api/projects/{pid}/layout").json()["papers"]
    assert len(papers["plain"]["sheets"]) == 1 and papers["plain"]["free"] == 0  # nueve caben en Carta
    glossy = api.post(f"/api/projects/{pid}/prepare?paper=glossy").json()
    plain = api.post(f"/api/projects/{pid}/prepare?paper=plain").json()
    assert glossy["id"] != plain["id"]
    assert (glossy["profile"]["page"], plain["profile"]["page"]) == ("A4", "Letter")
    assert plain["profile"]["slot"] == "Cassette2" and plain["profile"]["color"]
    p["items"][1]["paper"] = "plain"
    api.put(f"/api/projects/{pid}", json=p)
    order = {"snapshot": plain["id"], "approved": True, "checked": True}
    stale = api.post("/api/runs", json=order)
    assert stale.status_code == 422 and "Cambió" in stale.json()["error"]["message"]
    order["snapshot"] = api.post(f"/api/projects/{pid}/prepare?paper=plain").json()["id"]
    assert api.post("/api/runs", json=order).status_code == 200


def test_change_edition_keeps_the_rest(api):
    pid = project(api)
    p = bring(api, pid, "3 Alfa (otr) 1 [Rocas]\n", paper="plain").json()["project"]
    item = p["items"][0]
    wanted = next(e for e in api.get("/api/editions?name=Alfa").json()["prints"] if e["set"] == "tst")
    body = {"choices": {item["id"]: wanted["id"]}}
    new = api.post(f"/api/projects/{pid}/art", json=body).json()["items"][0]
    assert (new["id"], new["qty"], new["paper"]) == (item["id"], 3, "plain")
    assert new["source"]["set"] == "tst" and new["source"]["categories"] == ["Rocas"]
    assert new["front"] != item["front"]


def test_better_only_proposes(api):
    pid = project(api)
    small = io.BytesIO()
    Image.open(io.BytesIO(card(1))).resize((488, 680)).save(small, "PNG")
    body = drawing("r0", caption="Alfa (otr) 1")
    p = bring(api, pid, files=[("m.docx", word(body, [small.getvalue()]))]).json()["project"]
    item = p["items"][0]
    assert api.get(f"/api/projects/{pid}/layout").json()["quality"][item["id"]]["level"] == "baja"
    found = api.post(f"/api/projects/{pid}/better", json={"ids": [item["id"]], "mode": "same"}).json()["proposals"]
    assert found[0]["card"]["set"] == "otr"
    assert api.get(f"/api/projects/{pid}").json()["items"][0]["front"] == item["front"]


def test_lists_round_trip(api):
    pid = project(api)
    bring(api, pid, "2 Alfa (tst) 1\n1 Beta (otr) 2\n")
    for kind in ("texto", "csv", "arena"):
        text = api.get(f"/api/projects/{pid}/list?kind={kind}").json()["text"]
        items = bring(api, project(api), text).json()["project"]["items"]
        assert [(i["name"], i["qty"], i["source"]["set"]) for i in items] == [("Alfa", 2, "tst"), ("Beta", 1, "otr")]


def slot(x, y, w=63, h=88, bleed=0.5):
    return dict(x=x - bleed, y=y - bleed, w=w + 2 * bleed, h=h + 2 * bleed, bleed=bleed, sha="a")


def test_cut_order_crosses_the_sheet_first():
    cuts = cut_order([slot(10 + 67 * c, 10 + 92 * r) for r in range(3) for c in range(3)])
    assert [c["n"] for c in cuts] == list(range(1, 13))
    assert [c["axis"] for c in cuts] == ["y"] * 6 + ["x"] * 6
    assert [c["at"] for c in cuts[:3]] == [10, 98, 102]
    # En una hoja mixta, un corte que partiría una pieza grande no se propone.
    cuts = cut_order([slot(10, 10, 127, 89), slot(141, 10), slot(141, 102)])
    assert all(c["at"] != 102 or c["axis"] == "y" for c in cuts)


def test_quality_levels():
    def level(w, h, **kw):
        return quality(Item(name="x", front=ImageRef(sha256="0" * 64, ext="png", width=w, height=h), **kw))

    assert level(745, 1040)["level"] == "nitida"
    assert level(650, 908)["level"] == "justa"
    assert level(488, 680)["level"] == "baja"
    mpc = level(2184, 2971)
    assert mpc["bleeding"] and not level(2184, 2971, trim=True)["bleeding"]
    assert level(745, 745)["cut"] > 20 and level(745, 745, fit="whole")["cut"] == 0


def test_fit_and_trim(tmp_path):
    im = Image.new("RGB", (900, 900), "white")
    im.paste("red", (0, 0, 60, 900))
    im.paste("red", (840, 0, 900, 900))
    im.save(tmp_path / "c.png")

    def edges(**kw):
        out = Image.open(io.BytesIO(prepare(tmp_path / "c.png", 63, 88, 0, False, 300, **kw)[0])).convert("RGB")
        return out.size, any(p[0] > 200 and p[1] < 80 for p in (out.getpixel((x, out.height // 2)) for x in range(9)))

    size, visible = edges()
    assert not visible  # llenar: se recortan los lados
    assert edges(fit="whole") == (size, True)
