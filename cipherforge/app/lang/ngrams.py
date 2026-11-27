"""Языковые модели (SPEC.md, раздел 7): логарифмы вероятностей n-грамм.

Для n = 1…4 (и до 5, если атаки настроены на 5-граммы) считаются частоты по
статистической части корпуса, сглаживание add-k: p = (count + k) / (всего + k·Mⁿ).
Нижний порог — это вероятность невстреченной n-граммы k / (всего + k·Mⁿ).
Таблицы хранятся в float32 и кешируются в cache/ с хешем корпуса и настроек.
Базовая линия случайного совпадения b = Σ p(x)².
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
from numba import njit

from app import paths
from app.lang.corpus import Corpus

CACHE_VERSION = 1


@dataclass
class LanguageModel:
    lang: str
    size: int                          # M — число символов алфавита
    order: int                         # длина n-грамм для атак
    tables: dict                       # n → плоский массив logp длины Mⁿ (float32)
    unigram: np.ndarray                # вероятности символов
    baseline: float                    # b = Σ p(x)²
    digest: str

    @property
    def logp(self) -> np.ndarray:
        """Таблица для атак (n = order)."""
        return self.tables[self.order]


def ngram_counts(codes: np.ndarray, size: int, n: int) -> np.ndarray:
    """Частоты всех n-грамм: индекс n-граммы = Σ x[i+j]·M^(n−1−j)."""
    if len(codes) < n:
        return np.zeros(size ** n, dtype=np.int64)
    windows = len(codes) - n + 1
    index = np.zeros(windows, dtype=np.int64)
    for j in range(n):
        index = index * size + codes[j:j + windows].astype(np.int64)
    return np.bincount(index, minlength=size ** n)


def build_tables(codes: np.ndarray, size: int, max_n: int, k: float) -> tuple[dict, np.ndarray]:
    tables = {}
    unigram = None
    for n in range(1, max_n + 1):
        counts = ngram_counts(codes, size, n)
        total = counts.sum()
        probs = (counts + k) / (total + k * size ** n)
        tables[n] = np.log(probs).astype(np.float32)
        if n == 1:
            unigram = counts / max(total, 1)
    return tables, unigram


def model_digest(corpus: Corpus, order: int, k: float) -> str:
    text = f"{CACHE_VERSION}|{corpus.digest}|{corpus.alphabet.size}|{order}|{k}"
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def load_model(corpus: Corpus, order: int = 4, k: float = 0.5, use_cache: bool = True) -> LanguageModel:
    """Модель из кеша cache/ или заново по корпусу."""
    size = corpus.alphabet.size
    max_n = max(order, 4)
    digest = model_digest(corpus, order, k)
    cache_file = paths.CACHE_DIR / f"lm_{corpus.lang}_{digest}.npz"
    if use_cache and cache_file.exists():
        try:
            data = np.load(cache_file)
            tables = {n: data[f"logp{n}"] for n in range(1, max_n + 1)}
            return LanguageModel(corpus.lang, size, order, tables, data["unigram"],
                                 float(data["baseline"]), digest)
        except (OSError, KeyError, ValueError):
            pass                                   # испорченный кеш — пересчитаем
    tables, unigram = build_tables(corpus.stats, size, max_n, k)
    baseline = float(np.sum(unigram ** 2))
    if use_cache:
        paths.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = cache_file.with_name(cache_file.name + ".tmp.npz")
        np.savez(tmp, unigram=unigram, baseline=baseline,
                 **{f"logp{n}": table for n, table in tables.items()})
        tmp.replace(cache_file)
    return LanguageModel(corpus.lang, size, order, tables, unigram, baseline, digest)


@njit(cache=True)
def score_codes(codes, logp, size, n):
    """Сумма логарифмов вероятностей всех n-грамм текста (чем больше, тем «языковее»)."""
    total = 0.0
    index = 0                       # последние min(valid, n) символов как число в системе счисления size
    top = size ** (n - 1)
    valid = 0                       # сколько подряд символов из алфавита уже набрано
    for i in range(codes.shape[0]):
        c = codes[i]
        if c < 0 or c >= size:      # символ не из алфавита языка — окно начинается заново
            valid = 0
            index = 0
            total -= 20.0
            continue
        if valid >= n:              # убрать самый старый символ окна (без деления — так быстрее)
            index -= codes[i - n] * top
        index = index * size + c
        valid += 1
        if valid >= n:
            total += logp[index]
    return total


def score(model: LanguageModel, codes: np.ndarray) -> float:
    return float(score_codes(codes, model.logp, model.size, model.order))


def accuracy(guess: np.ndarray, truth: np.ndarray) -> float:
    """Доля верно восстановленных символов (тексты разной длины сравниваются по truth)."""
    if len(truth) == 0:
        return 0.0
    n = min(len(guess), len(truth))
    return float(np.count_nonzero(guess[:n] == truth[:n])) / len(truth)


def normalized_accuracy(r: float, baseline: float) -> float:
    """n = clip((r − b) / (1 − b), 0, 1)."""
    return float(min(1.0, max(0.0, (r - baseline) / (1.0 - baseline))))
