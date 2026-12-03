"""Полный перебор (атака T7): все ключи, если секретное пространство не больше 2^N.

Перебираются ключи операций с небольшим пространством: перестановки столбцов
(ширина до 10), маршрут, сдвиг зигзага, номера Мышковского, короткие сдвиги
Виженера и автоключа, цифровые затравки, основной ключ индикатора. Если в
цепочке есть операция с большим ключом (смешанный алфавит и т. п.), атака
неприменима.
"""

import numpy as np
from numba import njit

from app.attacks.common import AttackResult, Timer, not_applicable
from app.core import kernels as K
from app.lang.ngrams import accuracy, score_codes


def stage_space(op: int, params, key_length: int, m_in: int) -> int:
    """Число ключей этапа для перебора; −1 — слишком много или не перебирается."""
    if op in (K.OP_COLUMNAR, K.OP_DISRUPTED, K.OP_GRID, K.OP_BLOCK):
        return int(np.prod(np.arange(1, key_length + 1, dtype=np.float64))) if key_length <= 12 else -1
    if op == K.OP_REVERSE:
        return 1
    if op == K.OP_SWAP:
        return 2 ** key_length if key_length <= 20 else -1
    if op == K.OP_NULLS:
        return 7
    if op == K.OP_ADD:
        if params[1] == 4:
            return m_in * m_in
        return m_in ** key_length if key_length <= 6 else -1
    if op == K.OP_ROUTE:
        return K.ROUTES
    if op == K.OP_RAIL:
        return 2 * (int(params[0]) - 1)
    if op == K.OP_MYSZ:
        return key_length ** key_length if key_length <= 8 else -1
    if op in (K.OP_VIG, K.OP_AUTOKEY):
        return m_in ** key_length if key_length <= 6 else -1
    if op == K.OP_GAMMA:
        return m_in ** key_length if m_in ** key_length <= 2 ** 30 else -1
    if op == K.OP_INDICATOR:
        main = int(params[0])
        return m_in ** main if main <= 6 else -1
    return -1


@njit(cache=True)
def _key_from_index(op, p, key, index, m_in):
    n = key.shape[0]
    if op == K.OP_COLUMNAR or op == K.OP_DISRUPTED or op == K.OP_GRID or op == K.OP_BLOCK:  # по номеру
        pool = np.arange(n).astype(np.int32)
        size = n
        for i in range(n):
            f = 1
            for t in range(2, size):
                f *= t
            pick = index // f
            index = index % f
            key[i] = pool[pick]
            for t in range(pick, size - 1):
                pool[t] = pool[t + 1]
            size -= 1
    elif op == K.OP_ROUTE or op == K.OP_RAIL:
        key[0] = index
    elif op == K.OP_MYSZ:
        for i in range(n):
            key[i] = index % n
            index //= n
    elif op == K.OP_VIG or op == K.OP_AUTOKEY:
        for i in range(n):
            key[i] = index % m_in
            index //= m_in
    elif op == K.OP_GAMMA or op == K.OP_ADD:
        for i in range(n):
            key[i] = index % m_in
            index //= m_in
    elif op == K.OP_SWAP:
        for i in range(n):
            key[i] = index % 2
            index //= 2
    elif op == K.OP_NULLS:
        key[0] = 3 + index
    elif op == K.OP_INDICATOR:
        for i in range(p[0]):
            key[i] = index % m_in
            index //= m_in


@njit(cache=True)
def _set_keys(index, ops, params, keys, offsets, sizes, spaces):
    rest = index
    for s in range(ops.shape[0]):
        _key_from_index(ops[s], params[s], keys[offsets[s]:offsets[s + 1]], rest % spaces[s], sizes[s])
        rest //= spaces[s]


@njit(cache=True)
def brute_force(ct, ops, params, keys0, offsets, sizes, spaces, total, logp, lm_size, order):
    """Все ключи по порядку; (лучший по n-граммам ключ, его оценка)."""
    keys = keys0.copy()
    best = keys0.copy()
    best_score = -1e300
    for index in range(total):
        _set_keys(index, ops, params, keys, offsets, sizes, spaces)
        value = score_codes(K.pipeline_decrypt(ct, ops, params, keys, offsets, sizes), logp, lm_size, order)
        if value > best_score:
            best_score = value
            best[:] = keys
    return best, best_score


# ------------------------------------------------------------------ обвязка атаки T7

def stage_spaces(pipeline) -> tuple[list[int], str]:
    """Число ключей каждого этапа; при неперебираемом этапе — ([], его операция)."""
    spaces = []
    for i in range(len(pipeline.specs)):
        space = stage_space(int(pipeline.ops[i]), pipeline.params[i],
                            int(pipeline.offsets[i + 1] - pipeline.offsets[i]), int(pipeline.sizes[i]))
        if space < 0:
            return [], pipeline.genome.stages[i].op
        spaces.append(space)
    return spaces, ""


def brute_force_total(pipeline) -> float:
    """Сколько ключей перебирать (−1 — перебор невозможен)."""
    spaces, _ = stage_spaces(pipeline)
    return float(np.prod(np.asarray(spaces, dtype=np.float64))) if spaces else -1.0


def attack_t7(trial, data, settings, level, rng, boost=1.0):
    p = trial.pipeline
    spaces, blocker = stage_spaces(p)
    if not spaces:
        return not_applicable("T7", data.lang, f"у этапа {blocker} слишком много ключей")
    total = int(np.prod(np.asarray(spaces, dtype=np.float64)))
    if total > 2 ** settings["attacks.T7.max_keyspace_bits"]:
        return not_applicable("T7", data.lang, f"ключей больше 2^{settings['attacks.T7.max_keyspace_bits']}")
    with Timer() as timer:
        keys, _ = brute_force(trial.ciphertext.astype(np.int32), p.ops, p.params, p.random_key(rng)[0],
                              p.offsets, p.sizes, np.asarray(spaces, np.int64), total,
                              data.model.logp, data.model.size, data.model.order)
        guess = p.decrypt(trial.ciphertext, keys)
    return AttackResult("T7", data.lang, True, accuracy(guess, trial.plaintext), timer.seconds,
                        extra={"keys_tried": total})
