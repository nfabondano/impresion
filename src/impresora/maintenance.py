"""Hoja de mantenimiento: parches pequeños de cada tinta para que no se sequen los inyectores.

PDF escrito a mano (sin dependencias): parches CMYK sólidos, rampas de gris y RGB, ~3 % de la hoja.
Con papel normal el driver usa el negro pigmento (BK); el negro foto (PB) solo entra con tipos de papel
fotográfico, así que esta hoja no lo ejercita.
"""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path

from .config import Page

MM = 72 / 25.4
PAGE_MM: dict[Page, tuple[float, float]] = {"letter": (215.9, 279.4), "a4": (210.0, 297.0)}
CUPS_MEDIA: dict[Page, str] = {"letter": "Letter", "a4": "A4"}
PATCH_MM = 14.0
GAP_MM = 3.0

# (etiqueta, operador de color PDF)
PATCHES: list[tuple[str, str]] = [
    ("C", "1 0 0 0 k"),
    ("M", "0 1 0 0 k"),
    ("Y", "0 0 1 0 k"),
    ("K", "0 0 0 1 k"),
    ("R", "1 0 0 rg"),
    ("G", "0 1 0 rg"),
    ("B", "0 0 1 rg"),
    ("CMY", "1 1 1 0 k"),
]
RAMP_STEPS = 8


def _text(x: float, y: float, size: float, s: str) -> str:
    esc = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 {size:g} Tf {x:.2f} {y:.2f} Td ({esc}) Tj ET"


def content_stream(page: Page, when: datetime) -> str:
    w, h = PAGE_MM[page]
    x0, top = 15.0, h - 20.0
    ops = ["0 g", _text(x0 * MM, top * MM, 10, f"Hoja de mantenimiento - {when:%Y-%m-%d %H:%M}")]
    y = top - 6 - PATCH_MM
    for i, (label, color) in enumerate(PATCHES):
        x = x0 + i * (PATCH_MM + GAP_MM)
        ops += [color, f"{x * MM:.2f} {y * MM:.2f} {PATCH_MM * MM:.2f} {PATCH_MM * MM:.2f} re f"]
        ops += ["0 g", _text(x * MM, (y - 4) * MM, 7, label)]
    ramps = [("gris", "{v:.3f} g"), ("cian", "{v:.3f} 0 0 0 k"), ("magenta", "0 {v:.3f} 0 0 k")]
    step_w = (w - 2 * x0 - 20) / RAMP_STEPS
    y -= 12
    for name, fmt in ramps:
        y -= 7
        ops += ["0 g", _text(x0 * MM, (y + 1.5) * MM, 7, name)]
        for s in range(RAMP_STEPS):
            v = (s + 1) / RAMP_STEPS
            level = 1 - v if name == "gris" else v
            x = x0 + 20 + s * step_w
            ops += [fmt.format(v=level), f"{x * MM:.2f} {y * MM:.2f} {step_w * MM:.2f} {5 * MM:.2f} re f"]
    return "\n".join(ops)


def build_pdf(page: Page, when: datetime) -> bytes:
    w, h = PAGE_MM[page]
    stream = content_stream(page, when).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w * MM:.2f} {h * MM:.2f}] "
            "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ).encode(),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def lp_args(pdf: Path, printer: str, page: Page) -> list[str]:
    return [
        "lp",
        "-d",
        printer,
        "-o",
        f"media={CUPS_MEDIA[page]}",
        "-o",
        "print-quality=4",
        "-o",
        "InputSlot=Cassette2",
        "-o",
        "MediaType=PLAIN_NORMAL",
        "-o",
        "Ink=COLOR",
        "-o",
        "sides=one-sided",
        "-o",
        "print-scaling=none",
        "-t",
        "impresora-mantenimiento",
        "--",
        str(pdf),
    ]


def submit(args: list[str]) -> str:
    try:
        res = subprocess.run(args, capture_output=True, text=True, timeout=30, check=False)
    except FileNotFoundError as e:
        raise RuntimeError("no está instalado lp (paquete cups-client)") from e
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout).strip() or f"lp salió con código {res.returncode}")
    return res.stdout.strip()
