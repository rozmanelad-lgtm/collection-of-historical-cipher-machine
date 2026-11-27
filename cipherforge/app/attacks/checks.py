"""Проверки C1–C6 (SPEC.md, раздел 12): дешёвые тесты шифртекста и ключа.

Каждая проверка даёт оценку s ∈ [0, 1]: 1 — по этому признаку шифртекст
неотличим от случайного.

  C1 индекс совпадений: нормированный индекс (IC · размер алфавита; у случайного
     текста ≈ 1) сравнивается с языковым: s = clip((e_яз − e_шт)/(e_яз − 1), 0, 1).
  C2 периодичность: для k = 2…N (в столбце не меньше 10 символов) — средний
     индекс совпадений столбцов (каждого k-го символа) против того же текста,
     перемешанного случайно (40 раз): z = (наблюдаемое − среднее) /
     стандартное отклонение. Перемешивание учитывает неравномерность частот
     символов. Так как проверяется много периодов сразу, z пересчитывается
     с поправкой Бонферрони (иначе случайные всплески давали бы ложные
     периоды). Если наибольшая такая z выше порога,
     s = max(0, 1 − (z − порог)/порог); её период — для атаки T6.
  C3 повторы n-грамм (Касиски): пары одинаковых n-грамм против ожидаемого для
     случайного текста той же длины: s = min(1, ожидаемое/наблюдаемое).
  C4 гладкость ключа: верный ключ портится на 1, 2, 4 мелких шага, текст
     расшифровывается; s = 1 − наибольшая нормированная точность.
  C5 рассеивание: меняется одна буква открытого текста, s — доля изменившегося
     шифртекста.
  C6 размер ключа: s = clip(биты / N, 0, 1).
"""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
from numba import njit

from app.core.kernels import stage_neighbor
from app.lang.ngrams import accuracy, normalized_accuracy

PERIOD_SHUFFLES = 40      # сколько раз перемешивать текст в проверке C2
MIN_COLUMN = 10           # C2: в столбце не меньше стольких символов


@njit(cache=True)
def normalized_ic(codes, size, start, step):
    counts = np.zeros(size, np.int64)
    n = 0
    for i in range(start, codes.shape[0], step):
        c = codes[i]
        if 0 <= c < size:
            counts[c] += 1
            n += 1
    if n < 2:
        return 1.0
    total = 0.0
    for c in range(size):
        total += counts[c] * (counts[c] - 1)
    return total / (n * (n - 1)) * size


def check_ic(ct: np.ndarray, size: int, language_ic: float, letters: int) -> float:
    e_lang = language_ic * letters
    e_ct = normalized_ic(ct, size, 0, 1)
    if e_lang <= 1.0:
        return 1.0
    return float(min(1.0, max(0.0, (e_lang - e_ct) / (e_lang - 1.0))))


@njit(cache=True)
def mean_column_ic(codes, size, k):
    total = 0.0
    for j in range(k):
        total += normalized_ic(codes, size, j, k)
    return total / k


@njit(cache=True)
def period_z(codes, size, max_period, shuffles, seed):
    """z-оценки периодов 2…max_period (по индексу; для слишком длинных периодов — 0)."""
    np.random.seed(seed)
    kmax = min(max_period, codes.shape[0] // MIN_COLUMN)
    z = np.zeros(max(kmax, 1) + 1)
    if kmax < 2:
        return z
    observed = np.zeros(kmax + 1)
    for k in range(2, kmax + 1):
        observed[k] = mean_column_ic(codes, size, k)
    sums = np.zeros(kmax + 1)
    squares = np.zeros(kmax + 1)
    work = codes.copy()
    for r in range(shuffles):
        np.random.shuffle(work)
        for k in range(2, kmax + 1):
            v = mean_column_ic(work, size, k)
            sums[k] += v
            squares[k] += v * v
    for k in range(2, kmax + 1):
        mean = sums[k] / shuffles
        var = squares[k] / shuffles - mean * mean
        z[k] = (observed[k] - mean) / np.sqrt(var) if var > 1e-12 else 0.0
    return z


def familywise_z(z: float, tests: int) -> float:
    """z-оценка с поправкой Бонферрони: p = tests · P(Z > z), обратно в z."""
    if z <= 0:
        return 0.0
    p = min(0.5, max(tests * 0.5 * math.erfc(z / math.sqrt(2.0)), 1e-300))
    return -NormalDist().inv_cdf(p)


def check_period(ct: np.ndarray, size: int, max_period: int, threshold: float,
                 rng: np.random.Generator) -> tuple[float, int]:
    """(оценка, найденный период или 0)."""
    z = period_z(np.asarray(ct, dtype=np.int32), size, max_period, PERIOD_SHUFFLES,
                 int(rng.integers(0, 2**31 - 1)))
    best_k = int(np.argmax(z))
    best_z = familywise_z(float(z[best_k]), max(1, len(z) - 2))
    if best_z <= threshold:
        return 1.0, 0
    return float(max(0.0, 1.0 - (best_z - threshold) / threshold)), best_k


def check_repeats(ct: np.ndarray, size: int, n: int = 3) -> float:
    if len(ct) < n + 1:
        return 1.0
    windows = len(ct) - n + 1
    index = np.zeros(windows, dtype=np.int64)
    for j in range(n):
        index = index * size + ct[j:j + windows].astype(np.int64)
    _, counts = np.unique(index, return_counts=True)
    observed = float(np.sum(counts * (counts - 1) / 2))
    expected = windows * (windows - 1) / 2 / float(size) ** n
    if observed <= expected or observed == 0:
        return 1.0
    return float(min(1.0, expected / observed))


def check_smoothness(pipeline, keys, ct, plaintext, baseline, steps, rng, trials: int = 3) -> float:
    worst = 0.0
    for count in steps:
        for _ in range(trials):
            spoiled = keys.copy()
            for _ in range(count):
                s = int(rng.integers(0, len(pipeline.specs)))
                segment = spoiled[pipeline.offsets[s]:pipeline.offsets[s + 1]]
                if len(segment):
                    stage_neighbor(pipeline.ops[s], pipeline.params[s], segment, pipeline.sizes[s])
            guess = pipeline.decrypt(ct, spoiled)
            worst = max(worst, normalized_accuracy(accuracy(guess, plaintext), baseline))
    return 1.0 - worst


def check_diffusion(pipeline, keys, plaintext, rng, trials: int = 5) -> float:
    base = pipeline.encrypt(plaintext, keys)
    fractions = []
    for _ in range(trials):
        changed = plaintext.copy()
        i = int(rng.integers(0, len(changed)))
        changed[i] = (changed[i] + int(rng.integers(1, pipeline.ctx.size))) % pipeline.ctx.size
        other = pipeline.encrypt(changed, keys)
        n = min(len(base), len(other))
        differ = int(np.count_nonzero(base[:n] != other[:n])) + abs(len(base) - len(other))
        fractions.append(differ / max(len(base), 1))
    return float(np.mean(fractions))


def check_key_size(bits: float, full_bits: float) -> float:
    return float(min(1.0, max(0.0, bits / full_bits)))


def run_checks(trial, data, settings, rng) -> dict:
    """Все включённые проверки для одного испытания: {код: оценка}, плюс найденный период."""
    pipeline, ct = trial.pipeline, trial.ciphertext
    size = int(pipeline.sizes[-1])
    result = {}
    if settings["checks.C1.enabled"]:
        result["C1"] = check_ic(ct, size, data.model.baseline, data.ctx.size)
    score, period = check_period(ct, size, settings["checks.C2.max_period"], settings["checks.C2.z_threshold"],
                                 rng)
    if settings["checks.C2.enabled"]:
        result["C2"] = score
    result["period"] = period
    if settings["checks.C3.enabled"]:
        result["C3"] = check_repeats(ct, size, settings["checks.C3.ngram"])
    if settings["checks.C4.enabled"]:
        result["C4"] = check_smoothness(pipeline, trial.keys, ct, trial.plaintext, data.model.baseline,
                                        settings["checks.C4.steps"], rng)
    if settings["checks.C5.enabled"]:
        result["C5"] = check_diffusion(pipeline, trial.keys, trial.plaintext, rng)
    if settings["checks.C6.enabled"]:
        result["C6"] = check_key_size(pipeline.keyspace_bits(), settings["checks.C6.full_bits"])
    return result


def weighted_checks(scores: dict, settings) -> float:
    """Σ w_c · s_c по включённым проверкам (веса нормируются)."""
    total, weights = 0.0, 0.0
    for code in ("C1", "C2", "C3", "C4", "C5", "C6"):
        if code in scores:
            w = settings[f"checks.{code}.weight"]
            total += w * scores[code]
            weights += w
    return total / weights if weights > 0 else 0.0
