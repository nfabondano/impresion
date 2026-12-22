"""Lanzador de escritorio: contenido del .desktop y escritura bajo XDG_DATA_HOME."""

import sys
from pathlib import Path

import pytest

from proxies import desktop
from proxies.cli import main

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Entrada de menú: solo Linux")


def test_entry_text():
    text = desktop.entry_text(Path("/home/u/.local/bin/proxies"))
    assert text.startswith("[Desktop Entry]\nType=Application\n")
    assert "Exec=/home/u/.local/bin/proxies ui" in text
    assert "Icon=proxies" in text and "Terminal=false" in text
    assert text.endswith("\n")


def test_exec_line_interpreter_and_spaces():
    assert desktop.exec_line(Path("/usr/bin/python3.14")) == "/usr/bin/python3.14 -m proxies.cli ui"
    assert desktop.exec_line(Path("/opt/mis cosas/proxies")) == '"/opt/mis cosas/proxies" ui'


def test_data_home_follows_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "datos"))
    assert desktop.data_home() == tmp_path / "datos"
    monkeypatch.delenv("XDG_DATA_HOME")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert desktop.data_home() == tmp_path / ".local" / "share"


def test_install_is_idempotent_and_uninstall(tmp_path):
    files = desktop.install(tmp_path, Path("/bin/proxies"))
    assert files.entry == tmp_path / "applications" / "proxies.desktop"
    assert files.icon == tmp_path / "icons" / "hicolor" / "scalable" / "apps" / "proxies.svg"
    assert files.icon.read_text("utf-8").startswith("<svg")
    assert files.entry.stat().st_mode & 0o111  # ejecutable: algunos escritorios lo exigen

    desktop.install(tmp_path, Path("/bin/otro"))  # sobrescribe sin fallar
    assert "Exec=/bin/otro ui" in files.entry.read_text("utf-8")

    assert desktop.uninstall(tmp_path) == files.as_list()
    assert desktop.uninstall(tmp_path) == [] and not files.entry.exists()


def test_cli_desktop(tmp_path, capsys):
    root = tmp_path / "share"
    assert main(["desktop", "--dir", str(root), "--exec", "/bin/proxies", "--dry-run"]) == 0
    assert "Exec=/bin/proxies ui" in capsys.readouterr().out
    assert not root.exists()  # --dry-run no escribe

    assert main(["desktop", "--dir", str(root), "--exec", "/bin/proxies"]) == 0
    entry = root / "applications" / "proxies.desktop"
    assert entry.exists() and "lanzador:" in capsys.readouterr().out

    assert main(["desktop", "--dir", str(root), "--uninstall"]) == 0
    assert not entry.exists() and "borrado" in capsys.readouterr().out
    assert main(["desktop", "--dir", str(root), "--uninstall"]) == 0
    assert "no había lanzador" in capsys.readouterr().out
