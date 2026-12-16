"""MÉTODO PRINCIPAL v1.2 — DISEÑO DE COBERTURA + ANTI-POPULARIDAD.

Ninguna combinación tiene más probabilidad de salir que otra, así que este
método NO intenta adivinar números. Optimiza lo único que sí se puede mejorar:

  1. Cobertura: repartir los números entre los boletos (con el menor número
     posible de repetidos) para maximizar la probabilidad EXACTA de que al
     menos un boleto tenga 3+ aciertos. Se calcula sobre todos los resultados
     posibles, no por simulación.
  2. Anti-popularidad: entre los repartos equivalentes, elegir el que menos se
     parezca a lo que juega la mayoría (fechas, secuencias, ganadores
     recientes), para compartir menos un premio si se gana.

El análisis de patrones (índices, frecuencias, tendencias) queda como método
experimental: la prueba en vivo y la auditoría de equidad no mostraron que
aporte frente al azar.
"""
from __future__ import annotations

from functools import lru_cache
from math import comb

import numpy as np

from . import stats as st
from .config import PICK
from .popularity import popularity
from .validation import Draw

VERSION = "1.2.0"
MAX_TICKETS = 120
MAX_POPULARITY = 0.35


@lru_cache(maxsize=1)
def _membership() -> np.ndarray:
    """Matriz (todas las combinaciones posibles) × (números) con 1 si el número sale."""
    A = st.all_combinations().astype(np.int32)
    B = np.zeros((len(A), st.N + 1), dtype=np.int8)
    B[np.arange(len(A))[:, None], A] = 1
    return B


def _ticket_hits(ticket) -> np.ndarray:
    return _membership()[:, list(ticket)].sum(axis=1).astype(np.int8)


def line_probabilities() -> dict:
    """Probabilidad exacta de cada cantidad de aciertos para UN boleto."""
    total = comb(st.N, PICK)
    return {k: comb(PICK, k) * comb(st.N - PICK, PICK - k) / total for k in range(PICK + 1)}


def exact_probabilities(tickets) -> dict:
    """P(al menos un boleto con k+ aciertos), exacta sobre todos los resultados posibles."""
    best = np.zeros(len(_membership()), dtype=np.int8)
    for t in tickets:
        best = np.maximum(best, _ticket_hits(t))
    return {k: float((best >= k).mean()) for k in range(2, PICK + 1)}


def independent_reference(n: int) -> dict:
    """Referencia: n boletos elegidos al azar (aproximación de boletos independientes)."""
    lp = line_probabilities()
    return {k: 1 - (1 - sum(lp[j] for j in range(k, PICK + 1))) ** n for k in range(2, PICK + 1)}


def _longest_run(T: np.ndarray) -> np.ndarray:
    d = np.diff(np.sort(T, axis=1), axis=1) == 1
    best = np.ones(len(T), dtype=int)
    cur = np.ones(len(T), dtype=int)
    for j in range(d.shape[1]):
        cur = np.where(d[:, j], cur + 1, 1)
        best = np.maximum(best, cur)
    return best


def excluded(T: np.ndarray) -> np.ndarray:
    """Combinaciones que se descartan siempre por ser muy populares (mucha gente las juega):
    4 o más números corridos, todos pares o todos impares, o todos de una misma tabla (2 a 7).
    Descartarlas NO cambia la probabilidad de acertar: evita compartir el premio."""
    T = np.asarray(T, dtype=int)
    odd = st.odd_count(T)
    one_table = np.any([np.all(T % k == 0, axis=1) for k in range(2, 8)], axis=0)
    return (_longest_run(T) >= 4) | (odd == 0) | (odd == PICK) | one_table


def _structure_ok(T: np.ndarray, lo: float, hi: float) -> bool:
    odd = st.odd_count(T)
    s = st.combo_sum(T)
    return bool(((odd >= 2) & (odd <= 4)).all() and ((s >= lo) & (s <= hi)).all() and not excluded(T).any())


def recommend(history: list[Draw], n: int, seed: int = 20251001, iterations: int = 600) -> dict:
    if not 1 <= n <= MAX_TICKETS:
        raise ValueError(f"La cantidad de jugadas debe estar entre 1 y {MAX_TICKETS}.")
    rng = np.random.default_rng([int(seed), n, len(history)])
    recent = st.combos_array(history[-20:]) if history else None
    th = st.theoretical()
    lo, hi = th["suma_media"] - 1.5 * th["suma_std"], th["suma_media"] + 1.5 * th["suma_std"]
    nums = np.arange(st.NUM_MIN, st.NUM_MAX + 1)

    def pop_of(T):
        return popularity(np.sort(T, axis=1), recent)[0]

    if n * PICK <= st.N:
        # Boletos disjuntos: todos los repartos tienen la misma cobertura exacta;
        # se elige el de menor popularidad con estructura central.
        best = None
        for _ in range(30000 if n > 1 else 5000):
            T = np.sort(rng.permutation(nums)[: n * PICK].reshape(n, PICK), axis=1)
            if not _structure_ok(T, lo, hi):
                continue
            p = pop_of(T)
            key = (float(p.max()), float(p.mean()))
            if best is None or key < best[0]:
                best = (key, T)
        T = best[1]
    else:
        # Más boletos que números: se parte de bloques disjuntos y se mejora con búsqueda
        # local, aceptando un cambio solo si sube la probabilidad exacta de 3+ aciertos.
        blocks = []
        while len(blocks) < n:
            perm = rng.permutation(nums)
            for i in range(st.N // PICK):
                if len(blocks) < n:
                    blocks.append(np.sort(perm[i * PICK:(i + 1) * PICK]))
        T = np.array(blocks)
        H = np.stack([_ticket_hits(t) for t in T])
        cnt3 = (H >= 3).sum(axis=0).astype(np.int16)
        cur = float((cnt3 > 0).mean())
        for _ in range(iterations):
            i, j = rng.integers(n), rng.integers(PICK)
            choices = [x for x in nums if x not in T[i]]
            new_t = T[i].copy()
            new_t[j] = rng.choice(choices)
            new_t = np.sort(new_t)
            if any((new_t == T[k]).all() for k in range(n) if k != i):
                continue
            trial = T.copy()
            trial[i] = new_t
            if not _structure_ok(trial[i:i + 1], lo, hi) or pop_of(trial[i:i + 1])[0] > MAX_POPULARITY:
                continue
            h_new = _ticket_hits(new_t)
            c = cnt3 - (H[i] >= 3) + (h_new >= 3)
            val = float((c > 0).mean())
            if val > cur + 1e-12:
                T, H[i], cnt3, cur = trial, h_new, c.astype(np.int16), val
        # Reparación: ningún boleto puede quedar por encima del límite de popularidad
        # (los bloques iniciales no pasan por el filtro de la búsqueda local).
        for i in range(n):
            if pop_of(T[i:i + 1])[0] <= MAX_POPULARITY and _structure_ok(T[i:i + 1], lo, hi):
                continue
            best_fix = None
            for attempt in range(800):
                if attempt % 2:  # alterna: cambiar un número, o probar un boleto nuevo completo
                    new_t = np.sort(rng.choice(nums, PICK, replace=False))
                else:
                    new_t = T[i].copy()
                    new_t[rng.integers(PICK)] = rng.choice([x for x in nums if x not in T[i]])
                    new_t = np.sort(new_t)
                if any((new_t == T[k]).all() for k in range(n) if k != i):
                    continue
                if not _structure_ok(new_t[None], lo, hi) or pop_of(new_t[None])[0] > MAX_POPULARITY:
                    continue
                h_new = _ticket_hits(new_t)
                c = cnt3 - (H[i] >= 3) + (h_new >= 3)
                val = float((c > 0).mean())
                if best_fix is None or val > best_fix[0]:
                    best_fix = (val, new_t, h_new, c)
            if best_fix:
                T[i], H[i], cnt3 = best_fix[1], best_fix[2], best_fix[3].astype(np.int16)
    T = np.sort(T, axis=1)
    T = T[np.lexsort(T.T[::-1])]
    pop = pop_of(T)
    probs = exact_probabilities(T)
    ref = independent_reference(n)
    usage = np.bincount(T.ravel(), minlength=st.N + 1)[st.NUM_MIN:]
    overlap = (T[:, None, :, None] == T[None, :, None, :]).any(axis=3).sum(axis=2) if n > 1 else np.zeros((1, 1))
    iu = np.triu_indices(n, 1)
    return {
        "version": VERSION,
        "jugadas": [{"opcion": i + 1, "combinacion": [int(x) for x in t],
                     "texto": " — ".join(f"{int(x):02d}" for x in t),
                     "popularidad": round(float(p) * 100, 1)} for i, (t, p) in enumerate(zip(T, pop))],
        "probabilidades": {str(k): round(v * 100, 3) for k, v in probs.items()},
        "referencia_azar": {str(k): round(v * 100, 3) for k, v in ref.items()},
        "premio_mayor_1_en": int(round(comb(st.N, PICK) / n)),
        "numeros_cubiertos": int((usage > 0).sum()),
        "fuera_del_juego": [int(x) for x in nums[usage == 0]],
        "max_compartidos": int(overlap[iu].max()) if n > 1 else 0,
        "popularidad_promedio": round(float(pop.mean()) * 100, 1),
        "explicacion": ("Probabilidades exactas sobre las {:,} combinaciones posibles. El método reparte los números "
                        "entre los boletos y evita combinaciones populares; no predice qué números saldrán."
                        ).format(comb(st.N, PICK)),
    }
