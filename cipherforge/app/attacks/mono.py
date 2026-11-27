"""Подбор простой замены отжигом (атака T1; с периодом — основа атаки T6).

Атакующий делает вид, что весь шифр — простая замена «символ шифртекста →
буква» (при периоде k — своя замена для каждого k-го символа), и подбирает её
по n-граммам языка. Начало — по частотам, дальше отжиг. Если символов
шифртекста столько же, сколько букв, замена взаимно однозначная (ходы —
обмен двух букв); иначе разрешено нескольким символам означать одну букву.
"""

import numpy as np
from numba import njit

from app.attacks.common import AttackResult, Timer, not_applicable, numba_seed, sa_params
from app.lang.ngrams import accuracy, score_codes


@njit(cache=True)
def apply_map(ct, mapping, period):
    out = np.empty(ct.shape[0], np.int32)
    for i in range(ct.shape[0]):
        c = ct[i]
        out[i] = mapping[i % period, c] if 0 <= c < mapping.shape[1] else -1
    return out


@njit(cache=True)
def frequency_map(ct, ct_size, period, letter_order):
    """Начальная замена: в каждом столбце частые символы → частые буквы языка."""
    mapping = np.zeros((period, ct_size), np.int32)
    for j in range(period):
        counts = np.zeros(ct_size, np.int64)
        for i in range(j, ct.shape[0], period):
            if 0 <= ct[i] < ct_size:
                counts[ct[i]] += 1
        order = np.argsort(-counts)
        for rank in range(ct_size):
            mapping[j, order[rank]] = letter_order[rank % letter_order.shape[0]]
    return mapping


@njit(cache=True)
def _map_move(mapping, period, ct_size, lm_size, bijective):
    """Ход отжига по замене; возвращает (столбец, a, старое a, b, старое b), b = −1 — без обмена."""
    j = np.random.randint(period)
    a = np.random.randint(ct_size)
    old_a = mapping[j, a]
    if bijective or np.random.random() < 0.8:          # обмен двух замен
        b = np.random.randint(ct_size - 1)
        if b >= a:
            b += 1
        old_b = mapping[j, b]
        mapping[j, a] = old_b
        mapping[j, b] = old_a
        return j, a, old_a, b, old_b
    mapping[j, a] = np.random.randint(lm_size)          # один символ — на другую букву
    return j, a, old_a, -1, 0


@njit(cache=True)
def mono_anneal(ct, ct_size, period, start_map, logp, lm_size, order, iterations, restarts,
                accept0, seed, bijective):
    np.random.seed(seed)
    best_map = start_map.copy()
    best_score = score_codes(apply_map(ct, best_map, period), logp, lm_size, order)
    if ct_size < 2:
        return best_map, best_score
    for restart in range(restarts):
        mapping = start_map.copy()
        if restart > 0:                              # следующие попытки — с перемешанного начала
            for j in range(period):
                for t in range(ct_size):
                    a = np.random.randint(ct_size)
                    tmp = mapping[j, t]
                    mapping[j, t] = mapping[j, a]
                    mapping[j, a] = tmp
        current = score_codes(apply_map(ct, mapping, period), logp, lm_size, order)
        worse_sum, worse_n = 0.0, 0
        for probe in range(60):
            j, a, old_a, b, old_b = _map_move(mapping, period, ct_size, lm_size, bijective)
            trial = score_codes(apply_map(ct, mapping, period), logp, lm_size, order)
            if trial < current:
                worse_sum += current - trial
                worse_n += 1
            mapping[j, a] = old_a
            if b >= 0:
                mapping[j, b] = old_b
        t_start = (worse_sum / worse_n) / -np.log(accept0) if worse_n > 0 else 1.0
        local_best, local_map = current, mapping.copy()
        for it in range(iterations):
            temperature = t_start * 1e-3 ** (it / iterations)
            j, a, old_a, b, old_b = _map_move(mapping, period, ct_size, lm_size, bijective)
            trial = score_codes(apply_map(ct, mapping, period), logp, lm_size, order)
            delta = trial - current
            if delta >= 0 or np.random.random() < np.exp(delta / temperature):
                current = trial
                if current > local_best:
                    local_best = current
                    local_map[:, :] = mapping
            else:
                mapping[j, a] = old_a
                if b >= 0:
                    mapping[j, b] = old_b
        if local_best > best_score:
            best_score = local_best
            best_map = local_map.copy()
    return best_map, best_score


# ------------------------------------------------------------------ обвязка атаки T1

def letter_order(model) -> np.ndarray:
    return np.argsort(-model.unigram).astype(np.int32)


def solve_substitution(ct, ct_size, period, start, model, settings, level, rng, boost=1.0):
    """Отжиг периодической замены из начальной; (замена, оценка)."""
    iterations, restarts = sa_params(settings, level, boost)
    return mono_anneal(ct, ct_size, period, start, model.logp, model.size, model.order, iterations,
                       restarts, settings["attacks.sa_initial_accept"], numba_seed(rng),
                       ct_size == model.size)


def attack_t1(trial, data, settings, level, rng, boost=1.0):
    if len(trial.ciphertext) != len(trial.plaintext):
        return not_applicable("T1", data.lang, "длина шифртекста не равна длине открытого текста")
    with Timer() as timer:
        ct = trial.ciphertext.astype(np.int32)
        ct_size = int(trial.pipeline.sizes[-1])
        start = frequency_map(ct, ct_size, 1, letter_order(data.model))
        mapping, _ = solve_substitution(ct, ct_size, 1, start, data.model, settings, level, rng, boost)
        guess = apply_map(ct, mapping, 1)
    return AttackResult("T1", data.lang, True, accuracy(guess, trial.plaintext), timer.seconds)
