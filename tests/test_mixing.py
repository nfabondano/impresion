import math
from itertools import combinations_with_replacement

import pytest

from proxies.mixing import MixPlan, optimize_mix

# (planos/hoja, normales/hoja, normales junto a k planos), medidos con layout.mixed_layout (margen 5 mm)
A4 = (4, 9, {1: 7, 2: 5, 3: 3, 4: 0})  # sangrado 1.5
CARTA = (4, 8, {1: 6, 2: 4, 3: 0, 4: 0})  # sangrado 1.5
CARTA_0 = (4, 9, {1: 7, 2: 5, 3: 3, 4: 0})
OFICIO = (4, 10, {1: 8, 2: 6, 3: 5, 4: 2})
A3PLUS_0 = (10, 25, {10: 5, 9: 5, 8: 9, 7: 9, 6: 13, 5: 15, 4: 17, 3: 19, 2: 21, 1: 23})


def last_sheet_greedy(p: int, n: int, big: int, std: int, caps: dict[int, int]) -> int:
    """Algoritmo anterior (render._mixed_tail): solo la última hoja de planos, solo si ahorra una hoja."""
    full, k = divmod(p, big)
    take = 0
    if k and caps.get(k, 0):
        if n <= caps[k]:
            take = n
        elif 0 < n % std <= caps[k]:
            take = n % std
    return full + (1 if k else 0) + math.ceil((n - take) / std)


def brute_force(p: int, n: int, big: int, std: int, caps: dict[int, int]) -> tuple[int, int, int, int]:
    """(hojas, hojas mixtas, maquetaciones distintas, movidas) mínimo probando todos los multiconjuntos."""
    ks = sorted((k for k, c in caps.items() if c > 0), reverse=True)
    best = (math.ceil(p / big) + math.ceil(n / std), 0, 0, 0)
    for m in range(1, min(p, n) + 1):
        for combo in combinations_with_replacement(ks, m):
            if sum(combo) > p:
                continue
            standard = math.ceil(max(0, n - sum(caps[k] for k in combo)) / std)
            sheets = m + math.ceil((p - sum(combo)) / big) + standard
            best = min(best, (sheets, m, len(set(combo)), max(0, n - std * standard)))
    return best


@pytest.mark.parametrize("sizes", [A4, CARTA, CARTA_0, OFICIO], ids=["a4", "carta", "carta-0", "oficio"])
def test_never_worse_than_last_sheet_greedy(sizes):
    big, std, caps = sizes
    better = 0
    for p in range(1, 41):
        for n in range(61):
            got = optimize_mix(p, n, big, std, caps).sheets
            old = last_sheet_greedy(p, n, big, std, caps)
            assert got <= old, (p, n)
            better += got < old
    assert better > 0


@pytest.mark.parametrize("sizes", [A4, OFICIO, A3PLUS_0], ids=["a4", "oficio", "a3plus-0"])
def test_matches_brute_force_small(sizes):
    big, std, caps = sizes
    for p in range(11):
        for n in range(21):
            plan = optimize_mix(p, n, big, std, caps)
            assert (plan.sheets, len(plan.mixed), len(set(plan.mixed)), plan.moved) == brute_force(
                p, n, big, std, caps
            ), (p, n)


@pytest.mark.parametrize(
    ("sizes", "p", "n", "expected"),
    [
        (A4, 12, 12, MixPlan(0, (3, 3, 3, 3), 12, 0)),  # 5 → 4 hojas, sin PDF estándar
        (A4, 20, 30, MixPlan(2, (3, 3, 3, 3), 12, 2)),  # 9 → 8
        (A4, 40, 20, MixPlan(8, (3, 3, 2), 11, 1)),  # 13 → 12, dos maquetaciones
        (A4, 10, 40, MixPlan(2, (2,), 4, 4)),  # igual que el algoritmo anterior: 7
        (A4, 2, 5, MixPlan(0, (2,), 5, 0)),
        (A4, 2, 15, MixPlan(1, (), 0, 2)),  # no ahorra: sin mezcla
        (OFICIO, 20, 10, MixPlan(0, (4, 4, 4, 4, 4), 10, 0)),  # hojas llenas de planos con 2 normales: 6 → 5
        (CARTA, 3, 10, MixPlan(0, (2, 1), 10, 0)),  # 3 → 2
    ],
)
def test_examples(sizes, p, n, expected):
    big, std, caps = sizes
    assert optimize_mix(p, n, big, std, caps) == expected


def test_full_planechase_with_commander_deck():
    plan = optimize_mix(86, 100, *A4)
    assert (plan.sheets, last_sheet_greedy(86, 100, *A4)) == (31, 33)


def test_tie_breaks():
    # (2) menos hojas mixtas: 1 plano + 8 normales son 2 hojas con o sin mezcla → sin mezcla
    assert optimize_mix(1, 8, *A4) == MixPlan(1, (), 0, 1)
    # (3) menos maquetaciones: (2, 2) antes que (3, 1), mismas hojas
    assert optimize_mix(4, 10, *A4).mixed == (2, 2)
    # (4) menos movidas: (4, 4, 4) mueve 5, (3, 3, 3) movería 15
    assert optimize_mix(12, 15, *OFICIO) == MixPlan(0, (4, 4, 4), 5, 1)


def test_edges():
    assert optimize_mix(0, 10, *A4) == MixPlan(0, (), 0, 2)
    assert optimize_mix(5, 0, *A4) == MixPlan(2, (), 0, 0)
    assert optimize_mix(5, 10, 4, 9, {}) == MixPlan(2, (), 0, 2)
    assert optimize_mix(5, 10, 4, 9, {4: 0, 7: 30}) == MixPlan(2, (), 0, 2)  # k fuera de rango o sin sitio


@pytest.mark.parametrize("sizes", [A4, CARTA, OFICIO], ids=["a4", "carta", "oficio"])
def test_invariants(sizes):
    big, std, caps = sizes
    for p in range(1, 41):
        for n in range(1, 61):
            plan = optimize_mix(p, n, big, std, caps)
            if not plan.mixed:
                continue
            assert list(plan.mixed) == sorted(plan.mixed, reverse=True)
            assert sum(plan.mixed) <= p and plan.plain == math.ceil((p - sum(plan.mixed)) / big)
            assert (n - plan.moved) == std * plan.standard  # el PDF estándar solo lleva hojas llenas
            left = plan.moved
            for k in plan.mixed:  # rellenando en orden, ninguna hoja mixta queda sin normales
                assert left > 0
                left -= min(left, caps[k])
            assert left == 0


def test_large_input_is_fast():
    plan = optimize_mix(300, 300, *A3PLUS_0)
    assert plan.sheets <= last_sheet_greedy(300, 300, *A3PLUS_0)


def test_more_layouts_than_exact_search_falls_back_to_dp(monkeypatch):
    import proxies.mixing as mixing

    exact = optimize_mix(40, 20, *A4)
    assert len(set(exact.mixed)) == 2
    monkeypatch.setattr(mixing, "MAX_LAYOUTS", 1)
    fallback = optimize_mix(40, 20, *A4)
    assert (fallback.sheets, len(fallback.mixed)) == (exact.sheets, len(exact.mixed))
    assert list(fallback.mixed) == sorted(fallback.mixed, reverse=True)
