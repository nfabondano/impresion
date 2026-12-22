"""Impresión directa por CUPS (`lp`), sin diálogo del navegador.

Perfiles de papel globales (uno por combinación papel+bandeja) en `$XDG_CONFIG_HOME/proxies/printer.json`:
el offset del dorso se calibra una vez por perfil, no por proyecto.

`plan_print` es puro: decide los trabajos (`PrintStep`) según el perfil y si el PDF lleva dorsos.
`submit` es la única función que llama a `lp`.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .layout import DUPLEX_KEYWORD
from .presets import parse_page
from .store import atomic_write

Duplex = Literal["auto", "manual", "none"]
PrintQuality = Literal["draft", "normal", "high"]
PageSet = Literal["all", "odd", "even"]

_IPP_QUALITY = {"draft": 3, "normal": 4, "high": 5}
_CUPS_MEDIA = {"carta": "Letter", "a4": "A4", "a3": "A3", "oficio": "Legal"}
_REQUEST_ID = re.compile(r"request id is (\S+)")


class PrintError(RuntimeError):
    """`lp`/`lpstat` no disponible o CUPS rechazó el trabajo."""


class PaperProfile(BaseModel):
    label: str
    printer: str | None = None  # None → destino por defecto de CUPS
    page: str = "carta"
    duplex: Duplex = "manual"
    quality: PrintQuality = "high"
    # Palabras clave IPP (media-type, media-source). None → lo que decida el driver.
    # Los valores válidos de cada impresora: `lpoptions -p <impresora> -l`.
    media_type: str | None = None
    media_source: str | None = None
    offset_back_mm: tuple[float, float] = (0.0, 0.0)  # mismo valor que `layout --offset-back`
    reverse_backs: bool = False  # dúplex manual: invertir el orden de los dorsos al reinsertar
    calibrated_on: date | None = None  # día en que se guardó el offset medido; None → nunca calibrado
    # Resolución del raster de la cola (HWResolution del PPD): `layout --profile` remuestrea a esto.
    resample_dpi: int = Field(default=360, ge=0, le=1440)

    @field_validator("page")
    @classmethod
    def _page_known(cls, v: str) -> str:
        parse_page(v)
        return v


def default_profiles() -> dict[str, PaperProfile]:
    return {
        "bond": PaperProfile(
            label="Papel normal 75 g, bandeja frontal, dúplex automático",
            page="carta",
            duplex="auto",
            quality="high",
            media_type="stationery",
        ),
        "mate220": PaperProfile(
            label="Foto mate doble cara 220 g, alimentador posterior, dúplex manual",
            page="a4",
            duplex="manual",
            quality="high",
            media_type="photographic-matte",
        ),
    }


class PrinterConfig(BaseModel):
    default_profile: str = "bond"
    profiles: dict[str, PaperProfile] = Field(default_factory=default_profiles)

    def profile(self, name: str | None) -> tuple[str, PaperProfile]:
        key = name or self.default_profile
        try:
            return key, self.profiles[key]
        except KeyError:
            raise ValueError(f"perfil desconocido {key!r}; hay: {', '.join(self.profiles)}") from None


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "proxies" / "printer.json"


def load_config(path: Path | None = None) -> PrinterConfig:
    path = path or config_path()
    try:
        cfg = PrinterConfig.model_validate_json(path.read_bytes())
        bond = cfg.profiles.get("bond")
        if bond and bond.printer == "L8180/bond":
            bond.page = "carta"
        return cfg
    except FileNotFoundError:
        return PrinterConfig()


def save_config(config: PrinterConfig, path: Path | None = None) -> Path:
    path = path or config_path()
    atomic_write(path, config.model_dump_json(indent=2).encode())
    return path


# ---------------------------------------------------------------- plan


def has_back_pages(pdf: Path) -> bool:
    """True si el PDF alterna FRENTE/DORSO (lo marca layout en /Keywords)."""
    return DUPLEX_KEYWORD.encode() in pdf.read_bytes()


def cups_media(page: str) -> str:
    if page in _CUPS_MEDIA:
        return _CUPS_MEDIA[page]
    size = parse_page(page)
    return f"Custom.{size.width_mm:g}x{size.height_mm:g}mm"


@dataclass(frozen=True)
class PrintStep:
    label: str  # lo que ve el usuario antes de enviar este trabajo
    args: list[str]  # argv completo de `lp`


def lp_args(pdf: Path, profile: PaperProfile, pages: PageSet = "all", *, duplex: bool = False) -> list[str]:
    args = ["lp"]
    if profile.printer:
        args += ["-d", profile.printer]
    opts = [
        f"media={cups_media(profile.page)}",
        "print-scaling=none",  # 100 %: nunca ajustar a página
        f"print-quality={_IPP_QUALITY[profile.quality]}",
        f"sides={'two-sided-long-edge' if duplex else 'one-sided'}",
    ]
    if profile.media_type:
        opts.append(f"media-type={profile.media_type}")
    if profile.media_source:
        opts.append(f"media-source={profile.media_source}")
    if pages != "all":
        opts.append(f"page-set={pages}")
    if pages == "even" and profile.reverse_backs:
        opts.append("outputorder=reverse")
    for o in opts:
        args += ["-o", o]
    args += ["-t", pdf.name, "--", str(pdf)]
    return args


def plan_print(pdf: Path, profile: PaperProfile, *, backs: bool | None = None) -> list[PrintStep]:
    """Trabajos a enviar, en orden. `backs=None` → se detecta en el PDF."""
    if backs is None:
        backs = has_back_pages(pdf)
    if not backs:
        return [PrintStep("Imprimir (una cara)", lp_args(pdf, profile))]
    if profile.duplex == "auto":
        return [PrintStep("Imprimir a doble cara (automático)", lp_args(pdf, profile, duplex=True))]
    if profile.duplex == "none":
        return [PrintStep("Imprimir frentes y dorsos en hojas separadas", lp_args(pdf, profile))]
    return [
        PrintStep("1. Frentes (páginas impares)", lp_args(pdf, profile, "odd")),
        PrintStep(
            "2. Dorsos (pares): reinserta el bloque impreso sin girarlo sobre su eje corto",
            lp_args(pdf, profile, "even"),
        ),
    ]


# ---------------------------------------------------------------- CUPS


def _run(argv: list[str]) -> str:
    try:
        res = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False)
    except FileNotFoundError as e:
        raise PrintError(f"no está instalado {argv[0]!r} (paquete cups-client)") from e
    except subprocess.TimeoutExpired as e:
        raise PrintError(f"{argv[0]} no respondió en 30 s") from e
    if res.returncode != 0:
        raise PrintError((res.stderr or res.stdout).strip() or f"{argv[0]} salió con código {res.returncode}")
    return res.stdout


def submit(step: PrintStep) -> str:
    """Envía el trabajo; devuelve el id de CUPS (p. ej. `L8180-12`)."""
    out = _run(step.args)
    m = _REQUEST_ID.search(out)
    return m.group(1) if m else out.strip()


def list_printers() -> tuple[list[str], str | None]:
    """(destinos CUPS, destino por defecto). Sin impresoras → ([], None)."""
    try:
        names = _run(["lpstat", "-e"]).split()
    except PrintError as e:
        if "No destinations" in str(e):
            return [], None
        raise
    try:
        default = _run(["lpstat", "-d"])
    except PrintError:
        default = ""
    m = re.search(r"destination:\s*(\S+)", default)
    return names, m.group(1) if m else None
