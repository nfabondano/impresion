"""Documentos efímeros, fotografías y control dimensional."""

import io
from datetime import date

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter, Transformation

from impresion.domain.profiles import SIZES, Setup
from impresion.domain.studio import calibration, paired
from impresion.layout.cards import pdf_page

PT = 72 / 25.4


def recent(downloads):
    items = []
    if downloads.is_dir():
        for f in downloads.iterdir():
            if f.suffix.lower() != ".pdf" or f.is_symlink() or not f.is_file():
                continue
            stamp = f.stat().st_mtime
            if date.fromtimestamp(stamp) != date.today():
                continue
            try:
                with f.open("rb") as handle:
                    pdf = PdfReader(handle)
                    box = pdf.pages[0].mediabox
                    items.append(
                        dict(
                            name=f.name,
                            pages=len(pdf.pages),
                            width=round(float(box.width) / PT),
                            height=round(float(box.height) / PT),
                            stamp=stamp,
                        )
                    )
            except Exception:
                continue
    return sorted(items, key=lambda x: x["stamp"])


def documents(db, files, chosen: Setup, real=False, side=None):
    """PDF en el papel elegido. Si la impresora no voltea sola salen dos versiones: `other` son los dorsos."""
    profile = chosen.profile()
    duplex = profile.duplex
    manual = chosen.manual
    if manual and not side:
        front = documents(db, files, chosen, real, "front")
        if front["total"] < 2:
            return front
        return paired(db, front, documents(db, files, chosen, real, "back"))
    name = SIZES[chosen.page][0]
    count = 0
    total = sum(len(PdfReader(io.BytesIO(data)).pages) for data in files) if manual else 0
    correction = calibration(db, profile)
    warnings = []

    def outputs():
        nonlocal count
        writer = PdfWriter()
        for index, data in enumerate(files, 1):
            pdf = PdfReader(io.BytesIO(data))
            if pdf.is_encrypted:
                raise ValueError("Desbloquea el PDF antes de importarlo.")
            for n, page in enumerate(pdf.pages, 1):
                if page.rotation:
                    page.transfer_rotation_to_content()
                box = page.cropbox
                w, h = float(box.width) / PT, float(box.height) / PT
                if min(w, h) <= 0:
                    raise ValueError("Página con dimensiones inválidas.")
                count += 1
                if manual and (count % 2 == 1) != (side == "front"):
                    continue
                same = abs(w - profile.width) < 0.1 and abs(h - profile.height) < 0.1
                k = 1 if real or same else min(1, (profile.width - 8) / w, (profile.height - 8) / h)
                x, y = (profile.width - w * k) / 2, (profile.height - h * k) / 2
                if k != 1:
                    warnings.append(f"Archivo {index}, página {n} · ajustada a {name} al {100 * k:.1f} %")
                elif min(x, y) < 3:
                    warnings.append(f"Archivo {index}, página {n} · comprueba los bordes al 100 %.")
                if not duplex or len(writer.pages) == 1:
                    x, y, nw, _ = correction.transform(profile, x, y, w * k, h * k)
                    k = nw / w
                target = writer.add_blank_page(profile.width * PT, profile.height * PT)
                transform = (
                    Transformation()
                    .translate(-float(box.left), -float(box.bottom))
                    .scale(k)
                    .translate(x * PT, (profile.height - y - h * k) * PT)
                )
                target.merge_transformed_page(page, transform)
                if len(writer.pages) == 1 + int(duplex):
                    yield output(writer), []
                    writer = PdfWriter()
        if writer.pages:
            yield output(writer), []
        if side == "back" and count % 2:
            # La última hoja no tiene dorso: se imprime en blanco para conservar el orden de la pila.
            writer = PdfWriter()
            writer.add_blank_page(profile.width * PT, profile.height * PT)
            yield output(writer), []

    title = "Documentos" + (" · Dorsos" if side == "back" else "")
    return db.snapshot(profile, title, outputs(), warnings, private=True, side=side, total=total)


def output(writer):
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def photos(db, files, mode, w, h, copies, chosen: Setup):
    profile = chosen.model_copy(update={"sides": "one"}).profile()
    page_w, page_h = profile.width, profile.height
    correction = calibration(db, profile)
    areas = []
    warnings = []

    def outputs():
        for data in files:
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
            width, height = w, h
            if mode == "real":
                dpi = im.info.get("dpi", (300, 300))
                width, height = im.width * 25.4 / dpi[0], im.height * 25.4 / dpi[1]
                if "dpi" not in im.info:
                    warnings.append("Sin resolución registrada. Se asumen 300 ppp.")
            if not 5 <= width <= page_w - 9.9 or not 5 <= height <= page_h - 9.9:
                raise ValueError("La foto no cabe en el papel. Elige otro tamaño.")
            cols, rows = int((page_w - 8) // (width + 2)), int((page_h - 8) // (height + 2))
            if mode == "crop":
                im = ImageOps.fit(
                    im,
                    (
                        round(width * min(im.width / width, im.height / height)),
                        round(height * min(im.width / width, im.height / height)),
                    ),
                )
            k = min(width / im.width, height / im.height)
            a, b = im.width * k, im.height * k
            capacity = cols * rows
            for first in range(0, copies, capacity):
                pdf = pdf_page(profile)
                count = min(capacity, copies - first)
                for i in range(count):
                    x = (page_w - min(count, cols) * (width + 2) + 2) / 2 + (i % cols) * (width + 2) + (width - a) / 2
                    y = (
                        (page_h - ((count + cols - 1) // cols) * (height + 2) + 2) / 2
                        + (i // cols) * (height + 2)
                        + (height - b) / 2
                    )
                    left, top, pw, ph = correction.transform(profile, x, y, a, b)
                    if min(left, top, page_w - left - pw, page_h - top - ph) < 3:
                        raise ValueError("Revisa la calibración de foto.")
                    pdf.image(im, left, top, pw, ph)
                areas.append(count * a * b)
                yield bytes(pdf.output()), []

    snap = db.snapshot(profile, "Fotografías", outputs(), warnings, photo=True)
    for sheet, area in zip(snap["sheets"], areas, strict=True):
        sheet["area"] = area
    return db.save("snapshot", snap["id"], snap)


def ruler(profile, correction):
    pdf = pdf_page(profile)
    for face in range(1 + int(profile.duplex)):
        if face:
            pdf.add_page()
        pdf.set_font("Helvetica", size=11)
        pdf.text(20, 20, "Control de escala   /   100 mm   /   tolerancia +/- 0,5 mm")
        x, y, length, _ = (
            correction.transform(profile, 40, 50, 100, 100) if face or not profile.duplex else (40, 50, 100, 100)
        )
        pdf.set_line_width(0.15)
        pdf.line(x, y, x + length, y)
        for i in range(101):
            p = x + i * length / 100
            pdf.line(p, y, p, y - (5 if i % 10 == 0 else 2))
            if i % 10 == 0:
                pdf.text(p - 2, y + 7, str(i))
        for u in (40, profile.width - 40):
            for v in (90, profile.height - 40):
                a, b, *_ = correction.transform(profile, u, v, 0, 0) if face or not profile.duplex else (u, v)
                pdf.line(a - 8, b, a + 8, b)
                pdf.line(a, b - 8, a, b + 8)
    return bytes(pdf.output())
