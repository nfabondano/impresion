"""El lanzador conserva la dirección de cada sesión, incluso con el puerto ocupado."""

import asyncio
import errno
import threading
from unittest.mock import AsyncMock, MagicMock, Mock, call

import pytest
import uvicorn

from impresion import desktop
from impresion.session import Presence


def test_simulator_busy_port_and_second_launch(tmp_path, monkeypatch, capsys):
    args = ["--data", str(tmp_path), "--simulate"]
    lock = tmp_path / "servidor-simulado.lock"
    lock.write_text("8765")
    listener = MagicMock()
    listener.__enter__.return_value = listener
    listener.bind.side_effect = [OSError(errno.EADDRINUSE, "Address already in use"), None]
    listener.getsockname.return_value = ("127.0.0.1", 42123)
    factory = Mock(return_value=listener)
    monkeypatch.setattr(desktop, "socket", factory)
    opened = threading.Event()
    browser = Mock(side_effect=lambda url, root: opened.set())
    monkeypatch.setattr(desktop, "open_window", browser)
    monkeypatch.setattr(uvicorn.Config, "get_loop_factory", lambda self: asyncio.new_event_loop)

    async def create_server(self, protocol, *, sock, **kwargs):
        assert sock is listener
        assert lock.read_text() == ""
        browser.assert_not_called()
        return Mock(wait_closed=AsyncMock())

    async def check_session(server):
        assert server.config.port == 42123
        assert lock.read_text() == "42123"
        assert opened.wait(timeout=2)
        desktop.main([*args, "--port", "8765", "--no-browser"])
        desktop.main(args)

    monkeypatch.setattr(asyncio.BaseEventLoop, "create_server", create_server)
    monkeypatch.setattr(desktop.DesktopServer, "main_loop", check_session)
    desktop.main(args)
    factory.assert_called_once()
    assert listener.bind.call_args_list == [call(("127.0.0.1", 8765)), call(("127.0.0.1", 0))]
    url = "http://127.0.0.1:42123/"
    assert browser.call_args_list == [call(url, tmp_path), call(url, tmp_path)]
    assert capsys.readouterr().out.count(url) == 3
    assert lock.read_text() == ""


@pytest.mark.parametrize(("args", "preferred"), [([], 8766), (["--simulate"], 8765), (["--port", "0"], 0)])
def test_bind_error_does_not_start_app(tmp_path, monkeypatch, args, preferred):
    listener = MagicMock()
    listener.__enter__.return_value = listener
    listener.bind.side_effect = PermissionError(errno.EACCES, "Permission denied")
    monkeypatch.setattr(desktop, "socket", Mock(return_value=listener))
    app = Mock()
    monkeypatch.setattr(desktop, "create_app", app)
    with pytest.raises(PermissionError):
        desktop.main(["--data", str(tmp_path), *args])
    listener.bind.assert_called_once_with(("127.0.0.1", preferred))
    app.assert_not_called()


def test_free_port_is_kept():
    listener = Mock()
    listener.getsockname.return_value = ("127.0.0.1", 8765)
    assert desktop.bind_port(listener, 8765) == 8765
    listener.bind.assert_called_once_with(("127.0.0.1", 8765))


def test_reopen_during_startup(tmp_path, monkeypatch):
    path = tmp_path / "servidor-simulado.lock"
    with path.open("a+") as owner, path.open("a+") as lock:
        assert desktop.acquire(owner) is None
        monkeypatch.setattr(desktop.time, "sleep", lambda _: path.write_text("43123"))
        assert desktop.acquire(lock) == 43123


def test_reopen_during_shutdown(tmp_path, monkeypatch):
    path = tmp_path / "servidor-simulado.lock"
    with path.open("a+") as lock:
        owner = path.open("a+")
        assert desktop.acquire(owner) is None
        monkeypatch.setattr(desktop.time, "sleep", lambda _: owner.close())
        assert desktop.acquire(lock) is None


def test_presence_waits_for_every_window():
    async def scenario():
        presence = Presence(grace=0, first=60)
        assert not presence.abandoned()
        first, second = presence.stream(), presence.stream()
        await anext(first)
        await anext(second)
        await first.aclose()
        assert not presence.abandoned()
        await second.aclose()
        await asyncio.sleep(0.01)
        assert presence.abandoned()

    asyncio.run(scenario())


def test_own_window_and_fallback(tmp_path, monkeypatch):
    popen, web = Mock(), Mock()
    monkeypatch.setattr(desktop.system, "WINDOWS", False)
    monkeypatch.setattr(desktop.system, "MAC", False)
    monkeypatch.setattr(desktop.subprocess, "Popen", popen)
    monkeypatch.setattr(desktop.webbrowser, "open", web)
    monkeypatch.setattr(desktop.shutil, "which", lambda name: "/bin/chromium" if name == "chromium" else None)
    desktop.open_window("http://127.0.0.1:1/", tmp_path)
    command = popen.call_args.args[0]
    assert command[:2] == ["/bin/chromium", "--app=http://127.0.0.1:1/"]
    assert f"--user-data-dir={tmp_path / 'ventana'}" in command
    web.assert_not_called()
    monkeypatch.setattr(desktop.shutil, "which", lambda name: None)
    desktop.open_window("http://127.0.0.1:1/", tmp_path)
    web.assert_called_once()


def test_browser_in_each_system(tmp_path, monkeypatch):
    edge = tmp_path / "Microsoft/Edge/Application/msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.touch()
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setattr(desktop.system, "WINDOWS", True)
    assert desktop.system.browser() == str(edge)


def test_desktop_entry(tmp_path):
    desktop.main(["--data", str(tmp_path / "datos"), "--desktop", str(tmp_path / "share/applications")])
    text = (tmp_path / "share/applications/impresion.desktop").read_text("utf-8")
    assert f"StartupWMClass={desktop.WINDOW_CLASS}" in text and "[Desktop Action fotos]" in text
    assert (tmp_path / "share/icons/hicolor/scalable/apps/impresion.svg").exists()
    assert not (tmp_path / "datos").exists()


def test_occupied_tcp_port(tmp_path, monkeypatch):
    """Comprobar la conexión real en entornos que permiten abrir sockets locales."""
    try:
        occupied = desktop.socket()
        occupied.bind(("127.0.0.1", 0))
    except PermissionError:
        pytest.skip("El entorno impide abrir un puerto local")
    with occupied:
        occupied.listen()
        preferred = occupied.getsockname()[1]
        connected = []

        async def connect(server):
            port = server.config.port
            assert port != preferred
            _, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), timeout=3)
            writer.close()
            await writer.wait_closed()
            connected.append(port)

        monkeypatch.setattr(desktop.DesktopServer, "main_loop", connect)
        desktop.main(["--simulate", "--data", str(tmp_path), "--no-browser", "--port", str(preferred)])
        assert len(connected) == 1
