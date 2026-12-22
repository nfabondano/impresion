"""Mensajes IPP y hojas PWG Raster en bytes. Sin red ni programas externos (RFC 8010 y PWG 5102.4)."""

import struct
from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from PIL import Image

from impresion.domain.profiles import Profile
from impresion.importers.grid import PDFIUM

PRINT, VALIDATE, JOB, JOBS, PRINTER = 0x02, 0x04, 0x09, 0x0A, 0x0B
OPERATION, JOB_GROUP, END = 0x01, 0x02, 0x03
INTEGER, BOOLEAN, ENUM, BEGIN, FINISH = 0x21, 0x22, 0x23, 0x34, 0x37
NAME, KEYWORD, URI, CHARSET, LANGUAGE, MIME, MEMBER = 0x42, 0x44, 0x45, 0x47, 0x48, 0x49, 0x4A
Attribute = tuple[int, str, Any]  # etiqueta, nombre, valor o lista de valores
DPI = 360
PAGES = {"A4": "iso_a4_210x297mm", "Letter": "na_letter_8.5x11in", "Legal": "na_legal_8.5x14in"}


def _value(tag: int, value: Any) -> bytes:
    if tag in (INTEGER, ENUM):
        return struct.pack(">i", value)
    if tag == BOOLEAN:
        return bytes([bool(value)])
    return str(value).encode()


def _attribute(tag: int, name: str, value: Any) -> bytes:
    out = b""
    for item in value if isinstance(value, list) else [value]:
        label = name.encode()
        name = ""  # los valores siguientes de una lista van sin nombre
        if tag == BEGIN:
            out += struct.pack(">BH", tag, len(label)) + label + b"\0\0"
            for kind, member, content in item:
                key = member.encode()
                out += struct.pack(">BHH", MEMBER, 0, len(key)) + key + _attribute(kind, "", content)
            out += struct.pack(">BHH", FINISH, 0, 0)
        else:
            data = _value(tag, item)
            out += struct.pack(">BH", tag, len(label)) + label + struct.pack(">H", len(data)) + data
    return out


def encode(operation: int, uri: str, extra: list[Attribute], job: list[Attribute] | None = None) -> bytes:
    head: list[Attribute] = [
        (CHARSET, "attributes-charset", "utf-8"),
        (LANGUAGE, "attributes-natural-language", "en"),
        (URI, "printer-uri", uri),
        *extra,
    ]
    out = struct.pack(">BBHiB", 2, 0, operation, 1, OPERATION) + b"".join(_attribute(*a) for a in head)
    if job:
        out += bytes([JOB_GROUP]) + b"".join(_attribute(*a) for a in job)
    return out + bytes([END])


def _read(tag: int, data: bytes) -> Any:
    if tag in (INTEGER, ENUM):
        return struct.unpack(">i", data)[0]
    if tag == BOOLEAN:
        return bool(data[0])
    if 0x10 <= tag < 0x20:
        return None  # sin valor o desconocido
    if tag >= 0x40:
        return data.decode("utf-8", "replace")
    return data


def decode(data: bytes) -> tuple[int, list[dict[str, Any]]]:
    """(estado, grupos). Cada grupo es un diccionario; las colecciones son diccionarios anidados."""
    try:
        return _decode(data)
    except (struct.error, IndexError) as exc:
        raise ValueError("La impresora respondió algo que no se entiende.") from exc


def _decode(data: bytes) -> tuple[int, list[dict[str, Any]]]:
    status = struct.unpack_from(">H", data, 2)[0]
    at = 8
    groups: list[dict[str, Any]] = []
    name = ""

    def field() -> bytes:
        nonlocal at
        size = struct.unpack_from(">H", data, at)[0]
        at += 2 + size
        if at > len(data):
            raise IndexError
        return data[at - size : at]

    def collection() -> dict[str, Any]:
        nonlocal at
        out: dict[str, Any] = {}
        member = ""
        while True:
            tag = data[at]
            at += 1
            field()
            content = field()
            if tag == FINISH:
                return out
            if tag == MEMBER:
                member = content.decode()
                continue
            _store(out, member, collection() if tag == BEGIN else _read(tag, content))

    while data[at] != END:
        tag = data[at]
        at += 1
        if tag < 0x10:
            groups.append({})
            continue
        name = field().decode() or name
        content = field()
        _store(groups[-1], name, collection() if tag == BEGIN else _read(tag, content))
    return status, groups


def _store(target: dict[str, Any], name: str, value: Any) -> None:
    if name not in target:
        target[name] = value
    elif isinstance(target[name], list):
        target[name].append(value)
    else:
        target[name] = [target[name], value]


# ------------------------------------------------------------------ hoja


def pages(data: bytes, profile: Profile) -> list[Image.Image]:
    """Páginas del mismo PDF de la vista previa, a tamaño real en la resolución de la impresora."""
    size = (round(profile.width * DPI / 25.4), round(profile.height * DPI / 25.4))
    out = []
    with PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            for page in pdf:
                points = page.get_size()
                if any(
                    abs(a - b * 72 / 25.4) > 1.5 for a, b in zip(points, (profile.width, profile.height), strict=True)
                ):
                    raise ValueError("La hoja no tiene el tamaño del papel. Actualiza la vista previa.")
                im = page.render(scale=DPI / 72).to_pil().convert("RGB" if profile.color else "L")
                sheet = Image.new(im.mode, size, "white")
                sheet.paste(im)
                out.append(sheet)
        finally:
            pdf.close()
    return out


def _lines(im: Image.Image) -> bytes:
    """Compresión PWG: líneas repetidas y tramos de hasta 128 píxeles iguales o literales."""
    depth = len(im.getbands())
    raw, stride, span = im.tobytes(), im.width * depth, 128 * depth
    out = bytearray()
    row = 0
    while row < im.height:
        line = raw[row * stride : (row + 1) * stride]
        again = 1
        while again < 256 and raw[(row + again) * stride : (row + again + 1) * stride] == line:
            again += 1
        out.append(again - 1)
        for start in range(0, stride, span):
            block = line[start : start + span]
            count = len(block) // depth
            if block == block[:depth] * count:
                out.append(count - 1)
                out += block[:depth]
            else:
                out.append(257 - count)
                out += block
        row += again
    return bytes(out)


def raster(sheets: list[Image.Image], profile: Profile, media: str, turn: bool = True) -> bytes:
    """Documento PWG Raster. Con dos caras, el dorso va girado como pide la L8180 (`sheet-back: rotated`)."""
    out = bytearray(b"RaS2")
    for n, im in enumerate(sheets):
        back = profile.duplex and turn and n % 2 == 1
        if back:
            im = im.transpose(Image.Transpose.ROTATE_180)
        depth = len(im.getbands())
        head = bytearray(1796)

        def text(at: int, value: str, target: bytearray = head) -> None:
            target[at : at + len(value)] = value.encode()

        def number(at: int, *values: int, target: bytearray = head) -> None:
            struct.pack_into(f">{len(values)}i", target, at, *values)

        text(0, "PwgRaster")
        text(128, media)
        number(272, int(profile.duplex))
        number(276, DPI, DPI)
        number(340, 1)
        number(352, round(profile.width * 72 / 25.4), round(profile.height * 72 / 25.4))
        number(372, im.width, im.height)
        number(384, 8, 8 * depth, im.width * depth, 0, 19 if depth == 3 else 18)
        number(420, depth)
        number(452, len(sheets), -1 if back else 1, -1 if back else 1)
        number(452 + 7 * 4, 0xFFFFFF, 5 if media != "stationery" else 4)
        text(1732, PAGES[profile.page])
        out += head + _lines(im)
    return bytes(out)
