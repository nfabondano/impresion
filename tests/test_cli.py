import json
import sys
from pathlib import Path

import pytest
from pypdf import PdfReader

from proxies.cli import main

FIX = Path(__file__).parent / "fixtures"
SAMPLE = FIX / "sample"


@pytest.fixture(autouse=True)
def in_tmp(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def manifest_row(name: str, front: Path, back: Path | None = None, oversized: bool = False) -> dict[str, object]:
    return {
        "qty": 1,
        "name": name,
        "set": "tst",
        "collector_number": "1",
        "id": name,
        "layout": "normal",
        "oversized": oversized,
        "front": str(front),
        "back": str(back) if back else None,
    }


@pytest.mark.skipif(sys.platform == "win32", reason="Comando heredado: solo Linux")
def test_deck_from_manifest_splits_oversized_without_network(capsys):
    Path("cache").mkdir()
    rows = [
        manifest_row("Alpha // Omega", SAMPLE / "front" / "alpha.png", SAMPLE / "back" / "alpha.png"),
        manifest_row("Plano", FIX / "plane.png", oversized=True),
    ]
    Path("cache/d.manifest.json").write_text(json.dumps(rows), encoding="utf-8")
    Path("d.txt").write_text(f"3 Alpha\n2 Plano\n1 {SAMPLE / 'front' / 'beta.png'}\n", encoding="utf-8")

    assert main(["layout", "d.txt", "--page", "a4", "--out", "out/d.pdf", "--no-fill"]) == 0

    out = capsys.readouterr().out.splitlines()
    assert out == [
        "out/d.pdf: 4 cartas mtg (63x88), 3x3 = 9/pág, 2 páginas, sangrado 1.5 mm, dorsos=auto, DPI mín 300",
        "out/d-oversized.pdf: 2 cartas oversized (88.9x127), 2x2 = 4/pág, 2 páginas, sangrado 1.5 mm, dorsos=auto, "
        "DPI mín 297",
        # solo beta es carta normal: Alpha es DFC y los planos son oversized
        "Precio de 1 carta normal (5 cartas con dorso u oversized, sin precio): "
        "Hermano $350 · Amigos y familiares $600 · Desconocidos $1.500 · costo aprox. $301",
    ]
    assert len(PdfReader("out/d.pdf").pages) == 2
    assert len(PdfReader("out/d-oversized.pdf").pages) == 2
    # dorso genérico en --cache (default ./cache), como antes del refactor
    assert sorted(p.name for p in Path("cache").glob("back-*")) == [
        "back-generic-63x88.png",
        "back-planechase-88.9x127.png",
    ]


def test_missing_manifest_image_exits_2(capsys):
    Path("cache").mkdir()
    Path("cache/d.manifest.json").write_text(json.dumps([manifest_row("X", Path("no-existe.png"))]), encoding="utf-8")
    Path("d.txt").write_text("1 X\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["layout", "d.txt"])
    assert exc.value.code == 2
    assert "sin imagen en caché para: X" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--page", "b5"], "tamaño de página desconocido"),
        (["--card", "gigante"], "tamaño de carta desconocido"),
        (["--backs", "no-existe.png"], "no se puede leer no-existe.png"),
        (["--backs", str(SAMPLE / "cards.txt")], "no es una imagen"),
        (["--offset-back", "1"], "ERROR"),
    ],
)
def test_layout_errors_exit_2(capsys, extra, message):
    assert main(["layout", str(SAMPLE), *extra]) == 2
    assert message in capsys.readouterr().err
    assert not Path("out").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Comando heredado: solo Linux")
def test_layout_reports_mixed_sheets(capsys):
    Path("cache").mkdir()
    rows = [manifest_row("Plano", FIX / "plane.png", oversized=True)]
    Path("cache/d.manifest.json").write_text(json.dumps(rows), encoding="utf-8")
    Path("d.txt").write_text(f"12 Plano\n12 {SAMPLE / 'front' / 'alpha.png'}\n", encoding="utf-8")
    assert main(["layout", "d.txt", "--page", "a4", "--out", "out/d.pdf"]) == 0
    (line,) = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("out/")]
    assert line.startswith("out/d-oversized.pdf: 12 cartas oversized") and "8 páginas" in line
    assert line.endswith("+12 normales en 4 hojas mixtas")
    assert not Path("out/d.pdf").exists()
