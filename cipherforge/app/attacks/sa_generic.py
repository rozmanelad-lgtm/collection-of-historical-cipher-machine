"""Универсальный отжиг (атака T2) на numba: подбор ключа всей цепочки.

Атакующий знает алгоритм (геном) и размеры секретных параметров, но не ключ.
Отжиг меняет ключ ходами из kernels.stage_move (мелкие шаги и крупные ходы
для перестановок), расшифровывает всю цепочку и оценивает результат
по n-граммам языка.
Начальная температура подбирается так, чтобы в начале принималась заданная
доля случайных ходов (по умолчанию 80 %): средний проигрыш ухудшающего хода
принимается с этой вероятностью (формула Киркпатрика). Охлаждение
геометрическое, до тысячной доли начальной температуры.

Тот же движок используют T3 (часть этапов закреплена), T4 (бонус за совпадение
с известным куском текста) и T5 (несколько сообщений на одном ключе).
"""

import numpy as np
from numba import njit

from app.attacks.common import (AttackResult, Timer, attacker_pipelines, flatten_texts, numba_seed,
                                sa_params)
from app.core.kernels import pipeline_decrypt, stage_move, stage_random_key
from app.lang.ngrams import accuracy, score_codes

PROBES = 100          # пробных ходов для подбора начальной температуры


@njit(cache=True)
def joint_score(texts, bounds, ops, params, keys, offsets, sizes, logp, lm_size, order,
                known_pos, known_vals, bonus):
    """Сумма оценок расшифровок всех сообщений + бонус за известный кусок (в первом)."""
    total = 0.0
    for t in range(bounds.shape[0] - 1):
        plain = pipeline_decrypt(texts[bounds[t]:bounds[t + 1]], ops, params, keys, offsets, sizes)
        total += score_codes(plain, logp, lm_size, order)
        if t == 0 and known_vals.shape[0] > 0:
            if known_pos >= 0:
                for j in range(known_vals.shape[0]):
                    if known_pos + j < plain.shape[0] and plain[known_pos + j] == known_vals[j]:
                        total += bonus
            else:                                   # место куска неизвестно — лучшее совпадение
                best = 0
                for start in range(plain.shape[0] - known_vals.shape[0] + 1):
                    hits = 0
                    for j in range(known_vals.shape[0]):
                        if plain[start + j] == known_vals[j]:
                            hits += 1
                    if hits > best:
                        best = hits
                total += bonus * best
    return total


@njit(cache=True)
def _pick_stage(mutable_idx, weights_cum):
    r = np.random.random() * weights_cum[-1]
    for i in range(weights_cum.shape[0]):
        if r < weights_cum[i]:
            return mutable_idx[i]
    return mutable_idx[-1]


@njit(cache=True)
def anneal(texts, bounds, ops, params, keys0, offsets, sizes, mutable, logp, lm_size, order,
           iterations, restarts, accept0, known_pos, known_vals, bonus, seed, randomize):
    """Возвращает (лучший ключ, лучшая оценка). mutable — какие этапы подбирать."""
    np.random.seed(seed)
    stages = ops.shape[0]
    count = 0
    for s in range(stages):
        if mutable[s]:
            count += 1
    mutable_idx = np.empty(count, np.int64)
    weights_cum = np.empty(count, np.float64)
    acc = 0.0
    k = 0
    for s in range(stages):
        if mutable[s]:
            mutable_idx[k] = s
            acc += max(1.0, np.log2(1.0 + offsets[s + 1] - offsets[s]))  # длинным ключам — больше ходов
            weights_cum[k] = acc
            k += 1
    best_keys = keys0.copy()
    best_score = -1e300
    if count == 0:
        best_score = joint_score(texts, bounds, ops, params, keys0, offsets, sizes, logp, lm_size,
                                 order, known_pos, known_vals, bonus)
        return best_keys, best_score
    for restart in range(restarts):
        keys = keys0.copy()
        if randomize:
            for s in range(stages):
                if mutable[s]:
                    stage_random_key(ops[s], params[s], keys[offsets[s]:offsets[s + 1]], sizes[s])
        current = joint_score(texts, bounds, ops, params, keys, offsets, sizes, logp, lm_size,
                              order, known_pos, known_vals, bonus)
        # Начальная температура (формула Киркпатрика): средний проигрыш случайного
        # ухудшающего хода принимается с вероятностью accept0 (по умолчанию 0,8).
        losses = np.empty(PROBES, np.float64)
        worse_n = 0
        for probe in range(PROBES):
            s = _pick_stage(mutable_idx, weights_cum)
            segment = keys[offsets[s]:offsets[s + 1]]
            backup = segment.copy()
            stage_move(ops[s], params[s], segment, sizes[s])
            trial = joint_score(texts, bounds, ops, params, keys, offsets, sizes, logp, lm_size,
                                order, known_pos, known_vals, bonus)
            if trial < current:
                losses[worse_n] = current - trial
                worse_n += 1
            segment[:] = backup
        t_start = (np.mean(losses[:worse_n]) / -np.log(accept0)) if worse_n > 0 else 1.0
        t_end = t_start * 1e-3
        ratio = t_end / t_start
        local_best = current
        local_keys = keys.copy()
        for it in range(iterations):
            temperature = t_start * ratio ** (it / iterations)
            s = _pick_stage(mutable_idx, weights_cum)
            segment = keys[offsets[s]:offsets[s + 1]]
            backup = segment.copy()
            stage_move(ops[s], params[s], segment, sizes[s])
            trial = joint_score(texts, bounds, ops, params, keys, offsets, sizes, logp, lm_size,
                                order, known_pos, known_vals, bonus)
            delta = trial - current
            if delta >= 0 or np.random.random() < np.exp(delta / temperature):
                current = trial
                if current > local_best:
                    local_best = current
                    local_keys[:] = keys
            else:
                segment[:] = backup
        if local_best > best_score:
            best_score = local_best
            best_keys = local_keys.copy()
    return best_keys, best_score


# ------------------------------------------------------------------ обвязка атаки T2

def run_universal(trial, data, settings, level, rng, boost=1.0, mutable=None, keys0=None,
                  texts=None, known=None, pipelines=None):
    """Отжиг по ключу цепочки; атакующий выбирает лучший вариант по своей оценке (n-граммы),
    точность считается потом по выбранному. Возвращает (ключ, цепочка, оценка)."""
    iterations, restarts = sa_params(settings, level, boost)
    candidates = pipelines or attacker_pipelines(trial, data, settings, level, rng, restarts)
    texts = texts if texts is not None else [trial.ciphertext]
    flat, bounds = flatten_texts(texts)
    known_pos, known_vals, bonus = known if known else (-1, np.zeros(0, np.int32), 0.0)
    best = (None, None, -np.inf)
    for pipeline in candidates:
        start = keys0 if keys0 is not None and pipeline is trial.pipeline else pipeline.random_key(rng)[0]
        mask = mutable if mutable is not None and pipeline is trial.pipeline \
            else np.ones(len(pipeline.specs), np.bool_)
        keys, score = anneal(flat, bounds, pipeline.ops, pipeline.params, start.astype(np.int32),
                             pipeline.offsets, pipeline.sizes, mask, data.model.logp, data.model.size,
                             data.model.order, iterations, restarts if len(candidates) == 1 else 1,
                             settings["attacks.sa_initial_accept"], known_pos, known_vals, bonus,
                             numba_seed(rng), True)
        if score > best[2]:
            best = (keys, pipeline, score)
    return best


def attack_t2(trial, data, settings, level, rng, boost=1.0):
    with Timer() as timer:
        keys, pipeline, _ = run_universal(trial, data, settings, level, rng, boost)
        guess = pipeline.decrypt(trial.ciphertext, keys)
    return AttackResult("T2", data.lang, True, accuracy(guess, trial.plaintext), timer.seconds)
