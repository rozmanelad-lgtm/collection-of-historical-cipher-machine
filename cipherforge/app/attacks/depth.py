"""Атака T5: несколько сообщений на одном ключе.

Отправитель зашифровал M сообщений (по умолчанию 3) одним ключом; у
индикатора — один основной ключ и разные группы-индикаторы (они стоят в
шифртексте, так что атакующий их видит). Универсальный отжиг подбирает
один ключ по сумме оценок всех расшифровок. Точность — по всем сообщениям.
"""

import numpy as np

from app.attacks.common import AttackResult, Timer
from app.attacks.sa_generic import run_universal
from app.lang.corpus import sample_heldout


def extra_messages(trial, data, count: int, rng) -> tuple[list, list]:
    """Ещё count сообщений тем же ключом: (шифртексты, открытые тексты)."""
    texts, plains = [], []
    for _ in range(count):
        plain = sample_heldout(data.corpus, len(trial.plaintext), rng).astype(np.int32)
        keys = trial.pipeline.new_message(trial.keys, rng)
        texts.append(trial.pipeline.encrypt(plain, keys))
        plains.append(plain)
    return texts, plains


def attack_t5(trial, data, settings, level, rng, boost=1.0):
    count = max(2, int(settings["attacks.T5.messages"]))
    with Timer() as timer:
        texts, plains = extra_messages(trial, data, count - 1, rng)
        texts, plains = [trial.ciphertext] + texts, [trial.plaintext] + plains
        keys, pipeline, _ = run_universal(trial, data, settings, level, rng, boost, texts=texts)
        hits = total = 0
        for text, plain in zip(texts, plains):
            guess = pipeline.decrypt(text, keys)
            n = min(len(guess), len(plain))
            hits += int(np.count_nonzero(guess[:n] == plain[:n]))
            total += len(plain)
    return AttackResult("T5", data.lang, True, hits / max(total, 1), timer.seconds,
                        extra={"messages": count})
