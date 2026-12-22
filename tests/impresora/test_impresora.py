import io
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pypdf import PdfReader

from impresora import cli, ipp, maintenance, notify
from impresora.config import Config, config_path, load_config, state_path
from impresora.state import QUIET, Decision, State, decide, idle_days, load_state, observe, save_state

FIX = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 9, 29, 10, 0, tzinfo=UTC)


def plist(name: str) -> str:
    return (FIX / name).read_text("utf-8")


# ---------------------------------------------------------------- state


def test_observe_first_run_starts_clock_now():
    st = observe(State(), T0, counter=None, last_job=None)
    assert st.last_used == T0 and st.counter is None


def test_observe_counter_change_means_used():
    st = observe(State(), T0, counter=100, last_job=None)
    later = T0 + timedelta(days=3)
    same = observe(st, later, counter=100, last_job=None)
    assert same.last_used == T0
    changed = observe(same, later, counter=103, last_job=None)
    assert (changed.last_used, changed.counter) == (later, 103)
    # impresora apagada: se conserva el último contador
    assert observe(changed, later + timedelta(days=1), counter=None, last_job=None).counter == 103


def test_observe_cups_job_newer_wins_older_ignored():
    st = State(counter=None, last_used=T0)
    later, job = T0 + timedelta(days=5), T0 + timedelta(days=2)
    assert observe(st, later, counter=None, last_job=job).last_used == job
    assert observe(st, later, counter=None, last_job=T0 - timedelta(days=2)).last_used == T0


def test_decide():
    st = State(last_used=T0)
    assert decide(st, T0 + timedelta(days=6), threshold_days=7, reachable=True) is Decision.OK
    assert decide(st, T0 + timedelta(days=7), threshold_days=7, reachable=True) is Decision.PRINT
    assert decide(st, T0 + timedelta(days=7), threshold_days=7, reachable=False) is Decision.POWER_ON
    now = T0 + timedelta(days=8)
    notified = State(last_used=T0, last_notified=now - QUIET + timedelta(minutes=1))
    assert decide(notified, now, threshold_days=7, reachable=True) is Decision.QUIET
    expired = State(last_used=T0, last_notified=now - QUIET)
    assert decide(expired, now, threshold_days=7, reachable=True) is Decision.PRINT
    assert idle_days(State(), now) == 0.0


def test_state_roundtrip(tmp_path):
    path = tmp_path / "s" / "state.json"
    assert load_state(path) == State()
    st = State(counter=7, last_used=T0, last_notified=T0 + timedelta(hours=1))
    save_state(st, path)
    assert load_state(path) == st
    path.write_text('{"counter": "x"}')
    assert load_state(path) == State()


# ---------------------------------------------------------------- config


def test_config_defaults_and_file(tmp_path):
    assert load_config() == Config()
    assert config_path().parent.name == "impresora" and state_path().name == "state.json"
    p = tmp_path / "c.toml"
    p.write_text('printer = "EPSON"\nuri = "ipp://10.0.0.5/ipp/print"\nthreshold_days = 5\npage = "a4"\n')
    cfg = load_config(p)
    assert (cfg.printer, cfg.uri, cfg.threshold_days, cfg.page) == ("EPSON", "ipp://10.0.0.5/ipp/print", 5, "a4")
    assert cfg.cups_uri == "ipp://localhost/printers/EPSON"


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("otra = 1", "claves desconocidas"),
        ("threshold_days = 0", "threshold_days"),
        ('page = "a3"', "page"),
        ("printer = ", "c.toml"),
    ],
)
def test_config_errors(tmp_path, text, match):
    p = tmp_path / "c.toml"
    p.write_text(text)
    with pytest.raises(ValueError, match=match):
        load_config(p)


# ---------------------------------------------------------------- ipp


def test_parse_printer_status():
    st = ipp.printer_status_from(ipp.parse_plist(plist("printer_ok.plist")))
    assert (st.state, st.reasons, st.model, st.impressions) == ("idle", ["none"], "EPSON L8180 Series", 1234)
    assert [(m.name, m.level) for m in st.markers] == [("Black", 80), ("Photo Black", 65), ("Cyan", -1)]
    assert st.markers[2].color == "#00FFFF"
    empty = ipp.printer_status_from([{"printer-state": "stopped"}])
    assert (empty.state, empty.markers, empty.impressions) == ("stopped", [], None)


def test_parse_failure_with_loose_text_line():
    with pytest.raises(ipp.IppError, match="does not exist"):
        ipp.parse_plist(plist("not_found.plist"))
    with pytest.raises(ipp.IppError, match="ilegible"):
        ipp.parse_plist("<plist><dict>")
    with pytest.raises(ipp.IppError, match="no ejecutó"):
        ipp.parse_plist('<?xml version="1.0"?>\n<plist version="1.0">\n<dict>\n</dict>\n</plist>')


def test_last_completed():
    assert ipp.last_completed_from(ipp.parse_plist(plist("jobs.plist"))) == datetime.fromtimestamp(1790100000, UTC)
    assert ipp.last_completed_from([{"job-id": 1}]) is None


class FakeRun:
    def __init__(self, stdout="", stderr="", rc=0, exc=None):
        self.stdout, self.stderr, self.rc, self.exc = stdout, stderr, rc, exc
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(argv, self.rc, self.stdout, self.stderr)


def test_run_ipptool(monkeypatch):
    fake = FakeRun(stdout=plist("printer_ok.plist"))
    monkeypatch.setattr(subprocess, "run", fake)
    st = ipp.printer_status("ipp://10.0.0.5/ipp/print")
    assert st.impressions == 1234
    assert fake.calls[0][:4] == ["ipptool", "-X", "-T", "10"] and fake.calls[0][4] == "ipp://10.0.0.5/ipp/print"
    monkeypatch.setattr(subprocess, "run", FakeRun(stderr="ipptool: Unable to connect", rc=1))
    with pytest.raises(ipp.IppError, match="Unable to connect"):
        ipp.printer_status("ipp://x/")
    monkeypatch.setattr(subprocess, "run", FakeRun(rc=1))
    with pytest.raises(ipp.IppError, match="código 1"):
        ipp.printer_status("ipp://x/")
    monkeypatch.setattr(subprocess, "run", FakeRun(exc=FileNotFoundError()))
    with pytest.raises(ipp.IppError, match="cups-ipp-utils"):
        ipp.printer_status("ipp://x/")
    monkeypatch.setattr(subprocess, "run", FakeRun(exc=subprocess.TimeoutExpired("ipptool", 15)))
    with pytest.raises(ipp.IppError, match="no respondió"):
        ipp.last_completed_job("ipp://x/")


def test_device_uri(monkeypatch, tmp_path):
    monkeypatch.setattr(subprocess, "run", FakeRun(stdout="device for L8180: ipp://EPSON1.local:631/ipp/print\n"))
    assert ipp.device_uri("L8180") == "ipp://EPSON1.local:631/ipp/print"
    monkeypatch.setattr(subprocess, "run", FakeRun(stdout="device for L8180: dnssd://EPSON%20L8180._ipp._tcp.local/\n"))
    assert ipp.device_uri("L8180") is None
    monkeypatch.setattr(subprocess, "run", FakeRun(exc=FileNotFoundError()))
    assert ipp.device_uri("L8180") is None
    assert "printer-impressions-completed" in ipp.write_test(tmp_path / "t.test").read_text()


# ---------------------------------------------------------------- maintenance / notify


@pytest.mark.parametrize("page", ["letter", "a4"])
def test_maintenance_pdf_is_valid(page):
    data = maintenance.build_pdf(page, datetime(2026, 9, 29, 10, 0))
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 1
    w, h = maintenance.PAGE_MM[page]
    box = reader.pages[0].mediabox
    assert abs(float(box.width) - w * maintenance.MM) < 0.1 and abs(float(box.height) - h * maintenance.MM) < 0.1
    assert "Hoja de mantenimiento - 2026-09-29 10:00" in reader.pages[0].extract_text()


def test_maintenance_lp_and_submit(monkeypatch, tmp_path):
    args = maintenance.lp_args(tmp_path / "m.pdf", "L8180", "a4")
    assert args[:3] == ["lp", "-d", "L8180"] and "media=A4" in args and "print-scaling=none" in args
    monkeypatch.setattr(subprocess, "run", FakeRun(stdout="request id is L8180-3 (1 file(s))\n"))
    assert maintenance.submit(args) == "request id is L8180-3 (1 file(s))"
    monkeypatch.setattr(subprocess, "run", FakeRun(stderr="lp: The printer or class does not exist.", rc=1))
    with pytest.raises(RuntimeError, match="does not exist"):
        maintenance.submit(args)
    monkeypatch.setattr(subprocess, "run", FakeRun(exc=FileNotFoundError()))
    with pytest.raises(RuntimeError, match="cups-client"):
        maintenance.submit(args)


def test_notify_plain(monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(subprocess, "run", fake)
    notify.notify("s", "b")
    assert fake.calls[0][0] == "notify-send" and fake.calls[0][-2:] == ["s", "b"]
    monkeypatch.setattr(subprocess, "run", FakeRun(exc=FileNotFoundError()))
    notify.notify("s", "b")  # sin notify-send: no falla


def test_ask_zenity(monkeypatch):
    fake = FakeRun(rc=0)
    monkeypatch.setattr(subprocess, "run", fake)
    assert notify.ask("s", "b", "Imprimir", wait_s=60) is True
    assert fake.calls[0][:2] == ["zenity", "--question"] and "--ok-label=Imprimir" in fake.calls[0]
    assert "--timeout=60" in fake.calls[0]
    for rc in (1, 5, -15):  # «Ahora no», timeout de zenity, matado
        monkeypatch.setattr(subprocess, "run", FakeRun(rc=rc))
        assert notify.ask("s", "b", "Imprimir") is False
    monkeypatch.setattr(subprocess, "run", FakeRun(exc=subprocess.TimeoutExpired("zenity", 1)))
    assert notify.ask("s", "b", "Imprimir") is False


def test_ask_falls_back_to_notify_send(monkeypatch):
    replies = {"zenity": FileNotFoundError(), "notify-send": "yes\n"}
    calls: list[list[str]] = []

    def run(argv, **kw):
        calls.append(list(argv))
        r = replies[argv[0]]
        if isinstance(r, BaseException):
            raise r
        return subprocess.CompletedProcess(argv, 0, r, "")

    monkeypatch.setattr(subprocess, "run", run)
    assert notify.ask("s", "b", "Imprimir") is True
    assert "--action=yes=Imprimir" in calls[1]
    replies["notify-send"] = "\n"
    assert notify.ask("s", "b", "Imprimir") is False
    replies["notify-send"] = FileNotFoundError()
    assert notify.ask("s", "b", "Imprimir") is False


# ---------------------------------------------------------------- CLI


@pytest.fixture
def world(monkeypatch):
    """Impresora y CUPS falsos; `w` controla lo que responden."""

    class W:
        status: ipp.PrinterStatus | None = ipp.PrinterStatus(
            "idle", ["none"], "EPSON L8180", [ipp.Marker("Cyan", 50, "")], 10
        )
        last_job: datetime | None = None
        now = T0
        chosen: str | None = None
        notified: list[str] = []
        printed: list[list[str]] = []
        print_error: str | None = None

    w = W()

    def status(uri):
        if w.status is None:
            raise ipp.IppError("Unable to connect")
        return w.status

    def last_job(uri):
        return w.last_job

    def submit(args):
        if w.print_error:
            raise RuntimeError(w.print_error)
        w.printed.append(args)
        return "request id is L8180-1"

    def fake_notify(summary, body):
        w.notified.append(summary)

    def fake_ask(summary, body, ok_label, **kw):
        w.notified.append(summary)
        return w.chosen == "print"

    monkeypatch.setattr(ipp, "printer_status", status)
    monkeypatch.setattr(ipp, "last_completed_job", last_job)
    monkeypatch.setattr(ipp, "device_uri", lambda q: "ipp://printer/ipp/print")
    monkeypatch.setattr(maintenance, "submit", submit)
    monkeypatch.setattr(notify, "notify", fake_notify)
    monkeypatch.setattr(notify, "ask", fake_ask)
    monkeypatch.setattr(cli, "_now", lambda: w.now)
    return w


def test_cli_check_flow(world, capsys):
    assert cli.main(["check"]) == 0  # primera vez: el reloj empieza
    assert "ok: 0.0 días" in capsys.readouterr().out and not world.notified

    world.now = T0 + timedelta(days=8)
    assert cli.main(["check", "--dry-run"]) == 0
    assert "print: 8.0 días" in capsys.readouterr().out and not world.notified

    world.chosen = None  # aviso ignorado
    assert cli.main(["check"]) == 0
    assert len(world.notified) == 1 and not world.printed
    assert cli.main(["check"]) == 0  # mismo día: silencio
    assert "quiet" in capsys.readouterr().out and len(world.notified) == 1

    world.now += QUIET
    world.chosen = "print"
    assert cli.main(["check"]) == 0
    assert len(world.printed) == 1 and world.printed[0][:3] == ["lp", "-d", "L8180"]
    assert load_state(state_path()).last_used == world.now  # la hoja cuenta como uso


def test_cli_check_power_on_and_print_error(world, capsys):
    cli.main(["check"])
    world.now = T0 + timedelta(days=10)
    world.status = None
    assert cli.main(["check"]) == 0
    assert world.notified and "Unable to connect" in capsys.readouterr().err

    world.status = ipp.PrinterStatus("idle", [], "", [], None)
    world.now += QUIET
    world.chosen = "print"
    world.print_error = "lp: sin papel"
    assert cli.main(["check"]) == 4
    assert load_state(state_path()).last_used == T0


def test_cli_status_counter_detects_other_devices(world, capsys):
    cli.main(["status"])
    world.now = T0 + timedelta(days=3)
    world.status = ipp.PrinterStatus("idle", [], "EPSON L8180", [ipp.Marker("Black", -1, "")], 12)
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "(0.0 días)" in out and "contador de páginas: 12" in out and "  ?   Black" in out


def test_cli_status_without_uri_and_cups_down(world, monkeypatch, capsys):
    monkeypatch.setattr(ipp, "device_uri", lambda q: None)

    def down(uri):
        raise ipp.IppError("scheduler is not running")

    monkeypatch.setattr(ipp, "last_completed_job", down)
    assert cli.main(["status"]) == 0
    err = capsys.readouterr().err
    assert "sin URI ipp://" in err and "scheduler is not running" in err


def test_cli_maintenance_and_config(world, tmp_path, capsys):
    assert cli.main(["maintenance", "--dry-run"]) == 0
    assert capsys.readouterr().out.startswith("lp -d L8180 -o media=Letter")
    out = tmp_path / "m.pdf"
    assert cli.main(["maintenance", "--out", str(out)]) == 0 and out.read_bytes().startswith(b"%PDF")
    world.now = T0 + timedelta(days=2)
    assert cli.main(["maintenance"]) == 0 and len(world.printed) == 1
    assert load_state(state_path()).last_used == world.now
    world.print_error = "x"
    assert cli.main(["maintenance"]) == 4

    assert cli.main(["config"]) == 0
    assert "no existe" in capsys.readouterr().out
    assert cli.main(["config", "--init"]) == 0
    assert config_path().exists()
    assert cli.main(["config", "--init"]) == 1
    config_path().write_text("threshold_days = 0")
    assert cli.main(["check"]) == 2
