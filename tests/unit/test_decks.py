# ruff: noqa: E501
"""Formatos de mazo con muestras sintéticas que siguen la estructura de cada programa."""

import pytest

from impresion.importers.decks import COLUMNS, heading, read, write
from impresion.importers.links import BLOCKED, SITES, is_link, read_link
from proxies.importers.base import InvalidInputError
from proxies.models import ImageRef, Item

ID = "0c0b1d7e-1111-4222-8333-444455556666"


def rows(deck):
    return [(x.qty, x.name, x.set, x.number) for x in deck.lines]


def test_archidekt_text_with_every_option():
    deck = read(
        "Commander\n1x Ral, Monsoon Mage (mh3) 247 *F* [Commander{top}] ^Have,#37d67a^\n\n"
        "Mainboard\n10x Island (blb) 266 [Land]\n1 Sol Ring *E* [Ramp,Rocas{noPrice}] ^Don't Have,#f47373^\n"
        "1x Fire // Ice [Maybeboard{noDeck}{noPrice}]\n1x Ponder [Robo{noDeck}]\n1x Mi carta #CustomCard\n"
    )
    assert rows(deck) == [
        (1, "Ral, Monsoon Mage", "mh3", "247"),
        (10, "Island", "blb", "266"),
        (1, "Sol Ring", "", ""),
        (1, "Fire // Ice", "", ""),
        (1, "Ponder", "", ""),
    ]
    assert [x.outside for x in deck.lines] == [False, False, False, True, True]
    assert deck.lines[0].label == "Have" and deck.lines[0].section == "Commander"
    assert deck.lines[2].categories == ["Ramp", "Rocas"] and deck.lines[2].label == "Don't Have"
    assert "personalizada" in deck.problems[0]["message"]


def test_arena_mtgo_and_sideboard():
    deck = read("About\nName Tormenta\n\nDeck\n4 Lightning Bolt (2XM) 117\n\nSideboard\n2 Duress (M19) 94\n")
    assert deck.title == "Tormenta" and rows(deck)[1] == (2, "Duress", "m19", "94")
    assert [x.section for x in deck.lines] == ["Deck", "Sideboard"]
    deck = read("4 Jace, Vileblin Prodigy\n1 Ponder\nSB: 1 Pyroblast\n")
    assert rows(deck)[0] == (4, "Jace, Vileblin Prodigy", "", "") and deck.lines[2].section == "Sideboard"


def test_sections_comments_and_plain_names():
    deck = read("//NAME: Azul from deckstats.net\n\n//Lands [36]\n18 Island\n\n# Maybeboard\n1 Opt\n")
    assert deck.title == "Azul" and deck.lines[0].section == "Lands" and deck.lines[1].outside
    assert [x.name for x in read("Sol Ring\nArcane Signet (ltc) 273\n").lines] == ["Sol Ring", "Arcane Signet"]
    assert heading("Commander (1)") == "Commander" and heading("SIDEBOARD:") == "SIDEBOARD"
    deck = read("Rocas\n1 Sol Ring\n2 Mox Opal [es]\n")
    assert deck.lines[0].section == "Rocas" and deck.lines[1].lang == "es" and "sección" in deck.problems[0]["message"]
    deck = read("1 Sol Ring\nPonder\n1 Opt\n")
    assert len(deck.lines) == 2 and "Falta la cantidad" in deck.problems[0]["message"]


def test_edhrec():
    deck = read(
        "[deck title=Mazo de prueba]\n[Creatures]\n*1 Llanowar Elves\n[/Creatures]\n[Lands]\n*20 Forest\n[/Lands]\n[/deck]"
    )
    assert deck.title == "Mazo de prueba" and rows(deck) == [(1, "Llanowar Elves", "", ""), (20, "Forest", "", "")]
    assert [x.section for x in deck.lines] == ["Creatures", "Lands"]


def test_archidekt_csv():
    head = "Quantity,Name,Edition name,Edition code,Category,Secondary categories,Label,Collector number,Scryfall ID"
    body = f'1,"Ral, Monsoon Mage",Modern Horizons 3,mh3,Commander,"Izzet,Voladores",Have,247,{ID}'
    line = read(f"{head},Collector Number\n{body},own exact edition\n").lines[0]
    assert (line.name, line.set, line.number, line.id) == ("Ral, Monsoon Mage", "mh3", "247", ID)
    assert line.categories == ["Commander", "Izzet", "Voladores"] and line.label == "Have" and line.owned
    assert rows(read('1,"Ral, Monsoon Mage"\n2,Ponder\n')) == [(1, "Ral, Monsoon Mage", "", ""), (2, "Ponder", "", "")]
    assert rows(read(f"1,Sol Ring,cmm,{ID}\n1,Ponder,otp,{ID}\n"))[0] == (1, "Sol Ring", "cmm", "")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            '"Count","Tradelist Count","Name","Edition","Condition","Language","Foil","Tags","Last Modified","Collector Number"\n'
            '"2","0","Sol Ring","cmm","Near Mint","Spanish","","","2026-01-01","410"\n',
            (2, "Sol Ring", "cmm", "410", "", "es"),
        ),
        (
            "Name,Set code,Set name,Collector number,Foil,Rarity,Quantity,ManaBox ID,Scryfall ID,Language\n"
            f"Sol Ring,CMM,Commander Masters,410,normal,uncommon,2,1,{ID},en\n",
            (2, "Sol Ring", "cmm", "410", "Commander Masters", "en"),
        ),
        (
            "Count,Tradelist Count,Name,Edition,Edition Code,Card Number,Condition,Language,Foil\n"
            "2,0,Sol Ring,Commander Masters,cmm,410,Near Mint,English,\n",
            (2, "Sol Ring", "cmm", "410", "Commander Masters", "en"),
        ),
        (
            '"sep=,"\nFolder Name,Quantity,Trade Quantity,Card Name,Set Code,Set Name,Card Number,Condition,Printing,Language\n'
            "Caja,2,0,Sol Ring,CMM,Commander Masters,410,NearMint,Normal,English\n",
            (2, "Sol Ring", "cmm", "410", "Commander Masters", "en"),
        ),
        (
            "Name;Set Code;Collector's Number;Language;Number of Non-foil;Number of Foil\nSol Ring;CMM;410;English;1;1\n",
            (2, "Sol Ring", "cmm", "410", "", "en"),
        ),
        (
            "Count,Name,Edition,Condition,Language,Foil\n2,Sol Ring,Commander Masters,NM,English,\n",
            (2, "Sol Ring", "", "", "Commander Masters", "en"),
        ),
    ],
    ids=["moxfield", "manabox", "deckbox", "dragonshield", "lionseye", "cardsphere"],
)
def test_other_csv(text, expected):
    x = read(text).lines[0]
    assert (x.qty, x.name, x.set, x.number, x.set_name, x.lang) == expected


def test_unknown_table_asks_for_columns():
    text = "Sol Ring,rojo,2\nPonder,azul,1\n"
    deck = read(text)
    assert deck.table == [["Sol Ring", "rojo", "2"], ["Ponder", "azul", "1"]] and not deck.lines
    assert set(COLUMNS) >= {"name", "qty"}
    assert rows(read(text, ["name", "", "qty"])) == [(2, "Sol Ring", "", ""), (1, "Ponder", "", "")]


def test_xml_formats():
    deck = read('<?xml version="1.0"?>\n<Deck><Cards CatID="123" Quantity="4" Sideboard="true" Name="Ponder" /></Deck>')
    assert deck.lines[0].mtgo == 123 and deck.lines[0].section == "Sideboard" and not deck.lines[0].outside
    deck = read(
        '<cockatrice_deck version="1"><deckname>Azul</deckname><zone name="main">'
        f'<card number="2" name="Ponder" setShortName="LRW" collectorNumber="79" uuid="{ID}"/></zone>'
        '<zone name="side"><card number="1" name="Opt"/></zone></cockatrice_deck>'
    )
    assert deck.title == "Azul" and rows(deck)[0] == (2, "Ponder", "lrw", "79") and deck.lines[1].section == "Sideboard"
    for bad in ("<Deck><Cards", "<html><body/></html>", "", "   "):
        with pytest.raises(InvalidInputError):
            read(bad)


def items():
    front = ImageRef(sha256="0" * 64, ext="png", width=745, height=1040)
    source = {
        "set": "mh3",
        "collector_number": "247",
        "scryfall_id": ID,
        "mtgo_id": 9,
        "categories": ["Commander", "Izzet"],
    }
    side = {"section": "Sideboard", "set": "m19", "collector_number": "94"}
    return [
        Item(name="Ral, Monsoon Mage // Ral, Leyline Prodigy", front=front, source=source),
        Item(name="Duress", qty=2, front=front, source=side),
        Item(name='Look at "Me"', front=front),
    ]


@pytest.mark.parametrize("kind", ["texto", "csv", "arena", "dek"])
def test_export_round_trip(kind):
    text = write(items(), kind)
    back = read(text)
    back.lines.sort(key=lambda x: "RDL".index(x.name[0]))
    assert not back.problems and [x.qty for x in back.lines] == [1, 2, 1]
    assert back.lines[0].name.startswith("Ral, Monsoon Mage") and back.lines[2].name == 'Look at "Me"'
    if kind != "dek":
        assert (back.lines[0].set, back.lines[0].number) == ("mh3", "247")
    if kind in ("arena", "dek"):
        assert back.lines[1].section == "Sideboard"
    if kind == "csv":
        assert back.lines[0].id == ID and back.lines[0].categories == ["Commander", "Izzet"]


def test_links_are_recognized(http):
    import re

    cases = {
        "https://archidekt.com/decks/123/mi-mazo": ("Archidekt", "123"),
        "www.moxfield.com/decks/AbC-_1?x=1": ("Moxfield", "AbC-_1"),
        "https://www.mtggoldfish.com/deck/6789#paper": ("MTGGoldfish", "6789"),
        "https://www.mtgtop8.com/event?e=1&d=555&f=MO": ("MTGTop8", "555"),
        "https://edhrec.com/average-decks/ral-monsoon-mage": ("EDHREC", "ral-monsoon-mage"),
        "https://cubecobra.com/cube/list/modovintage": ("CubeCobra", "modovintage"),
        "https://aetherhub.com/Deck/mono-green-1442389": ("AetherHub", "1442389"),
        "https://deckstats.net/decks/264973/3697497-plantilla/en": ("Deckstats", "264973/3697497"),
    }
    for url, (site, key) in cases.items():
        assert is_link(url)
        clean = re.sub(r"^https?://", "", url)
        found = [(n, m[1]) for n, p, _ in SITES if (m := re.match(r"(?:www\.|m\.)?" + p, clean, re.I))]
        assert found == [(site, key)], url
    assert not is_link("1 Sol Ring") and not is_link("Sol Ring\n1 Opt")
    for host in BLOCKED:
        with pytest.raises(InvalidInputError):
            read_link(f"https://{host}/", http)
    # Un sitio ajeno con la dirección de otro dentro no se confunde con él.
    assert read_link("https://ejemplo.com/?u=archidekt.com/decks/1", http) is None
