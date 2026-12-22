"""Punto de entrada único para generar PDFs a partir de un Project (lo usan CLI y web). Sin red."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from pathlib import Path

from .images import effective_dpi
from .layout import Grid, Imposer, LayoutOptions, MixedLayout, Region, Sheet, Slot, best_grid, mixed_layout
from .mixing import MixPlan, optimize_mix
from .models import ImageRef, Item, Project, RenderKind, RenderPlan, RenderResult, RenderSettings
from .presets import CardSize, PageSize, parse_card, parse_page
from .store import ImageStore

MIN_DPI_WARN = 250
GENERIC_BACK_DPI = 300.0
OVERSIZED_SUFFIX = "-oversized"
OVERSIZED_BACK_LABEL = "PLANECHASE"
BACK_RATIO_TOL = 0.03  # |ancho/alto de la imagen − de la carta| tolerado antes de avisar


@dataclass(frozen=True)
class QualityPreset:
    bleed_mm: float
    jpeg_quality: int
    backs: str  # valor por defecto de --backs en el CLI


QUALITY: dict[str, QualityPreset] = {
    "normal": QualityPreset(0.0, 85, "none"),
    "premium": QualityPreset(1.5, 95, "auto"),
}


@dataclass(frozen=True)
class _Resolved:
    page: PageSize
    bleed_mm: float
    jpeg_quality: int


def _resolve(settings: RenderSettings) -> _Resolved:
    preset = QUALITY[settings.quality]
    return _Resolved(
        page=parse_page(settings.page, settings.margin_mm),
        bleed_mm=preset.bleed_mm if settings.bleed_mm is None else settings.bleed_mm,
        jpeg_quality=preset.jpeg_quality if settings.jpeg_quality is None else settings.jpeg_quality,
    )


def group_items(items: list[Item]) -> list[tuple[RenderKind, list[Item]]]:
    """Estándar primero, oversized después; se omiten grupos vacíos. Conserva el orden de los items."""
    std = [i for i in items if not i.oversized]
    over = [i for i in items if i.oversized]
    groups: list[tuple[RenderKind, list[Item]]] = [("standard", std), ("oversized", over)]
    return [(kind, group) for kind, group in groups if group]


def default_filename(project: Project, settings: RenderSettings) -> str:
    stem = re.sub(r"[^\w.-]+", "_", project.name).strip("._") or project.id
    return f"{stem}-{settings.page}-{settings.quality}.pdf"


@dataclass(frozen=True)
class _Group:
    kind: RenderKind
    items: list[Item]
    card_spec: str
    grid: Grid
    cards: int  # cartas propias en este PDF (estándar: sin las que van a las hojas mixtas)
    backs: str  # none | auto | sha256
    sheets: int  # hojas físicas de este PDF
    filler: int = 0  # oversized: cartas normales en las hojas mixtas
    mixed: int = 0  # oversized: hojas mixtas (al final del PDF)


@dataclass(frozen=True)
class _Mixed:
    plan: MixPlan
    layouts: dict[int, MixedLayout]  # planos por hoja → maquetación


def _mix(r: _Resolved, settings: RenderSettings, std: _Group, over: _Group) -> _Mixed | None:
    """Cartas normales repartidas en las hojas de planos si así salen menos hojas; si no, None (sin cambios)."""
    if not settings.fill_mixed or (std.backs == "none") != (over.backs == "none"):
        return None  # un PDF no puede alternar frente/dorso solo en algunas hojas
    big, small = parse_card(over.card_spec), parse_card(std.card_spec)
    layouts = {
        k: m
        for k in range(1, over.grid.count + 1)
        if (m := mixed_layout(r.page, big, small, k, r.bleed_mm, settings.gap_mm)) is not None
    }
    caps = {k: m.capacity for k, m in layouts.items()}
    plan = optimize_mix(over.cards, std.cards, over.grid.count, std.grid.count, caps)
    return _Mixed(plan, layouts) if plan.mixed else None


def _groups(project: Project, settings: RenderSettings, r: _Resolved) -> tuple[list[_Group], _Mixed | None]:
    groups: list[_Group] = []
    for kind, items in group_items(project.items):
        card_spec = _group_card(kind, items)
        grid = best_grid(r.page, parse_card(card_spec), r.bleed_mm, settings.gap_mm)
        backs = settings.backs if kind == "standard" else settings.oversized_backs
        cards = sum(i.qty for i in items)
        groups.append(_Group(kind, items, card_spec, grid, cards, backs, math.ceil(cards / grid.count)))
    by_kind = {g.kind: g for g in groups}
    if "standard" not in by_kind or "oversized" not in by_kind:
        return groups, None
    mixed = _mix(r, settings, by_kind["standard"], by_kind["oversized"])
    if mixed is None:
        return groups, None
    plan = mixed.plan
    out = [
        replace(g, cards=g.cards - plan.moved, sheets=plan.standard)
        if g.kind == "standard"
        else replace(g, sheets=plan.oversized_sheets, filler=plan.moved, mixed=len(plan.mixed))
        for g in groups
    ]
    return [g for g in out if g.cards > 0], mixed


def _back_warnings(kind: RenderKind, backs: str, card: CardSize, store: ImageStore | None) -> list[str]:
    if store is None or len(backs) != 64:
        return []
    ref = store.ref(backs)
    ratio = min(ref.width, ref.height) / max(ref.width, ref.height)
    target = min(card.width_mm, card.height_mm) / max(card.width_mm, card.height_mm)
    if abs(ratio - target) <= BACK_RATIO_TOL:
        return []
    return [
        f"el dorso {'de los planos' if kind == 'oversized' else 'común'} tiene proporción {ratio:.2f}; "
        f"la carta {card.name} es {target:.2f}: se deformará"
    ]


def plan_project(project: Project, settings: RenderSettings, store: ImageStore | None = None) -> list[RenderPlan]:
    """Grid, páginas y avisos por grupo sin leer imágenes ni escribir PDF (`?dry=1`).

    min_dpi se estima con las dimensiones de ImageRef; con `store`, también cuenta el dorso común elegido.
    Incluye las hojas mixtas (cartas normales al final del PDF oversized) igual que `render_project`.
    """
    r = _resolve(settings)
    groups, mixed = _groups(project, settings, r)
    std_items = [i for i in project.items if not i.oversized]
    std_spec = _group_card("standard", std_items) if std_items else None
    plans: list[RenderPlan] = []
    for g in groups:
        card = parse_card(g.card_spec)
        dpis = _group_dpis(g.items, card, g.backs, store)
        if g.filler and std_spec is not None:
            dpis += _group_dpis(std_items, parse_card(std_spec), settings.backs, store)
        warnings = _back_warnings(g.kind, g.backs, card, store)
        plan = _plan(
            g.kind, g.grid, g.card_spec, g.cards, g.sheets * (1 if g.backs == "none" else 2), min(dpis), r, settings
        )
        update = {
            "filler_cards": g.filler,
            "mixed_sheets": g.mixed,
            "warnings": plan.warnings + warnings,
            "duplex": g.backs != "none",
        }
        plans.append(plan.model_copy(update=update))
    return plans


def _group_dpis(items: list[Item], card: CardSize, backs: str, store: ImageStore | None) -> list[float]:
    common_back = store.ref(backs) if store is not None and len(backs) == 64 else None
    refs = [i.front for i in items]
    dpis: list[float] = []
    if backs != "none":
        refs += [i.back for i in items if i.back is not None]
        if any(i.back is None for i in items):
            if common_back is not None:
                refs.append(common_back)
            elif backs == "auto":
                dpis.append(GENERIC_BACK_DPI)
    return dpis + [_dpi(ref, card) for ref in refs]


def render_project(
    project: Project,
    settings: RenderSettings,
    store: ImageStore,
    out_dir: Path,
    *,
    filename: str | None = None,
    assets_dir: Path | None = None,
) -> list[RenderResult]:
    """Genera un PDF por grupo (estándar / oversized) en `out_dir`.

    `filename` nombra el PDF estándar; el oversized lleva el sufijo `-oversized` antes de la extensión.
    `assets_dir` recibe los recursos generados (dorsos genéricos); por defecto `store.root / "generated"`.
    Con `settings.fill_mixed`, las últimas cartas normales pueden ir en hojas mixtas al final del PDF oversized.
    ValueError si un grupo mezcla tamaños de carta o la carta no cabe en la página.
    NotFoundError si falta una imagen en el store.
    """
    name = filename or default_filename(project, settings)
    if Path(name).name != name:
        raise ValueError(f"filename no debe contener directorios: {name!r}")
    r = _resolve(settings)
    assets = assets_dir if assets_dir is not None else store.root / "generated"
    groups, mixed = _groups(project, settings, r)

    def backs_path(backs: str) -> str:
        return backs if backs in ("none", "auto") else str(store.get_path(backs))

    std_items = [i for i in project.items if not i.oversized]
    std_slots = [slot for item in std_items for slot in [_slot(item, store)] * item.qty]
    take = mixed.plan.moved if mixed else 0
    filler, std_slots = std_slots[len(std_slots) - take :], std_slots[: len(std_slots) - take]

    results: list[RenderResult] = []
    for g in groups:
        card = parse_card(g.card_spec)
        imp = Imposer(
            LayoutOptions(
                page=r.page,
                card=card,
                assets_dir=assets,
                bleed_mm=r.bleed_mm,
                gap_mm=settings.gap_mm,
                backs=backs_path(g.backs),
                offset_back_mm=settings.offset_back_mm,
                cut_lines=settings.cut_lines,
                jpeg_quality=r.jpeg_quality,
                resample_dpi=settings.resample_dpi,
                sharpen=settings.sharpen,
                title=project.name,
                back_label="PROXY" if g.kind == "standard" else OVERSIZED_BACK_LABEL,
            )
        )
        if g.kind == "standard":
            slots = std_slots
            imp.add(slots)
        else:
            slots = [slot for item in g.items for slot in [_slot(item, store)] * item.qty]
            if mixed is None:
                imp.add(slots)
            else:
                std_card = parse_card(_group_card("standard", std_items))
                imp.add_sheets(_mixed_sheets(imp, mixed, slots, filler, std_card, backs_path(settings.backs)))
        pdf = imp.save(out_dir / (name if g.kind == "standard" else _with_suffix(name, OVERSIZED_SUFFIX)))
        plan = _plan(g.kind, imp.grid, g.card_spec, len(slots), imp.pages, imp.min_dpi, r, settings)
        warnings = plan.warnings + _back_warnings(g.kind, g.backs, card, store)
        results.append(
            RenderResult(
                **plan.model_dump(exclude={"filler_cards", "mixed_sheets", "warnings", "duplex"}),
                warnings=warnings,
                filler_cards=g.filler,
                mixed_sheets=g.mixed,
                duplex=g.backs != "none",
                pdf_path=pdf,
            )
        )
    return results


def _mixed_sheets(
    imp: Imposer, mixed: _Mixed, planes: list[Slot], filler: list[Slot], std_card: CardSize, std_backs: str
) -> list[Sheet]:
    """Hojas solo de planos primero; después las mixtas (iguales juntas), rellenas en orden con `filler`."""
    split = len(planes) - sum(mixed.plan.mixed)
    sheets = imp.sheets(planes[:split])
    pos, rest = split, filler
    for k in mixed.plan.mixed:
        lay = mixed.layouts[k]
        regions = [imp.region(planes[pos : pos + k], lay.big)]
        pos += k
        for sg in lay.small:
            chunk, rest = rest[: sg.count], rest[sg.count :]
            if chunk:
                regions.append(Region(sg, std_card, chunk, std_backs, "PROXY"))
        sheets.append(Sheet(regions, lay.first_cut))
    return sheets


def _plan(
    kind: RenderKind,
    grid: Grid,
    card_spec: str,
    cards: int,
    pages: int,
    min_dpi: float,
    r: _Resolved,
    settings: RenderSettings,
) -> RenderPlan:
    warnings: list[str] = []
    if min_dpi < MIN_DPI_WARN:
        warnings.append(f"alguna imagen queda por debajo de {MIN_DPI_WARN} DPI al tamaño de carta")
    if r.bleed_mm > 0:
        without = best_grid(r.page, parse_card(card_spec), 0.0, settings.gap_mm).count
        if without > grid.count:
            warnings.append(
                f"sin sangrado cabrían {without}/pág; con {r.bleed_mm:g} mm caben {grid.count}. "
                f"Prueba una página mayor o un sangrado menor (p. ej. 0.75 mm)."
            )
    return RenderPlan(
        kind=kind,
        pages=pages,
        cols=grid.cols,
        rows=grid.rows,
        rotated=grid.rotated,
        per_page=grid.count,
        min_dpi=min_dpi,
        warnings=warnings,
        cards=cards,
        card=card_spec,
        bleed_mm=r.bleed_mm,
    )


def _dpi(ref: ImageRef, card: CardSize) -> float:
    w, h = ref.width, ref.height
    if (w > h) != (card.width_mm > card.height_mm):  # images.prepare endereza la imagen
        w, h = h, w
    return effective_dpi(w, h, card.width_mm, card.height_mm)


def _group_card(kind: RenderKind, items: list[Item]) -> str:
    specs = sorted({parse_card(i.card).name: i.card for i in items}.items())
    if len(specs) > 1:
        names = ", ".join(n for n, _ in specs)
        raise ValueError(f"el grupo {kind} mezcla tamaños de carta ({names}); separa los items en otro proyecto")
    return specs[0][1]


def _slot(item: Item, store: ImageStore) -> Slot:
    back = store.get_path(item.back.sha256) if item.back is not None else None
    return Slot(store.get_path(item.front.sha256), back, item.name)


def _with_suffix(filename: str, suffix: str) -> str:
    p = Path(filename)
    return p.stem + suffix + p.suffix
