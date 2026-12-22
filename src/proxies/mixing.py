"""Reparto óptimo de cartas normales en las hojas de cartas grandes (planos). Puro: solo cuentas, sin geometría.

Cada hoja de planos lleva k planos (1 ≤ k ≤ K) y, si `caps[k] > 0`, hasta `caps[k]` cartas normales en las franjas
libres (`layout.mixed_layout`). Las normales que no van a hojas mixtas se imprimen aparte, `per_std` por hoja.

Criterio, en este orden:
1. menos hojas en total (planos + estándar);
2. menos hojas mixtas;
3. menos maquetaciones distintas (todas las hojas mixtas iguales se cortan en pila con la misma secuencia);
4. menos cartas normales movidas fuera del PDF estándar.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from itertools import combinations

MAX_LAYOUTS = 3  # búsqueda exacta de maquetaciones distintas hasta aquí; más allá, la reconstrucción de la DP


@dataclass(frozen=True)
class MixPlan:
    plain: int  # hojas solo de planos, primero en el PDF (la última puede ir incompleta)
    mixed: tuple[int, ...]  # planos de cada hoja mixta, en orden del PDF (k descendente, iguales juntos)
    moved: int  # cartas normales que pasan a las hojas mixtas (las últimas del grupo estándar)
    standard: int  # hojas que quedan en el PDF estándar

    @property
    def oversized_sheets(self) -> int:
        return self.plain + len(self.mixed)

    @property
    def sheets(self) -> int:
        return self.oversized_sheets + self.standard


def _compositions(total: int, parts: int) -> Iterator[tuple[int, ...]]:
    """Tuplas de `parts` enteros ≥ 1 que suman `total`."""
    if parts == 1:
        yield (total,)
        return
    for first in range(1, total - parts + 2):
        for rest in _compositions(total - first, parts - 1):
            yield (first, *rest)


def optimize_mix(planes: int, normals: int, per_sheet: int, per_std: int, caps: Mapping[int, int]) -> MixPlan:
    """Mejor reparto según el criterio del módulo; sin hojas mixtas si no mejora el total.

    `caps[k]`: cartas normales que caben junto a k planos (0 o ausente → esa hoja no admite normales).
    """
    p, n, big, std = planes, normals, per_sheet, per_std
    base = MixPlan(math.ceil(p / big), (), 0, math.ceil(n / std))
    usable = {k: c for k, c in caps.items() if 1 <= k <= big and c > 0}
    if p == 0 or n == 0 or not usable:
        return base

    def total(m: int, q: int, cap: int) -> int:
        return m + math.ceil((p - q) / big) + math.ceil(max(0, n - cap) / std)

    # Fase 1: DP por número de hojas mixtas M. layer[q] = (capacidad máx. con q planos en M hojas mixtas, hojas).
    best_t, best_m = base.sheets, 0
    fallback: tuple[int, ...] = ()
    layer: dict[int, tuple[int, tuple[int, ...]]] = {0: (0, ())}
    for m in range(1, min(p, n) + 1):
        if m >= best_t:
            break  # con m hojas mixtas el total ya no baja
        nxt: dict[int, tuple[int, tuple[int, ...]]] = {}
        for q, (cap, ks) in layer.items():
            for k, ck in usable.items():
                if q + k <= p:
                    cand = (min(n, cap + ck), (*ks, k))
                    if q + k not in nxt or cand[0] > nxt[q + k][0]:
                        nxt[q + k] = cand
        layer = nxt
        for q, (cap, ks) in layer.items():
            t = total(m, q, cap)
            if t < best_t:  # estricto: en empate gana el M menor
                best_t, best_m, fallback = t, m, ks
    if best_m == 0:
        return base

    def plan_for(ks: tuple[int, ...]) -> tuple[int, MixPlan]:
        q = sum(ks)
        standard = math.ceil(max(0, n - sum(usable[k] for k in ks)) / std)
        moved = max(0, n - std * standard)
        return moved, MixPlan(math.ceil((p - q) / big), ks, moved, standard)

    # Fase 2: con M fijo, el menor número de maquetaciones distintas; luego menos movidas.
    kinds = sorted(usable, reverse=True)
    for d in range(1, min(len(kinds), MAX_LAYOUTS) + 1):
        found: list[tuple[int, tuple[int, ...], MixPlan]] = []
        for chosen in combinations(kinds, d):
            for xs in _compositions(best_m, d):
                ks = tuple(k for k, x in zip(chosen, xs, strict=True) for _ in range(x))
                if sum(ks) > p:
                    continue
                moved, plan = plan_for(ks)
                if plan.sheets == best_t:
                    found.append((moved, ks, plan))
        if found:
            return min(found, key=lambda f: (f[0], f[1]))[2]
    return plan_for(tuple(sorted(fallback, reverse=True)))[1]
