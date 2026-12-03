"""Послойная атака T3 («разделяй и властвуй»).

1. Внешние перестановки — блок перестановок в конце цепочки. Посимвольная
   простая замена после них не мешает: она меняется с перестановкой местами.
   Их ключ подбирается отжигом по признаку, который не зависит от остальных
   слоёв: индекс совпадений пар соседних символов промежуточного текста.
   Простая замена внутри его не меняет, а неверная перестановка разрывает
   пары и снижает его.
2. Найденный ключ закрепляется, остальные этапы подбираются универсальным
   отжигом (как в T2). Если других этапов нет — доводка всего ключа по n-граммам.

Если внешних перестановок нет (в цепочке нет перестановок или они спрятаны
под другими слоями), атака неприменима.
"""

import numpy as np
from numba import njit

from app.attacks.common import AttackResult, Timer, attacker_pipelines, not_applicable, numba_seed, sa_params
from app.attacks.sa_generic import anneal
from app.core import kernels as K
from app.lang.ngrams import accuracy

TRANSPOSITION_OPS = (K.OP_COLUMNAR, K.OP_DISRUPTED, K.OP_ROUTE, K.OP_RAIL, K.OP_MYSZ, K.OP_GRID, K.OP_BLOCK,
                     K.OP_REVERSE, K.OP_SWAP)
COMMUTING_OPS = (K.OP_SUBST,)     # меняются местами с любой перестановкой


@njit(cache=True)
def pair_ic(text, size):
    """Нормированный индекс совпадений пар соседних символов (у случайного текста ≈ 1)."""
    counts = np.zeros(size * size, np.int64)
    n = 0
    for i in range(text.shape[0] - 1):
        a = text[i]
        b = text[i + 1]
        if 0 <= a < size and 0 <= b < size:
            counts[a * size + b] += 1
            n += 1
    if n < 2:
        return 0.0
    total = 0.0
    for c in range(size * size):
        total += counts[c] * (counts[c] - 1)
    return total / (n * (n - 1)) * size * size


@njit(cache=True)
def pair_anneal(ct, ops, params, keys0, offsets, sizes, size, iterations, restarts, accept0, seed):
    """Отжиг ключа блока перестановок по pair_ic. Возвращает (ключ, оценка)."""
    np.random.seed(seed)
    stages = ops.shape[0]
    best_keys = keys0.copy()
    best_score = -1e300
    for restart in range(restarts):
        keys = keys0.copy()
        for s in range(stages):
            K.stage_random_key(ops[s], params[s], keys[offsets[s]:offsets[s + 1]], sizes[s])
        current = pair_ic(K.pipeline_decrypt(ct, ops, params, keys, offsets, sizes), size)
        worse_sum, worse_n = 0.0, 0
        for probe in range(60):
            s = np.random.randint(stages)
            segment = keys[offsets[s]:offsets[s + 1]]
            backup = segment.copy()
            K.stage_move(ops[s], params[s], segment, sizes[s])
            trial = pair_ic(K.pipeline_decrypt(ct, ops, params, keys, offsets, sizes), size)
            if trial < current:
                worse_sum += current - trial
                worse_n += 1
            segment[:] = backup
        t_start = (worse_sum / worse_n) / -np.log(accept0) if worse_n > 0 else 1.0
        local_best = current
        local_keys = keys.copy()
        for it in range(iterations):
            temperature = t_start * 1e-3 ** (it / iterations)
            s = np.random.randint(stages)
            segment = keys[offsets[s]:offsets[s + 1]]
            backup = segment.copy()
            K.stage_move(ops[s], params[s], segment, sizes[s])
            trial = pair_ic(K.pipeline_decrypt(ct, ops, params, keys, offsets, sizes), size)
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


def outer_block(pipeline) -> tuple[int, int] | None:
    """Этапы [начало, конец) внешнего блока перестановок или None."""
    ops = [int(op) for op in pipeline.ops]
    j = len(ops) - 1
    while j >= 0 and ops[j] in COMMUTING_OPS:
        j -= 1
    if j < 0 or ops[j] not in TRANSPOSITION_OPS:
        return None
    end = j + 1
    while j >= 0 and ops[j] in TRANSPOSITION_OPS:
        j -= 1
    return j + 1, end


def solve_layers(pipeline, trial, data, settings, level, rng, boost=1.0):
    """Обе фазы для одной цепочки атакующего. Возвращает (ключ, оценка по n-граммам)."""
    iterations, restarts = sa_params(settings, level, boost)
    accept0 = settings["attacks.sa_initial_accept"]
    start, end = outer_block(pipeline)
    keys = pipeline.random_key(rng)[0]
    base = int(pipeline.offsets[start])
    sub_offsets = (pipeline.offsets[start:end + 1] - base).astype(np.int32)
    block_keys, _ = pair_anneal(trial.ciphertext.astype(np.int32), pipeline.ops[start:end],
                                pipeline.params[start:end], keys[base:int(pipeline.offsets[end])].copy(),
                                sub_offsets, pipeline.sizes[start:end + 1], int(pipeline.sizes[start]),
                                iterations, restarts, accept0, numba_seed(rng))
    keys[base:int(pipeline.offsets[end])] = block_keys
    mutable = np.ones(len(pipeline.specs), np.bool_)
    mutable[start:end] = False
    randomize = bool(mutable.any())
    if not randomize:                       # других этапов нет — доводка всего ключа
        mutable[:] = True
    flat = trial.ciphertext.astype(np.int32)
    bounds = np.array([0, len(flat)], np.int64)
    return anneal(flat, bounds, pipeline.ops, pipeline.params, keys, pipeline.offsets, pipeline.sizes,
                  mutable, data.model.logp, data.model.size, data.model.order, iterations, restarts,
                  accept0, -1, np.zeros(0, np.int32), 0.0, numba_seed(rng), randomize)


def attack_t3(trial, data, settings, level, rng, boost=1.0):
    if outer_block(trial.pipeline) is None:
        return not_applicable("T3", data.lang, "нет внешних перестановок")
    with Timer() as timer:
        _, restarts = sa_params(settings, level, boost)
        best = (None, None, -np.inf)
        for pipeline in attacker_pipelines(trial, data, settings, level, rng, restarts):
            if outer_block(pipeline) is None:
                continue
            keys, score = solve_layers(pipeline, trial, data, settings, level, rng, boost)
            if score > best[2]:
                best = (keys, pipeline, score)
        keys, pipeline, _ = best
        guess = pipeline.decrypt(trial.ciphertext, keys)
    return AttackResult("T3", data.lang, True, accuracy(guess, trial.plaintext), timer.seconds)
