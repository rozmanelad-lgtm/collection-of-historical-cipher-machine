"""Общее для атак (SPEC.md, раздел 13): данные языка, испытание, результат.

Принцип Керкгоффса: атакующий знает весь алгоритм (геном), но не ключ.
Каждая атака возвращает точность (долю верно восстановленных символов),
время и флаг «применима». Неприменимая атака не считается пройденной.
Для каждой атаки — новый случайный ключ и новый отрывок из отложенной части
корпуса (отложенная часть никогда не используется для статистики).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from app.core.genome import OPS, Genome, LangContext, Pipeline, Stage, build_pipeline, make_context
from app.core.ops_classic import classic
from app.lang import registry
from app.lang.corpus import Corpus, sample_heldout
from app.lang.ngrams import LanguageModel

@dataclass
class LangData:
    lang: str
    corpus: Corpus
    model: LanguageModel
    ctx: LangContext


def lang_data(lang: str, settings) -> LangData:
    corpus, model = registry.prepare(lang, settings)
    return LangData(lang, corpus, model, make_context(lang, settings, model.unigram))


@dataclass
class Trial:
    """Тестовый материал: открытый текст, ключ, шифртекст."""

    genome: Genome
    pipeline: Pipeline
    plaintext: np.ndarray
    keys: np.ndarray
    materials: list
    ciphertext: np.ndarray


def make_trial(genome: Genome, data: LangData, length: int, rng: np.random.Generator,
               pipeline: Pipeline | None = None, plaintext: np.ndarray | None = None) -> Trial:
    pipeline = pipeline or build_pipeline(genome, data.ctx)
    if plaintext is None:
        plaintext = sample_heldout(data.corpus, length, rng).astype(np.int32)
    keys, materials = pipeline.random_key(rng)
    return Trial(genome, pipeline, plaintext, keys, materials, pipeline.encrypt(plaintext, keys))


@dataclass
class AttackResult:
    attack: str
    lang: str
    applicable: bool
    accuracy: float = 0.0
    seconds: float = 0.0
    note: str = ""
    extra: dict = field(default_factory=dict)


def not_applicable(attack: str, lang: str, why: str) -> AttackResult:
    return AttackResult(attack, lang, False, 0.0, 0.0, why)


def sa_params(settings, level: int, boost: float = 1.0) -> tuple[int, int]:
    """(итераций, рестартов) отжига для уровня лестницы; усиленная атака — в boost раз больше."""
    iterations = int(settings[f"ladder.l{level}.sa_iterations"] * boost)
    restarts = max(1, int(round(settings[f"ladder.l{level}.sa_restarts"] * boost)))
    return iterations, restarts


def numba_seed(rng: np.random.Generator) -> int:
    return int(rng.integers(0, 2**31 - 1))


def flatten_texts(texts: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    bounds = np.zeros(len(texts) + 1, dtype=np.int64)
    for i, text in enumerate(texts):
        bounds[i + 1] = bounds[i] + len(text)
    return np.concatenate(texts).astype(np.int32), bounds


def attacker_pipelines(trial: Trial, data: LangData, settings, level: int,
                       rng: np.random.Generator, count: int) -> list[Pipeline]:
    """Какие цепочки пробует атакующий. По умолчанию размеры секретных параметров
    известны (фора); если настройка их скрывает — перебор в пределах диапазонов."""
    if settings[f"ladder.l{level}.known_param_sizes"]:
        return [trial.pipeline]
    pipelines = []
    for _ in range(max(1, count)):
        stages = tuple(Stage(s.op, OPS[s.op].random_params(rng, data.ctx)) for s in trial.genome.stages)
        try:
            candidate = build_pipeline(Genome(stages, trial.genome.mode), data.ctx)
        except ValueError:
            continue
        if candidate.kinds[-1] == trial.pipeline.kinds[-1]:
            pipelines.append(candidate)
    return pipelines or [trial.pipeline]


class Timer:
    def __enter__(self):
        self.start = time.perf_counter()
        return self

    def __exit__(self, *exc):
        self.seconds = time.perf_counter() - self.start
        return False


CLASSIC = classic.CLASSIC_OPS     # чтобы операции были зарегистрированы до любой атаки
