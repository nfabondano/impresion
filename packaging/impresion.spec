# Ejecutable para el sistema en que se compila. Uso: pyinstaller packaging/impresion.spec
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

here = Path(SPECPATH)
version = next(x for x in (here.parent / "pyproject.toml").read_text("utf-8").splitlines() if x.startswith("version"))
version = version.split('"')[1]
a = Analysis(
    [str(here / "abrir.py")],
    pathex=[str(here.parent / "src")],
    datas=collect_data_files("impresion") + collect_data_files("proxies"),
    hiddenimports=collect_submodules("impresion") + collect_submodules("uvicorn"),
    excludes=["tkinter", "pytest"],
)
exe = EXE(
    PYZ(a.pure),
    a.scripts,
    exclude_binaries=True,
    name="Impresion" if sys.platform == "win32" else "impresion",
    console=sys.platform.startswith("linux"),
    icon=str(here / "icon.png") if sys.platform in ("win32", "darwin") else None,
)
folder = COLLECT(exe, a.binaries, a.datas, name="impresion")
if sys.platform == "darwin":
    app = BUNDLE(
        folder,
        name="Impresion.app",
        icon=str(here / "icon.png"),
        bundle_identifier="io.github.nfabondano.impresion",
        version=version,
        info_plist={
            "CFBundleDisplayName": "Impresión",
            "NSLocalNetworkUsageDescription": "Buscar la impresora en tu red e imprimir en ella.",
            "NSHighResolutionCapable": True,
        },
    )
