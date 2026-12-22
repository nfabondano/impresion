"""Modelo de datos compartido por CLI, render y web (pydantic v2). Sin E/S."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from .presets import parse_card, parse_page

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

ImageExt = Literal["png", "jpg", "webp"]
Quality = Literal["normal", "premium"]
CutLines = Literal["marks", "full", "none"]
RenderKind = Literal["standard", "oversized"]
Paper = Literal["glossy", "plain", "none"]
Fit = Literal["fill", "whole"]


def new_id() -> str:
    return uuid4().hex


def utcnow() -> datetime:
    return datetime.now(UTC)


class ImageRef(BaseModel):
    """Imagen guardada en el ImageStore, direccionada por contenido."""

    sha256: str = Field(pattern=SHA256_RE.pattern)
    ext: ImageExt
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    source_url: str | None = None


class ItemDraft(BaseModel):
    """Item todavía sin id: lo que devuelven los importadores."""

    name: str
    qty: int = Field(default=1, ge=1, le=99)
    front: ImageRef
    back: ImageRef | None = None  # None → dorso de RenderSettings.backs
    card: str = "mtg"  # preset o "WxH[rR]" (presets.parse_card)
    oversized: bool = False  # se imprime en el grupo "oversized"
    source: dict[str, Any] = Field(default_factory=dict)

    @field_validator("card")
    @classmethod
    def _card_known(cls, v: str) -> str:
        parse_card(v)
        return v


class Item(ItemDraft):
    target: tuple[int, int] | None = None
    back_target: tuple[int, int] | None = None
    paper: Paper = "glossy"  # "none": ya la tengo, no se imprime
    fit: Fit = "fill"  # llenar recortando lo mínimo o mostrarla completa con borde
    trim: bool = False  # el archivo ya trae 1/8" de sangrado por lado (MPC)
    id: str = Field(default_factory=new_id, pattern=ID_RE.pattern)


class RenderSettings(BaseModel):
    back_mode: Literal["front", "separate", "plain"] = "front"
    default_card: str = "mtg"
    page: str = "a4"
    quality: Quality = "premium"
    bleed_mm: float | None = Field(default=None, ge=0, le=10)  # None → según quality
    gap_mm: float = Field(default=0.0, ge=0, le=20)
    backs: str = "auto"  # "none" | "auto" | sha256 de una imagen del store
    offset_back_mm: tuple[float, float] = (0.0, 0.0)
    cut_lines: CutLines = "marks"
    margin_mm: float = Field(default=5.0, ge=0, le=50)
    jpeg_quality: int | None = Field(default=None, ge=1, le=100)  # None → según quality
    # Resolución a la que se remuestrean las imágenes (Lanczos); 0 = sin remuestrear. 360 = raster de CUPS
    # para la L8180 con escpr2 (todas las calidades del PPD piden HWResolution 360×360).
    resample_dpi: int = Field(default=360, ge=0, le=1440)
    sharpen: int = Field(default=0, ge=0, le=300)  # % de máscara de enfoque tras remuestrear; 0 = no
    oversized_backs: str = "auto"  # dorso de los planos/esquemas: "none" | "auto" (PLANECHASE) | sha256
    plain_gap_mm: float = Field(default=1.0, ge=0, le=20)  # separación en papel normal: 1 mm deja 9 en Carta
    numbers: bool = True  # número de cada carta y orden de corte, siempre fuera de la carta
    fill_mixed: bool = True  # mezclar cartas normales en las hojas de oversized si así salen menos hojas

    @field_validator("page")
    @classmethod
    def _page_known(cls, v: str) -> str:
        parse_page(v)
        return v

    @field_validator("backs", "oversized_backs")
    @classmethod
    def _backs_valid(cls, v: str) -> str:
        if v in ("none", "auto") or SHA256_RE.match(v):
            return v
        raise ValueError(f"backs debe ser 'none', 'auto' o un sha256 del store, no {v!r}")


class Project(BaseModel):
    id: str = Field(default_factory=new_id, pattern=ID_RE.pattern)
    name: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    items: list[Item] = Field(default_factory=list)
    settings: RenderSettings = Field(default_factory=RenderSettings)


class RenderPlan(BaseModel):
    """Grid y páginas de un grupo; en seco (`plan_project`) min_dpi es una estimación desde ImageRef."""

    kind: RenderKind
    pages: int
    cols: int
    rows: int
    rotated: bool
    per_page: int
    min_dpi: float
    warnings: list[str] = Field(default_factory=list)
    cards: int  # cartas impresas en este PDF (suma de qty)
    card: str  # especificación de tamaño usada (parse_card)
    bleed_mm: float  # sangrado efectivo tras aplicar quality
    duplex: bool | None = None  # el PDF alterna FRENTE/DORSO; None en renders anteriores (usar settings.backs)
    filler_cards: int = 0  # oversized: cartas normales en las hojas mixtas (al final), ya descontadas del estándar
    mixed_sheets: int = 0  # oversized: hojas mixtas (planos + cartas normales)


class RenderResult(RenderPlan):
    pdf_path: Path
