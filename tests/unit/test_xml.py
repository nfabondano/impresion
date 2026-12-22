"""Los archivos XML de otras personas no pueden declarar entidades."""

import io
from zipfile import ZipFile

import pytest

from impresion.importers.decks import read_xml
from impresion.importers.word import read_word
from proxies.importers.base import InvalidInputError
from proxies.importers.mpcfill import parse_order

BOMB = '<!DOCTYPE x [<!ENTITY a "ja"><!ENTITY b "&a;&a;&a;">]><Deck>&b;</Deck>'


@pytest.mark.parametrize("read", [read_xml, parse_order])
def test_entities_are_rejected(read):
    with pytest.raises(InvalidInputError):
        read(BOMB)


def test_word_with_entities_is_rejected(tmp_path):
    file = io.BytesIO()
    with ZipFile(file, "w") as z:
        z.writestr("word/document.xml", BOMB)
    with pytest.raises(InvalidInputError):
        read_word(file.getvalue(), None, "mtg", "plain")
