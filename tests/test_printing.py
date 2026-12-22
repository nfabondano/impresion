import subprocess
from pathlib import Path

import pytest

from proxies import printing
from proxies.cli import main
from proxies.printing import PaperProfile, PrinterConfig, PrintError, PrintStep

FIX = Path(__file__).parent / "fixtures"
SAMPLE = FIX / "sample"


def opts(args: list[str]) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args) if a == "-o"]


@pytest.fixture
def pdf(tmp_path) -> Path:
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.3\n")
    return p


class FakeRun:
    """Sustituye subprocess.run: registra argv y responde por el primer argumento."""

    def __init__(self, replies: dict[str, tuple[int, str, str]]):
        self.replies = replies
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        key = " ".join(argv[:2]) if " ".join(argv[:2]) in self.replies else argv[0]
        rc, out, err = self.replies[key]
        return subprocess.CompletedProcess(argv, rc, out, err)


# ---------------------------------------------------------------- plan puro


def test_lp_args_fixed_options(pdf):
    prof = PaperProfile(label="x", printer="L8180", page="a4", quality="high", media_type="stationery")
    args = printing.lp_args(pdf, prof)
    assert args[:3] == ["lp", "-d", "L8180"]
    assert args[-2:] == ["--", str(pdf)]
    assert opts(args) == [
        "media=A4",
        "print-scaling=none",
        "print-quality=5",
        "sides=one-sided",
        "media-type=stationery",
    ]


def test_lp_args_defaults_and_page_sets(pdf):
    prof = PaperProfile(label="x", page="a3plus", quality="draft", media_source="rear", reverse_backs=True)
    odd = printing.lp_args(pdf, prof, "odd")
    assert "-d" not in odd  # destino por defecto de CUPS
    assert "media=Custom.329x483mm" in opts(odd)
    assert "print-quality=3" in opts(odd) and "media-source=rear" in opts(odd)
    assert "page-set=odd" in opts(odd) and "outputorder=reverse" not in opts(odd)
    assert {"page-set=even", "outputorder=reverse"} <= set(opts(printing.lp_args(pdf, prof, "even")))
    assert "sides=two-sided-long-edge" in opts(printing.lp_args(pdf, prof, duplex=True))


@pytest.mark.parametrize(
    ("duplex", "backs", "expected"),
    [
        ("auto", False, [("all", "one-sided")]),
        ("manual", False, [("all", "one-sided")]),
        ("auto", True, [("all", "two-sided-long-edge")]),
        ("none", True, [("all", "one-sided")]),
        ("manual", True, [("odd", "one-sided"), ("even", "one-sided")]),
    ],
)
def test_plan_print_by_duplex(pdf, duplex, backs, expected):
    steps = printing.plan_print(pdf, PaperProfile(label="x", duplex=duplex), backs=backs)
    got = []
    for s in steps:
        o = opts(s.args)
        page_set = next((v.split("=")[1] for v in o if v.startswith("page-set=")), "all")
        sides = next(v.split("=")[1] for v in o if v.startswith("sides="))
        got.append((page_set, sides))
    assert got == expected
    assert all(s.label for s in steps)


def test_has_back_pages_reads_layout_marker(tmp_path):
    assert main(["layout", str(SAMPLE), "--quality", "normal", "--out", str(tmp_path / "n.pdf")]) == 0
    assert main(["layout", str(SAMPLE), "--quality", "premium", "--out", str(tmp_path / "p.pdf")]) == 0
    assert main(["calib", "--page", "a4", "--out", str(tmp_path / "c.pdf")]) == 0
    assert not printing.has_back_pages(tmp_path / "n.pdf")
    assert printing.has_back_pages(tmp_path / "p.pdf")
    assert printing.has_back_pages(tmp_path / "c.pdf")


# ---------------------------------------------------------------- config


def test_config_defaults_roundtrip_and_unknown(tmp_path):
    path = tmp_path / "cfg" / "printer.json"
    cfg = printing.load_config(path)
    assert cfg.default_profile == "bond" and set(cfg.profiles) == {"bond", "mate220"}
    assert cfg.profiles["bond"].duplex == "auto" and cfg.profiles["mate220"].duplex == "manual"
    cfg.profiles["bond"] = cfg.profiles["bond"].model_copy(update={"offset_back_mm": (-0.8, 0.3)})
    printing.save_config(cfg, path)
    assert printing.load_config(path).profiles["bond"].offset_back_mm == (-0.8, 0.3)
    with pytest.raises(ValueError, match="perfil desconocido 'foto'"):
        cfg.profile("foto")
    assert cfg.profile(None)[0] == "bond"
    with pytest.raises(ValueError):
        PaperProfile(label="x", page="nope")


def test_config_path_follows_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert printing.config_path() == tmp_path / "proxies" / "printer.json"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert printing.config_path() == Path.home() / ".config" / "proxies" / "printer.json"


# ---------------------------------------------------------------- CUPS


def test_submit_returns_job_id(monkeypatch):
    fake = FakeRun({"lp": (0, "request id is L8180-12 (1 file(s))\n", "")})
    monkeypatch.setattr(subprocess, "run", fake)
    assert printing.submit(PrintStep("x", ["lp", "a.pdf"])) == "L8180-12"
    assert fake.calls == [["lp", "a.pdf"]]


@pytest.mark.parametrize(
    ("exc", "message"),
    [
        (FileNotFoundError(), "cups-client"),
        (subprocess.TimeoutExpired("lp", 30), "no respondió"),
    ],
)
def test_run_errors(monkeypatch, exc, message):
    def boom(*a, **kw):
        raise exc

    monkeypatch.setattr(subprocess, "run", boom)
    with pytest.raises(PrintError, match=message):
        printing.submit(PrintStep("x", ["lp", "a.pdf"]))


def test_submit_nonzero_exit(monkeypatch):
    monkeypatch.setattr(subprocess, "run", FakeRun({"lp": (1, "", "lp: Error - No default destination.\n")}))
    with pytest.raises(PrintError, match="No default destination"):
        printing.submit(PrintStep("x", ["lp", "a.pdf"]))
    monkeypatch.setattr(subprocess, "run", FakeRun({"lp": (2, "", "")}))
    with pytest.raises(PrintError, match="código 2"):
        printing.submit(PrintStep("x", ["lp", "a.pdf"]))


def test_list_printers(monkeypatch):
    fake = FakeRun({"lpstat -e": (0, "L8180\nPDF\n", ""), "lpstat -d": (0, "system default destination: L8180\n", "")})
    monkeypatch.setattr(subprocess, "run", fake)
    assert printing.list_printers() == (["L8180", "PDF"], "L8180")
    fake = FakeRun({"lpstat -e": (0, "", ""), "lpstat -d": (1, "", "lpstat: No destinations added.")})
    monkeypatch.setattr(subprocess, "run", fake)
    assert printing.list_printers() == ([], None)
    monkeypatch.setattr(subprocess, "run", FakeRun({"lpstat -e": (1, "", "lpstat: No destinations added.")}))
    assert printing.list_printers() == ([], None)
    monkeypatch.setattr(subprocess, "run", FakeRun({"lpstat -e": (1, "", "scheduler is not running")}))
    with pytest.raises(PrintError, match="scheduler"):
        printing.list_printers()


# ---------------------------------------------------------------- CLI


def test_cli_print_dry_run(tmp_path, capsys):
    out = tmp_path / "p.pdf"
    assert main(["layout", str(SAMPLE), "--quality", "premium", "--page", "a4", "--out", str(out)]) == 0
    capsys.readouterr()
    assert main(["print", str(out), "--profile", "mate220", "--dry-run"]) == 0
    text = capsys.readouterr().out
    assert "1. Frentes" in text and "2. Dorsos" in text
    assert "page-set=odd" in text and "page-set=even" in text and "print-scaling=none" in text
    assert main(["print", str(tmp_path / "nada.pdf")]) == 2
    assert main(["print", str(out), "--profile", "foto"]) == 2


def test_cli_print_manual_duplex_waits_between_steps(tmp_path, monkeypatch, capsys):
    out = tmp_path / "c.pdf"
    assert main(["profile", "mate220", "--offset-back", "0,0"]) == 0  # calibrado: sin aviso de hoja de control
    assert main(["calib", "--page", "a4", "--out", str(out)]) == 0
    sent: list[str] = []
    monkeypatch.setattr(printing, "submit", lambda step: sent.append(step.label) or f"J-{len(sent)}")
    import proxies.cli as cli

    monkeypatch.setattr(cli, "submit", printing.submit)
    prompts: list[str] = []
    monkeypatch.setattr("builtins.input", lambda msg: prompts.append(msg) or "")
    assert main(["print", str(out), "--profile", "mate220"]) == 0
    assert len(sent) == 2 and len(prompts) == 1 and "Dorsos" in prompts[0]
    assert "trabajo J-2" in capsys.readouterr().out

    def cancel(msg):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", cancel)
    assert main(["print", str(out), "--profile", "mate220"]) == 130
    assert len(sent) == 3  # solo los frentes del segundo intento

    def fail(step):
        raise PrintError("lp: Error - No default destination.")

    monkeypatch.setattr(cli, "submit", fail)
    assert main(["print", str(out), "--profile", "mate220", "--yes"]) == 4


def test_cli_profile_set_and_layout_uses_it(tmp_path, capsys):
    assert main(["profile", "bond", "--offset-back", "-0.8,0.3", "--page", "a4", "--printer", "L8180"]) == 0
    assert main(["profile", "foto", "--label", "Glossy", "--duplex", "none", "--media-type", "", "--default"]) == 0
    cfg = printing.load_config()
    assert cfg.profiles["bond"].offset_back_mm == (-0.8, 0.3) and cfg.profiles["bond"].printer == "L8180"
    assert cfg.default_profile == "foto" and cfg.profiles["foto"].media_type is None
    assert main(["profile", "bond", "--offset-back", "x"]) == 2
    capsys.readouterr()
    assert main(["layout", str(SAMPLE), "--quality", "normal", "--profile", "bond"]) == 0
    assert Path("out/sample-a4-normal.pdf").exists()  # página del perfil
    assert main(["calib", "--profile", "bond"]) == 0
    assert "offset -0.8,0.3" in _pdf_text(Path("out/calib-a4-mtg.pdf"))


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    return PdfReader(path).pages[0].extract_text()


def test_cli_printers(monkeypatch, capsys):
    monkeypatch.setattr(printing, "list_printers", lambda: (["L8180"], "L8180"))
    import proxies.cli as cli

    assert cli.main(["printers"]) == 0
    text = capsys.readouterr().out
    assert "L8180 (defecto)" in text and "* bond" in text and "mate220" in text

    def down():
        raise PrintError("scheduler is not running")

    monkeypatch.setattr(printing, "list_printers", down)
    assert cli.main(["printers"]) == 0
    captured = capsys.readouterr()
    assert "ninguna" in captured.out and "scheduler" in captured.err


def test_default_profiles_are_valid():
    cfg = PrinterConfig()
    for p in cfg.profiles.values():
        assert p.offset_back_mm == (0.0, 0.0)


# ---------------------------------------------------------------- hoja de control

import json  # noqa: E402
import os  # noqa: E402
from datetime import UTC, date, datetime, timedelta  # noqa: E402


def idle_for(days: float) -> None:
    """state.json de impresora (en el XDG_STATE_HOME aislado de conftest) con `days` sin uso."""
    path = Path(os.environ["XDG_STATE_HOME"]) / "impresora" / "state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    last = datetime.now(UTC) - timedelta(days=days)
    path.write_text(json.dumps({"counter": None, "last_used": last.isoformat()}), encoding="utf-8")


def test_calibrated_on_old_json_and_profile_command(tmp_path, capsys):
    path = printing.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"profiles": {"bond": {"label": "viejo", "offset_back_mm": [0.5, 0]}}}', encoding="utf-8")
    assert printing.load_config().profiles["bond"].calibrated_on is None
    assert all(p.calibrated_on is None for p in PrinterConfig().profiles.values())

    assert main(["profile", "bond", "--label", "Bond"]) == 0
    assert printing.load_config().profiles["bond"].calibrated_on is None
    assert "sin calibrar" in capsys.readouterr().out
    assert main(["profile", "bond", "--offset-back", "0,0"]) == 0  # medir 0,0 también es calibrar
    assert printing.load_config().profiles["bond"].calibrated_on == date.today()
    assert f"calibrado {date.today().isoformat()}" in capsys.readouterr().out
    assert main(["profile", "bond", "--label", "Otro"]) == 0  # otros cambios conservan la fecha
    assert printing.load_config().profiles["bond"].calibrated_on == date.today()

    # calib/layout --offset-back no calibran el perfil
    assert main(["profile", "foto", "--duplex", "manual"]) == 0
    assert main(["calib", "--profile", "foto", "--offset-back", "1,1", "--out", str(tmp_path / "c.pdf")]) == 0
    out = tmp_path / "l.pdf"
    assert main(["layout", str(SAMPLE), "--profile", "foto", "--offset-back", "1,1", "--out", str(out)]) == 0
    assert printing.load_config().profiles["foto"].calibrated_on is None


def test_cli_print_asks_when_control_pending(tmp_path, monkeypatch, capsys):
    out = tmp_path / "s.pdf"
    assert main(["layout", str(SAMPLE), "--quality", "normal", "--page", "carta", "--out", str(out)]) == 0
    import proxies.cli as cli

    sent: list[str] = []
    monkeypatch.setattr(cli, "submit", lambda step: sent.append(step.label) or "J-1")
    prompts: list[str] = []
    monkeypatch.setattr("builtins.input", lambda msg: prompts.append(msg) or "")
    idle_for(9)
    capsys.readouterr()

    assert main(["print", str(out), "--profile", "bond"]) == 0
    text = capsys.readouterr().out
    assert "control: 9 días sin imprimir (umbral 7) → impresora maintenance" in text
    assert "control: perfil bond sin calibrar: escala (regla de 100 mm);" in text  # sin dorsos: sin offset
    assert len(prompts) == 1 and "imprimir igual" in prompts[0] and len(sent) == 1

    def cancel(msg):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", cancel)
    assert main(["print", str(out), "--profile", "bond"]) == 130 and len(sent) == 1
    assert main(["print", str(out), "--profile", "bond", "--yes"]) == 0 and len(sent) == 2
    capsys.readouterr()
    assert main(["print", str(out), "--profile", "bond", "--dry-run"]) == 0 and len(sent) == 2
    assert "control: 9 días" in capsys.readouterr().out

    idle_for(1)
    assert main(["profile", "bond", "--offset-back", "0,0"]) == 0
    monkeypatch.setattr("builtins.input", lambda msg: prompts.append(msg) or "")
    capsys.readouterr()
    assert main(["print", str(out), "--profile", "bond"]) == 0
    assert "control:" not in capsys.readouterr().out and len(prompts) == 1


def test_cli_calib_print_skips_calibration_need(tmp_path, monkeypatch, capsys):
    import proxies.cli as cli

    monkeypatch.setattr(cli, "submit", lambda step: "J-1")
    prompts: list[str] = []
    monkeypatch.setattr("builtins.input", lambda msg: prompts.append(msg) or "")
    idle_for(8)
    assert main(["calib", "--profile", "mate220", "--print", "--out", str(tmp_path / "c.pdf")]) == 0
    text = capsys.readouterr().out
    assert "control: 8 días sin imprimir" in text and "sin calibrar" not in text
    assert "imprimir igual" in prompts[0] and "Dorsos" in prompts[1]
    assert printing.load_config().profiles["mate220"].calibrated_on is None


def test_cli_control_exit_codes(tmp_path, capsys):
    assert main(["control", "--profile", "mate220"]) == 1  # sin calibrar; sin estado de impresora
    text = capsys.readouterr().out
    assert text.startswith("Hoja de control: SÍ (perfil mate220)")
    assert "proxies calib --profile mate220 --print" in text and "offset del dorso" in text
    assert "mantenimiento: sin datos (" in text and "calibración: nunca" in text

    assert main(["profile", "mate220", "--offset-back", "0.5,0"]) == 0
    capsys.readouterr()
    assert main(["control", "--profile", "mate220"]) == 0
    assert capsys.readouterr().out.startswith("Hoja de control: NO")

    idle_for(10)
    assert main(["control", "--profile", "mate220"]) == 1
    text = capsys.readouterr().out
    assert "impresora maintenance" in text and "`impresora status` lo actualiza" in text
    assert "10.0 días sin imprimir en L8180 (umbral 7)" in text

    # con PDF sin dorsos, la calibración de bond no menciona el dorso
    pdf = tmp_path / "s.pdf"
    assert main(["layout", str(SAMPLE), "--quality", "normal", "--out", str(pdf)]) == 0
    capsys.readouterr()
    assert main(["control", str(pdf), "--profile", "bond"]) == 1
    assert "y offset del dorso" not in capsys.readouterr().out
    assert main(["control", str(tmp_path / "nada.pdf")]) == 2
    assert main(["control", "--profile", "foto"]) == 2


def test_cli_layout_resamples_to_profile_raster(tmp_path, capsys):
    """La cola L8180hq rasteriza a 720 ppp: el perfil lo dice y `layout --profile` remuestrea a eso."""
    from pypdf import PdfReader

    assert main(["profile", "hq", "--page", "a4", "--resample-dpi", "720"]) == 0
    assert "raster=720 ppp" in capsys.readouterr().out
    res: dict[str, set[int]] = {}
    for name, extra in (("hq", ["--profile", "hq"]), ("def", []), ("cero", ["--resample-dpi", "0"])):
        out = tmp_path / f"{name}.pdf"
        assert main(["layout", str(SAMPLE), "--quality", "normal", "--page", "a4", *extra, "--out", str(out)]) == 0
        imgs = [img for page in PdfReader(str(out)).pages for img in page.images]
        res[name] = {round(img.image.width / (63 / 25.4)) for img in imgs}
    assert res["hq"] == {720}
    assert res["def"] == {360}
    assert 360 not in res["cero"] and 720 not in res["cero"]
