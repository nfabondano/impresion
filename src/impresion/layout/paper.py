"""Documentos efímeros, fotografías y control dimensional."""

import io
from datetime import date

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter, Transformation

from impresion.domain.profiles import BOND, MAGIC
from impresion.domain.studio import calibration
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


def documents(db, files, duplex=False, real=False, color=False):
    profile = BOND.model_copy(update={"duplex": duplex, "color": color})
    correction = calibration(db, profile)
    warnings = []

    def outputs():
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
                letter = abs(w - profile.width) < 0.1 and abs(h - profile.height) < 0.1
                k = 1 if real or letter else min(1, (profile.width - 8) / w, (profile.height - 8) / h)
                x, y = (profile.width - w * k) / 2, (profile.height - h * k) / 2
                if k != 1:
                    warnings.append(f"Archivo {index}, página {n} · ajustada al {100 * k:.1f} %")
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

    return db.snapshot(profile, "Documentos", outputs(), warnings, private=True)


def output(writer):
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def photos(db, files, mode, w, h, copies):
    correction = calibration(db, MAGIC)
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
            if not 5 <= width <= 200 or not 5 <= height <= 287:
                raise ValueError("La foto no cabe en A4. Elige Ajustar.")
            cols, rows = int(202 // (width + 2)), int(289 // (height + 2))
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
                pdf = pdf_page(MAGIC)
                count = min(capacity, copies - first)
                for i in range(count):
                    x = (210 - min(count, cols) * (width + 2) + 2) / 2 + (i % cols) * (width + 2) + (width - a) / 2
                    y = (
                        (297 - ((count + cols - 1) // cols) * (height + 2) + 2) / 2
                        + (i // cols) * (height + 2)
                        + (height - b) / 2
                    )
                    left, top, pw, ph = correction.transform(MAGIC, x, y, a, b)
                    if min(left, top, 210 - left - pw, 297 - top - ph) < 3:
                        raise ValueError("Revisa la calibración de foto.")
                    pdf.image(im, left, top, pw, ph)
                areas.append(count * a * b)
                yield bytes(pdf.output()), []

    snap = db.snapshot(MAGIC, "Fotografías", outputs(), warnings, photo=True)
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
