import sys
from datetime import UTC, date, datetime, timedelta

import pytest

from proxies.control import (
    IdleInfo,
    control_needs,
    impresora_config_path,
    impresora_state_path,
    read_idle,
)
from proxies.printing import PaperProfile

NOW = datetime(2026, 10, 8, 15, 0, tzinfo=UTC)
CALIBRATED = date(2026, 10, 1)


def profile(**kw) -> PaperProfile:
    base = {"label": "x", "printer": "L8180/mate220", "duplex": "manual", "calibrated_on": CALIBRATED}
    return PaperProfile.model_validate({**base, **kw})


def idle(days: float, threshold: int = 7, printer: str = "L8180") -> IdleInfo:
    return IdleInfo(NOW - timedelta(days=days), threshold, printer)


def kinds(needs) -> list[str]:
    return [n.kind for n in needs]


def test_nothing_needed():
    assert control_needs("mate220", profile(), duplex=True, idle=idle(2), now=NOW) == []
    assert control_needs("mate220", profile(), duplex=True, idle=None, now=NOW) == []
    assert control_needs("mate220", profile(), duplex=True, idle=idle(-1), now=NOW) == []  # fecha futura


def test_maintenance_threshold():
    assert control_needs("m", profile(), duplex=False, idle=idle(6.99), now=NOW) == []
    (need,) = control_needs("m", profile(), duplex=False, idle=idle(7), now=NOW)  # igual que `impresora check`
    assert (need.kind, need.reason, need.command) == (
        "mantenimiento",
        "7 días sin imprimir (umbral 7)",
        "impresora maintenance",
    )
    (need,) = control_needs("m", profile(), duplex=False, idle=idle(9.6, threshold=3), now=NOW)
    assert need.reason == "9 días sin imprimir (umbral 3)"


def test_maintenance_only_for_the_watched_queue():
    assert control_needs("m", profile(printer="Otra/foto"), duplex=False, idle=idle(9), now=NOW) == []
    assert kinds(control_needs("m", profile(printer="L8180"), duplex=False, idle=idle(9), now=NOW)) == ["mantenimiento"]
    # sin impresora en el perfil → destino por defecto de CUPS: se asume la vigilada
    assert kinds(control_needs("m", profile(printer=None), duplex=False, idle=idle(9), now=NOW)) == ["mantenimiento"]


def test_calibration_reason_by_duplex():
    raw = profile(calibrated_on=None)
    (need,) = control_needs("mate220", raw, duplex=True, idle=None, now=NOW)
    assert need.kind == "calibracion" and need.command == "proxies calib --profile mate220 --print"
    assert need.reason == (
        "perfil mate220 sin calibrar: escala (regla de 100 mm) y offset del dorso; "
        "luego proxies profile mate220 --offset-back dx,dy"
    )
    (need,) = control_needs("mate220", raw, duplex=False, idle=None, now=NOW)
    assert "dorso" not in need.reason.split(";")[0]
    (need,) = control_needs("foto", profile(calibrated_on=None, duplex="none"), duplex=True, idle=None, now=NOW)
    assert "dorso" not in need.reason.split(";")[0]


def test_order_maintenance_first():
    needs = control_needs("bond", profile(calibrated_on=None), duplex=True, idle=idle(9), now=NOW)
    assert kinds(needs) == ["mantenimiento", "calibracion"]


# ---------------------------------------------------------------- lectura del estado de impresora


@pytest.mark.skipif(sys.platform == "win32", reason="Comando heredado: solo Linux")
def test_paths_follow_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "s"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "c"))
    assert impresora_state_path() == tmp_path / "s" / "impresora" / "state.json"
    assert impresora_config_path() == tmp_path / "c" / "impresora" / "config.toml"
    monkeypatch.delenv("XDG_STATE_HOME")
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert impresora_state_path() == tmp_path / "home" / ".local" / "state" / "impresora" / "state.json"
    assert impresora_config_path() == tmp_path / "home" / ".config" / "impresora" / "config.toml"


@pytest.mark.parametrize(
    "content",
    [None, "{no es json", "[]", '{"last_used": null}', '{"counter": 3}', '{"last_used": "ayer"}', "null"],
)
def test_read_idle_without_usable_state(tmp_path, content):
    state = tmp_path / "state.json"
    if content is not None:
        state.write_text(content, encoding="utf-8")
    assert read_idle(state, tmp_path / "config.toml") is None


def test_read_idle_defaults_and_naive_dates(tmp_path):
    state = tmp_path / "state.json"
    state.write_text('{"counter": null, "last_used": "2026-09-29T10:09:16"}', encoding="utf-8")
    info = read_idle(state, tmp_path / "no-existe.toml")
    assert info == IdleInfo(datetime(2026, 9, 29, 10, 9, 16, tzinfo=UTC), 7, "L8180")


@pytest.mark.parametrize(
    ("toml", "expected"),
    [
        ('printer = "Casa"\nthreshold_days = 3\n', (3, "Casa")),
        ("threshold_days = 0\n", (7, "L8180")),
        ('threshold_days = "3"\nprinter = ""\n', (7, "L8180")),
        ("threshold_days = true\n", (7, "L8180")),
        ("esto no es toml = = \n", (7, "L8180")),
    ],
)
def test_read_idle_config(tmp_path, toml, expected):
    state = tmp_path / "state.json"
    state.write_text('{"last_used": "2026-09-29T10:09:16.536344+00:00"}', encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text(toml, encoding="utf-8")
    info = read_idle(state, config)
    assert info is not None and (info.threshold_days, info.printer) == expected


def test_read_idle_uses_xdg_paths(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "impresora").mkdir()
    (tmp_path / "impresora" / "state.json").write_text('{"last_used": "2026-10-01T00:00:00+00:00"}')
    (tmp_path / "impresora" / "config.toml").write_text("threshold_days = 2\n")
    assert read_idle() == IdleInfo(datetime(2026, 10, 1, tzinfo=UTC), 2, "L8180")
