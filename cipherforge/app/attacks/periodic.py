"""Атака T6: периодическая (метод Фридмана и Касиски).

Период берётся из проверки C2 (индекс совпадений каждого k-го символа). Если
период не найден, атака неприменима. Как и T1, атака нужна, когда длина
шифртекста равна длине открытого текста. Дальше две модели шифра:

  * сдвиги: у каждого k-го символа свой сдвиг алфавита (p = c − k, как у
    Виженера, или p = k − c, как у Бофора). Сдвиги столбцов подбираются по
    частотам, затем доводятся по n-граммам (перебор сдвига каждого столбца,
    пока оценка растёт);
  * общая периодическая замена: у каждого столбца своя замена, начало —
    лучшая из моделей по частотам, доводка отжигом.

Общая модель гибче и на коротком тексте может «подогнать» правдоподобную
бессмыслицу. Поэтому она выбирается, только если её оценка лучше оценки
сдвигов больше чем на цену её свободы: период · (ln M! − ln M) (принцип
минимальной длины описания).
"""

import math

import numpy as np
from numba import njit

from app.attacks.checks import check_period
from app.attacks.common import AttackResult, Timer, not_applicable
from app.attacks.mono import apply_map, frequency_map, letter_order, solve_substitution
from app.lang.ngrams import accuracy, score_codes


@njit(cache=True)
def shifts_to_map(shifts, size, reflect):
    mapping = np.empty((shifts.shape[0], size), np.int32)
    for j in range(shifts.shape[0]):
        for c in range(size):
            mapping[j, c] = (shifts[j] - c) % size if reflect else (c - shifts[j]) % size
    return mapping


@njit(cache=True)
def frequency_shifts(ct, size, period, log_unigram, reflect):
    """Сдвиг каждого столбца, при котором частоты лучше всего похожи на язык."""
    shifts = np.zeros(period, np.int32)
    for j in range(period):
        counts = np.zeros(size, np.int64)
        for i in range(j, ct.shape[0], period):
            if 0 <= ct[i] < size:
                counts[ct[i]] += 1
        best = -1e300
        for k in range(size):
            fit = 0.0
            for c in range(size):
                p = (k - c) % size if reflect else (c - k) % size
                fit += counts[c] * log_unigram[p]
            if fit > best:
                best = fit
                shifts[j] = k
    return shifts


@njit(cache=True)
def refine_shifts(ct, shifts, size, reflect, logp, lm_size, order):
    """Перебор сдвига каждого столбца по n-граммам, пока оценка растёт."""
    shifts = shifts.copy()
    best = score_codes(apply_map(ct, shifts_to_map(shifts, size, reflect), shifts.shape[0]),
                       logp, lm_size, order)
    for sweep in range(10):
        improved = False
        for j in range(shifts.shape[0]):
            keep = shifts[j]
            for k in range(size):
                if k == keep:
                    continue
                shifts[j] = k
                value = score_codes(apply_map(ct, shifts_to_map(shifts, size, reflect), shifts.shape[0]),
                                    logp, lm_size, order)
                if value > best:
                    best = value
                    keep = k
                    improved = True
            shifts[j] = keep
        if not improved:
            break
    return shifts, best


def attack_t6(trial, data, settings, level, rng, boost=1.0):
    ct = trial.ciphertext.astype(np.int32)
    if len(ct) != len(trial.plaintext):
        return not_applicable("T6", data.lang, "длина шифртекста не равна длине открытого текста")
    ct_size = int(trial.pipeline.sizes[-1])
    _, period = check_period(ct, ct_size, settings["checks.C2.max_period"], settings["checks.C2.z_threshold"],
                             rng)
    if period == 0:
        return not_applicable("T6", data.lang, "проверка C2 не нашла период")
    model = data.model
    with Timer() as timer:
        candidates = [frequency_map(ct, ct_size, period, letter_order(model))]
        shift_best = None
        if ct_size == model.size:
            log_unigram = np.log(model.unigram + 1e-9)
            for reflect in (False, True):
                shifts = frequency_shifts(ct, ct_size, period, log_unigram, reflect)
                shifts, value = refine_shifts(ct, shifts, ct_size, reflect, model.logp, model.size, model.order)
                mapping = shifts_to_map(shifts, ct_size, reflect)
                candidates.append(mapping)
                if shift_best is None or value > shift_best[1]:
                    shift_best = (mapping, value)

        def value_of(mapping):
            return score_codes(apply_map(ct, mapping, period), model.logp, model.size, model.order)

        start = max(candidates, key=value_of)
        general, general_value = solve_substitution(ct, ct_size, period, start, model, settings, level,
                                                    rng, boost)
        chosen, model_name = general, "общая замена"
        if shift_best is not None:
            price = period * (math.lgamma(ct_size + 1) - math.log(ct_size))
            if general_value - shift_best[1] <= price:
                chosen, model_name = shift_best[0], "сдвиги"
        guess = apply_map(ct, chosen, period)
    return AttackResult("T6", data.lang, True, accuracy(guess, trial.plaintext), timer.seconds,
                        extra={"period": period, "model": model_name})
