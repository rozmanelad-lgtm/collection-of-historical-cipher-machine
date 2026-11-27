"""Атака T4: известный кусок открытого текста.

Атакующий знает c букв (по умолчанию 20) в известном месте сообщения
(настройка: место неизвестно — тогда засчитывается лучшее совпадение по всем
позициям). Универсальный отжиг получает бонус за каждую совпавшую букву.
Точность считается без учёта известного куска.
"""

import numpy as np

from app.attacks.common import AttackResult, Timer
from app.attacks.sa_generic import run_universal


def known_piece(trial, settings, rng) -> tuple[int, np.ndarray]:
    """(начало, буквы) известного куска внутри открытого текста."""
    n = len(trial.plaintext)
    c = max(1, min(int(settings["attacks.T4.known_length"]), n - 1))
    start = int(rng.integers(0, n - c + 1))
    return start, trial.plaintext[start:start + c].astype(np.int32)


def accuracy_outside(guess: np.ndarray, truth: np.ndarray, start: int, length: int) -> float:
    """Доля верных символов вне известного куска."""
    mask = np.ones(len(truth), dtype=bool)
    mask[start:start + length] = False
    if not mask.any():
        return 0.0
    n = min(len(guess), len(truth))
    hits = np.zeros(len(truth), dtype=bool)
    hits[:n] = guess[:n] == truth[:n]
    return float(np.count_nonzero(hits & mask)) / int(np.count_nonzero(mask))


def attack_t4(trial, data, settings, level, rng, boost=1.0):
    start, piece = known_piece(trial, settings, rng)
    position = start if settings["attacks.T4.position_known"] else -1
    with Timer() as timer:
        keys, pipeline, _ = run_universal(trial, data, settings, level, rng, boost,
                                          known=(position, piece, float(settings["attacks.T4.bonus"])))
        guess = pipeline.decrypt(trial.ciphertext, keys)
    return AttackResult("T4", data.lang, True, accuracy_outside(guess, trial.plaintext, start, len(piece)),
                        timer.seconds, extra={"known": len(piece), "position_known": position >= 0})
