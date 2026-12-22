from typing import Any

from pydantic import BaseModel, Field


class Rates(BaseModel, allow_inf_nan=False):
    pack: float = Field(default=19900, ge=0)
    count: int = Field(default=15, ge=1)
    bond: float = Field(default=0, ge=0)
    ink: float = Field(default=126.4, ge=0)
    document: float = Field(default=0, ge=0)
    waste: float = Field(default=10, ge=0, le=100)
    cut: float = Field(default=0, ge=0)
    price: float = Field(default=21000, ge=0)
    date: str = "2026-09"


def quote(snap: dict[str, Any], rates: Rates, run: dict[str, Any] | None = None) -> dict[str, int]:
    glossy = not snap["profile"]["media"].startswith("PLAIN")
    sheet_cost = rates.pack / rates.count if glossy else rates.bond
    paper = ink = lost = cut = 0.0
    for sheet in snap["sheets"]:
        attempts = run["sheets"][sheet["n"] - 1]["attempts"] if run else []
        if run and not attempts:
            continue
        slots = [s for s in sheet["slots"] if s.get("sha")]
        faces = 2 if sheet["pages"] == 2 else 1
        areas = [s["w"] * s["h"] * (faces if s.get("back") else 1) for s in slots]
        cost = sum(areas) / (66 * 91) * rates.ink if slots else sheet["pages"] * rates.document
        if snap.get("photo"):
            cost = rates.ink * sheet["area"] / (66 * 91)
        base = 0 if snap.get("replacement") else sheet_cost
        paper += base
        ink += cost
        cut += len(slots) * rates.cut
        repeats = sum(max(1, len(a["epson"]), a.get("copies", 0)) for a in attempts) - 1
        lost += max(0, repeats) * (cost + base)
    if not run:
        lost = (paper + ink) * rates.waste / 100
    total = paper + ink + cut + lost
    return {
        k: round(v)
        for k, v in dict(
            papel=paper, tinta=ink, corte=cut, merma=lost, total=total, precio=rates.price, utilidad=rates.price - total
        ).items()
    }
