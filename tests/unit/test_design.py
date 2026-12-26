import io

import pytest
from fpdf import FPDF
from PIL import Image

from impresion.domain.design import SHEET, Design, parse, read_toml
from impresion.domain.profiles import MAGIC, Setup
from impresion.layout.compose import compose, picture
from impresion.layout.split import area, spans, split

DECK = """
[mazo]
nombre = "Eventos"
tamano = "{size}"
pie = "Prueba"

[mazo.dorso]
fondo = "II"
marca = "II"
titulo = "Evento"

[[carta]]
id = "E-1"
etapa = "II"
titulo = "Niebla"
amenaza = "{text}"
fortuna = "Algo bueno."
cantidad = 3

[[carta]]
id = "E-2"
titulo = "Ayuda"
cuerpo = 8
secciones = [{{ titulo = "Fase", texto = "Uno", puntos = ["Dos", "Tres"] }}]
"""


def deck(size="normal", text="Algo malo."):
    return DECK.format(size=size, text=text)


def test_marks_become_sections():
    rows = parse("suelto\n#! Rojo | nota\n- punto\n[ ] casilla\n___ Fecha\n---\n# Tira\n| 1 | | *3 | ~ |")
    assert [len(r) for r in rows] == [2, 1]
    loose, red = rows[0]
    assert loose.lines == [("p", "suelto")]
    assert (red.title, red.note, red.tone) == ("Rojo", "nota", "rojo")
    assert red.lines == [("li", "punto"), ("box", "casilla"), ("line", "Fecha")]
    assert rows[1][0].cells == ["1", "", "*3", "~"]


def test_toml_deck():
    title, cards = read_toml(deck())
    assert title == "Eventos" and [(c.name, c.qty, c.card) for c in cards] == [
        ("Niebla", 3, "65x100"),
        ("Ayuda", 1, "65x100"),
    ]
    event, helper = (c.front for c in cards)
    assert (event.mark, event.theme, event.foot) == ("II", "rojo", "Prueba · E-1")
    assert event.text == "#! Amenaza\nAlgo malo.\n\n#+ Fortuna\nAlgo bueno."
    assert helper.text == "# Fase\nUno\n- Dos\n- Tres" and helper.size == 8
    assert cards[0].back.kind == "dorso" and cards[0].back.theme == "rojo"


def test_toml_board_keeps_rows_and_gaps():
    text = """[mazo]
nombre = "T"
tamano = "a4"
[[carta]]
id = "T"
titulo = "Tablero"
pistas = [{ titulo = "Ronda", nota = "aviso", celdas = [1, "*2", "", " "] }]
filas = [[{ titulo = "A", casillas = ["x"] }, { titulo = "B", lineas = ["y"] }], [{ titulo = "C", texto = "z" }]]
"""
    card = read_toml(text)[1][0]
    assert card.card == SHEET and card.front.kind == "tablero"
    rows = parse(card.front.text)
    assert [[s.title for s in r] for r in rows] == [["Ronda"], ["A", "B"], ["C"]]
    assert rows[0][0].cells == ["1", "*2", "~", ""]


@pytest.mark.parametrize("text", ["[mazo]\nnombre=", "[mazo]\nnombre='x'", "[mazo]\nnombre='x'\ntamano='enorme'"])
def test_bad_toml_is_explained(text):
    with pytest.raises(ValueError, match="mazo|tamaño"):
        read_toml(text)


def test_same_text_same_bytes_and_size():
    design = read_toml(deck())[1][0].front
    data, size = compose(design, "65x100")
    assert data == compose(design, "65x100")[0] and size == 9
    image, _ = picture(design, "65x100", 180)
    assert abs(image.width / image.height - 0.65) < 0.01


def test_letter_shrinks_until_it_fits():
    design = Design(title="Larga", text="# Uno\n" + "palabra " * 90, size=11)
    _, size = compose(design, "63x88")
    assert 5.5 <= size < 11
    # Es el mayor que cabe: una décima más ya no entra.
    assert compose(design.model_copy(update={"size": size + 0.1}), "63x88")[1] == size


def test_too_much_text_and_unknown_symbols_are_refused():
    with pytest.raises(ValueError, match="no cabe"):
        compose(Design(title="X", text="palabra " * 900), "63x88")
    with pytest.raises(ValueError, match="⚔"):
        compose(Design(title="Duelo", text="Ataca ⚔"), "63x88")


@pytest.mark.parametrize("theme", ["neutro", "azul", "rojo", "verde", "claro"])
def test_background_is_lighter_above(theme):
    image, _ = picture(Design(kind="dorso", theme=theme), "65x100", 60)
    top, bottom = (sum(image.getpixel((image.width // 2, y))) for y in (image.height // 5, image.height - 12))
    assert top == bottom == 765 if theme == "claro" else top > bottom + 60


def board(width=420, height=297):
    pdf = FPDF(unit="mm", format=(width, height))
    pdf.add_page()
    pdf.rect(10, 10, width - 20, height - 20)
    return bytes(pdf.output())


def test_split_two_sheets_fit_and_overlap():
    page = area(MAGIC)
    result = split(board(), page, 2, 10)
    assert (result.cols, result.rows) == (2, 1) and 0.9 < result.scale < 1
    assert max(result.piece) <= max(page) and min(result.piece) <= min(page)
    left, right = result.boxes
    shared = (left[2] - right[0]) / result.sheet.width * result.size[0] * result.scale
    assert abs(shared - 10) < 0.3 and right[2] == result.sheet.width


def test_split_real_size_covers_everything():
    result = split(board(), area(MAGIC), 0, 10, "Alguien")
    assert result.scale == 1 and len(result.boxes) == 4
    assert result.piece[0] <= 285 and len(result.pieces()) == 4
    small = split(board(100, 80), area(MAGIC), 0, 10)
    assert len(small.boxes) == 1 and small.piece == pytest.approx((100, 80), abs=0.3)


def test_split_refuses_a_wall():
    buf = io.BytesIO()
    Image.new("L", (3000, 3000)).save(buf, "PNG", dpi=(40, 40))
    with pytest.raises(ValueError, match="hojas"):
        split(buf.getvalue(), area(MAGIC), 0, 10)


def test_spans_reach_both_ends():
    assert spans(300, 3, 0) == [(0, 100), (100, 200), (200, 300)]
    assert spans(1000, 2, 100) == [(0, 550), (450, 1000)]


def test_area_follows_the_paper():
    assert area(Setup(page="Letter").profile()) == (203, 267)
