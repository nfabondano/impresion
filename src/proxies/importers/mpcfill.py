"""XML de pedido de MPC Autofill (`order.xml`) → cartas con las imágenes que guarda en Google Drive.

Formato verificado 2026-09-15 contra `desktop-tool/tests/test_order.xml` y `desktop-tool/src/order.py` del
repositorio chilli-axe/mpc-autofill (master):

    <order><details><quantity>10</quantity>…</details>
      <fronts><card><id>drive_id</id><slots>4,0,7</slots><name>Island.png</name><query>island</query></card>…</fronts>
      <backs>…</backs>
      <cardback>drive_id</cardback></order>

Cada `slot` es una carta física: la cantidad de un item es el número de slots que comparten frente y dorso.
Los huecos de `<backs>` se rellenan con `<cardback>`. Solo se admite `sourceType` Google Drive (el valor por
defecto); `Local File` apunta a rutas del equipo que generó el XML y no se lee.

Descarga: https://drive.usercontent.google.com/download?id=<id>&export=download devuelve la imagen directamente
(verificado con dos ids reales). Si Drive contesta con la página de aviso de antivirus o el archivo ya no es
público, la respuesta no es `image/*` y esa carta se reporta como error sin cortar la importación.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

# ElementTree no resuelve entidades externas (sin XXE); la entrada es el XML que el propio usuario sube.
from xml.etree.ElementTree import Element, ParseError

from pydantic import BaseModel, Field, field_validator

from ..models import ImageRef, ItemDraft
from ..presets import parse_card
from .base import (
    MAX_QTY,
    ImportContext,
    ImportResult,
    InvalidInputError,
    UpstreamError,
    add_item,
    parse_xml,
    register,
)
from .image_url import download_image

DRIVE_URL = "https://drive.usercontent.google.com/download?id={id}&export=download"
GOOGLE_DRIVE = "google drive"
MAX_SLOTS = 10_000  # un pedido de MPC Autofill son cientos de cartas; más es entrada corrupta


class MpcfillInput(BaseModel):
    xml: str = Field(max_length=5_000_000)
    card: str = "mtg"

    @field_validator("card")
    @classmethod
    def _card_known(cls, v: str) -> str:
        parse_card(v)
        return v


@dataclass(frozen=True)
class CardEntry:
    """Una `<card>` del XML: una imagen asignada a uno o más slots."""

    drive_id: str
    slots: tuple[int, ...]
    name: str
    query: str | None = None
    source_type: str = GOOGLE_DRIVE


@dataclass
class Order:
    quantity: int = 0
    fronts: list[CardEntry] = field(default_factory=list)
    backs: list[CardEntry] = field(default_factory=list)
    cardback: str | None = None


@dataclass(frozen=True)
class SlotGroup:
    """Slots que comparten frente y dorso → un item con esa cantidad."""

    front: CardEntry
    back: CardEntry | None
    slots: tuple[int, ...]


def _text(element: Element | None) -> str:
    return (element.text or "").strip() if element is not None else ""


def _slots(text: str) -> tuple[int, ...]:
    if not text:
        return ()
    try:
        values = sorted({int(x) for x in text.strip("][").replace(" ", "").split(",") if x})
    except ValueError as e:
        raise InvalidInputError(f"slots no numéricos: {text!r}") from e
    if values and (values[0] < 0 or values[-1] >= MAX_SLOTS):
        raise InvalidInputError(f"slots fuera de rango (0–{MAX_SLOTS - 1}): {text!r}")
    return tuple(values)


def parse_cards(parent: Element | None) -> list[CardEntry]:
    entries = []
    for card in parent if parent is not None else []:
        if card.tag != "card":
            continue
        drive_id = _text(card.find("id")).strip('"')
        name = _text(card.find("name")) or drive_id
        if not drive_id:
            raise InvalidInputError(f"<card> sin <id>: {name!r}")
        entries.append(
            CardEntry(
                drive_id=drive_id,
                slots=_slots(_text(card.find("slots"))),
                name=PurePosixPath(name).stem or name,
                query=_text(card.find("query")) or None,
                source_type=(_text(card.find("sourceType")) or GOOGLE_DRIVE).lower(),
            )
        )
    return entries


def parse_order(xml: str) -> Order:
    try:
        root = parse_xml(xml)
    except ParseError as e:
        raise InvalidInputError(f"XML no válido: {e}") from e
    if root.tag != "order":
        raise InvalidInputError(f"la raíz del XML es <{root.tag}>, se esperaba <order>")
    quantity = _text(root.find("details/quantity"))
    order = Order(
        quantity=int(quantity) if quantity.isdigit() else 0,
        fronts=parse_cards(root.find("fronts")),
        backs=parse_cards(root.find("backs")),
        cardback=_text(root.find("cardback")).strip('"') or None,
    )
    if not order.fronts:
        raise InvalidInputError("el XML no tiene cartas en <fronts>")
    return order


def slot_groups(order: Order) -> list[SlotGroup]:
    """Slots en orden, agrupados por (frente, dorso) conservando el orden de aparición."""
    fronts = {slot: entry for entry in order.fronts for slot in entry.slots}
    backs = {slot: entry for entry in order.backs for slot in entry.slots}
    filler = CardEntry(order.cardback, (), "Dorso común") if order.cardback else None
    groups: dict[tuple[str, str | None], list[int]] = {}
    keys: dict[tuple[str, str | None], SlotGroup] = {}
    for slot in sorted(fronts):
        front = fronts[slot]
        back = backs.get(slot, filler)
        key = (front.drive_id, back.drive_id if back else None)
        groups.setdefault(key, []).append(slot)
        keys.setdefault(key, SlotGroup(front, back, ()))
    return [SlotGroup(keys[k].front, keys[k].back, tuple(v)) for k, v in groups.items()]


def drive_image(drive_id: str, ctx: ImportContext) -> ImageRef:
    """Imagen de Drive, cacheada por URL en el store (reimportar el mismo pedido no vuelve a descargar)."""
    url = DRIVE_URL.format(id=drive_id)
    cached = ctx.store.recall(url)
    if cached is not None:
        return cached
    data = download_image(url, ctx.http)
    if data is None:
        raise UpstreamError(
            f"Google Drive no devolvió una imagen para {drive_id} "
            "(archivo privado, borrado o con aviso de antivirus): descárgala a mano y súbela como archivo"
        )
    ref = ctx.store.put(data, source_url=url)
    ctx.store.remember(url, ref)
    return ref


@register("mpcfill", MpcfillInput)
def import_mpcfill(data: MpcfillInput, ctx: ImportContext) -> ImportResult:
    """Best-effort: cada carta que Drive no sirva queda como error y el resto se importa igual."""
    order = parse_order(data.xml)
    result = ImportResult()
    for group in slot_groups(order):
        front, back = group.front, group.back
        if front.source_type != GOOGLE_DRIVE:
            result.error(f"sourceType {front.source_type!r} no soportado: súbela desde Archivos", ref=front.name)
            continue
        try:
            front_ref = drive_image(front.drive_id, ctx)
        except (UpstreamError, InvalidInputError, ValueError) as e:
            result.error(str(e), ref=front.name)
            continue
        back_ref = None
        if back is not None and back.source_type == GOOGLE_DRIVE:
            try:
                back_ref = drive_image(back.drive_id, ctx)
            except (UpstreamError, InvalidInputError, ValueError) as e:
                result.error(f"sin dorso: {e}", ref=front.name)
        qty = len(group.slots)
        source: dict[str, Any] = {
            "type": "mpcfill",
            "drive_id": front.drive_id,
            "query": front.query,
            "slots": list(group.slots),
        }
        draft = ItemDraft(
            name=front.name, qty=min(qty, MAX_QTY), front=front_ref, back=back_ref, card=data.card, source=source
        )
        add_item(result, draft, qty)
    return result
