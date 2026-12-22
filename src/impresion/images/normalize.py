"""Conservar el interior, prolongar solo el contorno exterior identificado."""

import io

from PIL import Image, ImageFilter, ImageOps, ImageStat

from proxies.images import add_bleed, effective_dpi, mm_to_px


def clean(source):
    im = ImageOps.exif_transpose(source).convert("RGBA")
    if min(im.size) < 12:
        raise ValueError("Imagen demasiado pequeña. Selecciona otra fuente.")
    # Los montajes Word llevan un filete #777 de dos píxeles en los cuatro lados.
    w, h = im.size
    word = all(
        im.crop(box).getcolors(1) == [(count, (119, 119, 119, 255))]
        for box, count in [
            ((0, 0, w, 2), w * 2),
            ((0, h - 2, w, h), w * 2),
            ((0, 0, 2, h), h * 2),
            ((w - 2, 0, w, h), h * 2),
        ]
    )
    if word:
        im = im.crop((2, 2, w - 2, h - 2))
    alpha = im.getchannel("A")
    box = alpha.getbbox()
    if not box:
        raise ValueError("La imagen es transparente. Sustitúyela.")
    im = im.crop(box)
    w, h = im.size
    if min(w, h) < 12:
        raise ValueError("Área opaca insuficiente para imprimir.")
    r = max(4, round(min(w, h) * 0.075))
    # En los escaneos de planos hay un halo blanco opaco detrás de la máscara.
    # Detectarlo en las cuatro diagonales antes de extender el borde de color.
    halo = False
    if im.getchannel("A").getextrema()[0] < 255:

        def rim(x, y, sx, sy):
            for i in range(r):
                rgba = im.getpixel((x + i * sx, y + i * sy))
                if rgba[3] > 160:
                    return min(rgba[:3]) > 210
            return False

        halo = (
            sum(rim(*corner) for corner in [(0, 0, 1, 1), (w - 1, 0, -1, 1), (0, h - 1, 1, -1), (w - 1, h - 1, -1, -1)])
            >= 3
        )
        if halo:
            pad = max(1, round(0.003 * min(w, h)))
            im = im.crop((pad, pad, w - pad, h - pad))
            w, h = im.size
    pixels = im.load()
    review = False
    for x0, y0, sx, sy in [(0, 0, 1, 1), (w - 1, 0, -1, 1), (0, h - 1, 1, -1), (w - 1, h - 1, -1, -1)]:

        def point(i, j, x0=x0, y0=y0, sx=sx, sy=sy):
            return x0 + i * sx, y0 + j * sy

        # Solo píxeles conectados a la esquina. El fondo de Word puede ser blanco
        # con artefactos JPEG. No deducir transparencia del negro de una ilustración.
        white = word and min(pixels[x0, y0][:3]) > 175
        outside = set()
        todo = [(0, 0)]
        while todo:
            i, j = todo.pop()
            if (i, j) in outside or min(i, j) < 0 or max(i, j) >= r:
                continue
            color = pixels[point(i, j)]
            if color[3] == 255 and not (
                (white and min(color[:3]) > 150)
                or (halo and min(color[:3]) > 142 and max(color[:3]) - min(color[:3]) < 32)
            ):
                continue
            outside.add((i, j))
            todo.extend([(i + 1, j), (i, j + 1), (i - 1, j), (i, j - 1)])
        if white and any(max(i, j) == r - 1 for i, j in outside):
            review = True
            continue
        for i, j in outside:
            a, b = i, j
            while (a, b) in outside:
                a += 1
                b += 1
            # Evitar el halo de antialiasing del PNG y la compresión del montaje.
            shift = 4 if halo else 1
            color = pixels[point(a + shift, b + shift)]
            pixels[point(i, j)] = (*color[:3], 255)
    if im.getchannel("A").getextrema()[0] < 255:
        review = True
    bg = Image.new("RGB", im.size, "white")
    bg.paste(im, mask=im.getchannel("A"))
    return bg, review


def crop_bleed(im, w, h):
    """Quitar el octavo de pulgada que traen por lado los archivos para imprenta (MPC)."""
    if (im.width > im.height) != (w > h):
        w, h = h, w
    x, y = (round(side * 3.175 / (size + 6.35)) for side, size in ((im.width, w), (im.height, h)))
    return im.crop((x, y, im.width - x, im.height - y))


def border(im):
    """Color más repetido del contorno, para completar una carta sin que se note el añadido."""
    small = im.resize((32, 32), Image.Resampling.BOX)
    edge = [small.getpixel((x, y)) for x in range(32) for y in range(32) if x in (0, 31) or y in (0, 31)]
    return tuple(sorted(channel)[len(channel) // 2] for channel in zip(*edge, strict=True))


def prepare(path, w, h, bleed, rotate, dpi=720, fit="fill", trim=False):
    with Image.open(path) as original:
        im, review = clean(original)
    if trim:
        im = crop_bleed(im, w, h)
    if (im.width > im.height) != (w > h):
        im = im.transpose(Image.Transpose.ROTATE_90)
    effective = effective_dpi(*im.size, w, h)
    mismatch = abs(im.width * h / (im.height * w) - 1)
    sample = im.convert("L")
    sample.thumbnail((750, 1050))
    delta = sample.filter(ImageFilter.FIND_EDGES).crop((2, 2, sample.width - 2, sample.height - 2))
    detail = ImageStat.Stat(delta).mean[0]
    # Recorte centrado proporcional en el original; una sola interpolación final.
    target = (round(w * effective / 25.4), round(h * effective / 25.4))
    if fit == "whole":
        im = ImageOps.pad(im, target, method=Image.Resampling.LANCZOS, color=border(im))
        mismatch = 0
    else:
        im = ImageOps.fit(im, target, method=Image.Resampling.LANCZOS)
    im = add_bleed(im, mm_to_px(bleed, effective))
    im = im.resize((mm_to_px(w + 2 * bleed, dpi), mm_to_px(h + 2 * bleed, dpi)), Image.Resampling.LANCZOS)
    if rotate:
        im = im.transpose(Image.Transpose.ROTATE_90)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95, subsampling=0, dpi=(dpi, dpi))
    return buf.getvalue(), dict(
        dpi=round(effective),
        detail=round(detail, 2),
        review=review or mismatch > 0.035,
        corners=[im.getpixel((x, y)) for x in (0, im.width - 1) for y in (0, im.height - 1)],
    )
