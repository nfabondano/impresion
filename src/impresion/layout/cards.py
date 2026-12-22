"""Cada hoja lleva casillas explícitas, también las vacías. Coordenadas en mm desde arriba."""

import io
from collections import Counter, defaultdict
from contextlib import nullcontext
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from fpdf import FPDF

from impresion.domain.profiles import Correction, Profile
from impresion.images.normalize import prepare
from proxies.layout import best_grid, mixed_layout
from proxies.mixing import optimize_mix
from proxies.presets import PageSize, parse_card
from proxies.store import ImageStore


def slots_for(grid, items, card, bleed, profile, correction):
    result = []
    for i in range(grid.count):
        x, y = grid.cell_origin(i)
        x, y, w, h = correction.transform(profile, x, y, grid.cell_w - grid.gap, grid.cell_h - grid.gap)
        if min(x, y, profile.width - x - w, profile.height - y - h) < 3.25:
            raise ValueError("La calibración deja tinta fuera del margen. Reduce el desplazamiento.")
        result.append(
            dict(
                x=x, y=y, w=w, h=h, rotate=grid.rotated, card=card, bleed=bleed, **(items[i] if i < len(items) else {})
            )
        )
    return result


def plan(project, profile, correction, only_back=None, paper="glossy", two=False):
    groups = defaultdict(list)
    backs = []
    warnings = []
    styles = set()
    settings = project.settings
    bleed = settings.bleed_mm if settings.bleed_mm is not None else 0.5
    gap = settings.plain_gap_mm if paper == "plain" else settings.gap_mm
    items = project.items
    if len({i.id for i in items}) != len(items):
        raise ValueError("Identificadores repetidos")
    if not only_back:
        items = [i for i in items if i.paper == paper]
    if not items or sum(i.qty for i in items) > 2000:
        raise ValueError("Prepara entre 1 y 2000 piezas.")
    for item in items:
        card = "oversized" if item.oversized else item.card
        face = dict(name=item.name, sha=item.front.sha256, id=item.id, face="Frente")
        # Solo se anotan si cambian algo: una hoja sin ajustes conserva su huella y su PDF guardado.
        face |= {"fit": item.fit} if item.fit != "fill" else {}
        face |= {"trim": True} if item.trim else {}
        if only_back:
            if item.id == only_back and item.back:
                groups[card].append(dict(face, sha=item.back.sha256, face="Dorso"))
            continue
        if two and (behind := item.back.sha256 if item.back else common_back(settings)):
            face["back"] = behind
        groups[card].extend(face.copy() for _ in range(item.qty))
        if item.back and not two:
            backs.extend((card, dict(face, sha=item.back.sha256, face="Dorso")) for _ in range(item.qty))
        if item.source.get("image_status") in ("lowres", "placeholder", "missing"):
            warnings.append(f"{item.name} · {item.source['image_status']}")
        styles.add(item.source.get("style", "normal"))
    if not groups:
        raise ValueError("Esta carta no tiene dorso.")
    if backs:
        warnings.append(f"{len(backs)} dorso(s) vinculado(s) · una sola cara por hoja")
        explicit_backs = {i.id for i in items if i.back_target}
        for card, back in backs:
            if settings.back_mode == "separate" or back["id"] in explicit_backs:
                groups[card].append(back)
    if len(styles) > 1:
        warnings.append("Se combinan marcos tradicionales y artes especiales.")
    duplicates = sum(n - 1 for n in Counter(i.front.sha256 for i in items).values() if n > 1)
    if duplicates:
        warnings.append(f"{duplicates} imágenes repetidas. Verifica las cantidades.")
    page = PageSize("hoja", profile.width, profile.height, 5)
    grids = {}
    for card in groups:
        size = parse_card(card)
        if min(size.width_mm, size.height_mm) < 10:
            raise ValueError("Tamaño mínimo de pieza de 10 mm.")
        grids[card] = best_grid(page, size, bleed, gap)
    sheets = []

    def take(card, grid):
        items = groups[card][: grid.count]
        del groups[card][: grid.count]
        return slots_for(grid, items, card, bleed, profile, correction)

    if settings.fill_mixed and "oversized" in groups and "mtg" in groups:
        big, small = grids["oversized"], grids["mtg"]
        layouts = {
            k: mixed_layout(page, parse_card("oversized"), parse_card("mtg"), k, bleed, gap)
            for k in range(1, big.count + 1)
        }
        mix = optimize_mix(
            len(groups["oversized"]),
            len(groups["mtg"]),
            big.count,
            small.count,
            {k: grid.capacity for k, grid in layouts.items() if grid},
        )
        for k in mix.mixed:
            layout = layouts[k]
            sheet = take("oversized", layout.big)
            for grid in layout.small:
                sheet.extend(take("mtg", grid))
            sheets.append(sheet)
    for card in groups:
        while groups[card]:
            sheets.append(take(card, grids[card]))
    for sheet in sheets:
        for i, a in enumerate(sheet):
            for b in sheet[:i]:
                if intersects(a, b):
                    raise ValueError("Las casillas se superponen.")
    if not only_back:
        pin_positions(sheets, items, warnings)
    return sheets, warnings


def common_back(settings):
    """Dorso elegido para las cartas que no tienen el suyo."""
    return settings.backs if settings.backs not in ("none", "auto") else None


def reverse(sheet: list[dict[str, Any]], profile: Profile, correction: Correction) -> list[dict[str, Any]]:
    """Dorso de una hoja que se voltea por el lado largo: cada pieza queda detrás de su frente."""
    out = []
    for slot in sheet:
        base = {k: v for k, v in slot.items() if k in ("y", "w", "h", "rotate", "card", "bleed")}
        base["x"] = profile.width - slot["x"] - slot["w"]
        if slot.get("back"):
            base |= dict(name=slot["name"], id=slot["id"], sha=slot["back"], face="Dorso")
            # Una carta acostada mira al lado contrario vista desde atrás.
            base |= {"flip": True} if slot["rotate"] else {}
        out.append(correction.place(profile, base))
    return out


def pin_positions(sheets, items, warnings):
    """Reservar destinos explícitos. El resto conserva su orden relativo."""
    pins = {
        (item.id, face): pos
        for item in items
        for face, pos in (("Frente", item.target), ("Dorso", item.back_target))
        if pos
    }
    if not pins:
        return
    fields = ("name", "sha", "id", "face", "fit", "trim", "back")
    pieces = defaultdict(list)
    for sheet in sheets:
        for slot in sheet:
            if "sha" in slot:
                pieces[slot["card"]].append({k: slot.pop(k) for k in fields if k in slot})
    for card, group in pieces.items():
        for piece in group.copy():
            pos = pins.pop((piece["id"], piece["face"]), None)
            if not pos:
                continue
            n, index = pos
            if 1 <= n <= len(sheets) and 0 <= index < len(sheets[n - 1]):
                target = sheets[n - 1][index]
                if "sha" not in target and target["card"] == card:
                    target.update(piece)
                    group.remove(piece)
                    continue
            warnings.append(f"{piece['name']} · cambió el formato de su casilla")
        free = (s for sheet in sheets for s in sheet if s["card"] == card and "sha" not in s)
        for piece in group:
            next(free).update(piece)


def intersects(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(min(a[x] + a[w], b[x] + b[w]) - max(a[x], b[x]) > 1e-5 for x, w in (("x", "w"), ("y", "h")))


def marks(pdf, slot, others):
    x, y, w, h, b = (slot[k] for k in ("x", "y", "w", "h", "bleed"))
    pdf.set_draw_color(90)
    pdf.set_line_width(0.12)
    for u, dx in [(x, -1), (x + w, 1)]:
        for v, dy in [(y, -1), (y + h, 1)]:
            for horizontal in (True, False):
                pos = u if horizontal else v
                sign = dx if horizontal else dy
                limit = (pdf.w if horizontal else pdf.h) - 3.5
                end = max(3.5, min(limit, pos + sign * 1.7))
                start = pos + sign * 0.35
                if (end - start) * sign < 0.2:
                    continue
                a, c = sorted((start, end))
                line = (a, v - dy * b, c, v - dy * b) if horizontal else (u - dx * b, a, u - dx * b, c)
                area = dict(x=line[0] - 0.1, y=line[1] - 0.1, w=line[2] - line[0] + 0.2, h=line[3] - line[1] + 0.2)
                if not any(intersects(area, s) for s in others):
                    pdf.line(*line)


def cut_order(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cortes numerados: primero los que cruzan la hoja a lo ancho, luego los de cada tira."""

    def edges(group: list[dict[str, Any]], pos: str, size: str) -> list[tuple[float, int]]:
        """Bordes de corte que no atraviesan ninguna pieza: +1 al empezar una pieza, -1 al terminar."""
        spans = [(s[pos] + s["bleed"], s[pos] + s[size] - s["bleed"]) for s in group]
        found = {(round(a, 3), 1) for a, _ in spans} | {(round(b, 3), -1) for _, b in spans}
        return sorted((v, side) for v, side in found if not any(a + 0.01 < v < b - 0.01 for a, b in spans))

    rows = edges(slots, "y", "h")
    cuts = [dict(n=i, axis="y", at=v, side=side) for i, (v, side) in enumerate(rows, 1)]
    bands: list[tuple[float, list[tuple[float, int]]]] = []
    tops = [v for v, side in rows if side == 1]
    for i, top in enumerate(tops):
        limit = tops[i + 1] if i + 1 < len(tops) else float("inf")
        strip = [s for s in slots if top - 0.01 <= s["y"] + s["bleed"] < limit - 0.01]
        columns = edges(strip, "x", "w")
        if not any(known == columns for _, known in bands):
            bands.append((min(s["y"] for s in strip), columns))
    for y, columns in bands:
        cuts += [dict(n=len(cuts) + i, axis="x", at=v, side=side, y=y) for i, (v, side) in enumerate(columns, 1)]
    return cuts


def numbering(pdf: FPDF, slots: list[dict[str, Any]], sheet: int) -> None:
    """Escribir los números en la separación y el margen. Lo que no cabe se omite: nunca pisa una carta."""
    edge = 3.25
    pdf.set_text_color(110)
    pdf.set_font("Helvetica", size=5.5)
    for i, slot in enumerate(slots, 1):
        if "sha" not in slot:
            continue
        box = dict(x=slot["x"] + slot["w"] / 2 - 4, y=slot["y"] - 2.9, w=8, h=2.7)
        if box["y"] >= edge and not any(intersects(box, s) for s in slots):
            text = f"{sheet}-{i}"
            pdf.text(slot["x"] + (slot["w"] - pdf.get_string_width(text)) / 2, slot["y"] - 0.9, text)
    pdf.set_font("Helvetica", size=4)
    left = min(s["x"] for s in slots)
    for cut in cut_order(slots):
        text = str(cut["n"])
        width = pdf.get_string_width(text)
        if cut["axis"] == "y":
            x, y = edge, cut["at"] + (1.35 if cut["side"] == 1 else -0.35)
            if left - edge < width:
                continue
        else:
            x, y = cut["at"] + (0.35 if cut["side"] == 1 else -0.35 - width), cut["y"] - 0.6
        box = dict(x=x, y=y - 1, w=width, h=1)
        if box["y"] >= edge and not any(intersects(box, s) for s in slots):
            pdf.text(x, y, text)
    pdf.set_text_color(0)


def pdf_page(profile):
    pdf = FPDF(unit="mm", format=(profile.width, profile.height))
    pdf.set_creation_date(datetime(2026, 1, 1, tzinfo=UTC))
    pdf.set_auto_page_break(False)
    pdf.add_page()
    return pdf


def render(
    store: ImageStore,
    profile: Profile,
    slots: list[dict[str, Any]],
    cut: bool = True,
    cache: dict[Any, Any] | None = None,
    sheet: int = 0,
    back: list[dict[str, Any]] | None = None,
) -> bytes:
    pdf = pdf_page(profile)
    pieces(pdf, store, profile, slots, cut, cache)
    if sheet:
        numbering(pdf, slots, sheet)
    if back:
        pdf.add_page()
        pieces(pdf, store, profile, back, False, cache)
    return bytes(pdf.output())


def pieces(
    pdf: FPDF,
    store: ImageStore,
    profile: Profile,
    slots: list[dict[str, Any]],
    cut: bool,
    cache: dict[Any, Any] | None,
) -> None:
    for slot in slots:
        if not slot.get("sha"):
            continue
        sha = slot["sha"]
        path = store.get_path(sha)
        if sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError("Original alterado. Importa de nuevo " + slot["name"])
        size = parse_card(slot["card"])
        args = (size.width_mm, size.height_mm, slot["bleed"], slot["rotate"], profile.dpi)
        if "fit" in slot or "trim" in slot:
            args += (slot.get("fit", "fill"), slot.get("trim", False))
        key = (sha, *args)
        if cache is not None and key in cache:
            data, quality = cache[key]
        else:
            data, quality = prepare(path, *args)
            if cache is not None and len(cache) < 16:
                cache[key] = (data, quality)
        slot.update(quality)
        middle = slot["x"] + slot["w"] / 2, slot["y"] + slot["h"] / 2
        with pdf.rotation(180, *middle) if slot.get("flip") else nullcontext():
            pdf.image(io.BytesIO(data), slot["x"], slot["y"], slot["w"], slot["h"])
        if cut:
            marks(pdf, slot, slots)
