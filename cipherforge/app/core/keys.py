"""Ключевые процедуры (SPEC.md, раздел 11): то, что человек делает с ключевым словом.

  * смешанный алфавит из ключевого слова: буквы слова без повторов, затем
    остальные символы по порядку;
  * порядок столбцов из ключевого слова: номера по алфавиту, одинаковые
    буквы — слева направо;
  * метки Мышковского: одинаковые буквы получают одинаковый номер;
  * цепное сложение: из затравки длины s — поток, где новая цифра равна сумме
    двух цифр, отстоящих на заданные расстояния (по умолчанию s и s−1), по модулю.
"""

from __future__ import annotations

import numpy as np
from numba import njit


def mixed_alphabet(keyword: list[int] | np.ndarray, size: int) -> np.ndarray:
    """Смешанный алфавит: коды символов в порядке «буквы слова, затем остальные»."""
    seen, order = set(), []
    for code in keyword:
        code = int(code)
        if 0 <= code < size and code not in seen:
            seen.add(code)
            order.append(code)
    order += [code for code in range(size) if code not in seen]
    return np.asarray(order, dtype=np.int32)


def column_order(keyword: list[int] | np.ndarray) -> np.ndarray:
    """Порядок чтения столбцов: order[k] — столбец, который читается k-м."""
    ranked = sorted(range(len(keyword)), key=lambda j: (int(keyword[j]), j))
    return np.asarray(ranked, dtype=np.int32)


def myszkowski_labels(keyword: list[int] | np.ndarray) -> np.ndarray:
    """Номера столбцов для перестановки Мышковского (повторы букв — общий номер)."""
    distinct = sorted(set(int(c) for c in keyword))
    rank = {code: i for i, code in enumerate(distinct)}
    return np.asarray([rank[int(c)] for c in keyword], dtype=np.int32)


@njit(cache=True)
def chain_addition(seed, length, modulus, lag_a, lag_b):
    """Поток цепного сложения (без самой затравки): d[i] = (d[i−a] + d[i−b]) mod m."""
    s = seed.shape[0]
    digits = np.empty(s + length, dtype=np.int32)
    for i in range(s):
        digits[i] = seed[i]
    for i in range(s, s + length):
        digits[i] = (digits[i - lag_a] + digits[i - lag_b]) % modulus
    return digits[s:]


def chain_lags(seed_length: int, settings=None) -> tuple[int, int]:
    """Расстояния для цепного сложения: из настроек или классические (s, s−1)."""
    a = settings["keys.chain_lag_a"] if settings else 0
    b = settings["keys.chain_lag_b"] if settings else 0
    a = a if 0 < a <= seed_length else seed_length
    b = b if 0 < b <= seed_length else max(1, seed_length - 1)
    if a == b:
        b = max(1, a - 1) if a > 1 else a
    return a, b
