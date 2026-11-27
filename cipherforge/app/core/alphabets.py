"""Алфавиты языков и размеры сеток (SPEC.md, раздел 6).

Символы кодируются числами 0…N−1. Сначала идут буквы, затем, если включено,
символ пробела и цифры. Размеры сеток (квадрат Полибия, трёхмерное дробление,
таблица с пропусками) вычисляются по правилу: минимум лишних клеток, при
равенстве — форма ближе к квадрату (кубу). Пользователь может их переопределить.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

LANGUAGE_LETTERS = {
    "en": "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "ru": "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ",
    "he": "אבגדהוזחטיכלמנסעפצקרשת",
}
LANGUAGE_NAMES = {"en": "английский", "ru": "русский", "he": "иврит"}
SPACE_SYMBOL = "+"          # пробел как символ — как «+» в образце стиля
DIGIT_SYMBOLS = "0123456789"


@dataclass(frozen=True)
class Alphabet:
    """Алфавит одного языка с учётом настроек очистки."""

    lang: str
    symbols: str            # все символы по порядку: буквы, [пробел], [цифры]
    letters: int            # сколько из них настоящих букв
    keep_yo: bool = False
    hard_to_soft: bool = False
    space: bool = False
    digits: bool = False

    @property
    def size(self) -> int:
        return len(self.symbols)

    @property
    def letter_symbols(self) -> str:
        return self.symbols[:self.letters]

    @property
    def space_code(self) -> int | None:
        return self.letters if self.space else None

    def code(self, symbol: str) -> int:
        return self.symbols.index(symbol)


def make_alphabet(lang: str, keep_yo: bool = False, hard_to_soft: bool = False,
                  space: bool = False, digits: bool = False) -> Alphabet:
    letters = LANGUAGE_LETTERS[lang]
    if lang == "ru":
        if not keep_yo:
            letters = letters.replace("Ё", "")
        if hard_to_soft:
            letters = letters.replace("Ъ", "")
    symbols = letters + (SPACE_SYMBOL if space else "") + (DIGIT_SYMBOLS if digits else "")
    return Alphabet(lang, symbols, len(letters), keep_yo, hard_to_soft, space, digits)


def alphabet_from_settings(lang: str, settings) -> Alphabet:
    return make_alphabet(lang, keep_yo=settings["text.ru_keep_yo"],
                         hard_to_soft=settings["text.ru_hard_to_soft"],
                         space=settings["text.space_as_symbol"],
                         digits=settings["text.digits"] == "keep")


# ------------------------------------------------------------------ размеры сеток

def polybius_dims(n: int, max_side: int = 9) -> tuple[int, int]:
    """Квадрат Полибия r×c (r ≤ c ≤ max_side) на n символов."""
    best = None
    for r, c in product(range(1, max_side + 1), repeat=2):
        if r <= c and r * c >= n:
            key = (r * c - n, c - r)
            if best is None or key < best[0]:
                best = (key, (r, c))
    if best is None:
        raise ValueError(f"{n} символов не помещаются в квадрат со стороной до {max_side}")
    return best[1]


def fractionation_dims(n: int, max_side: int = 4) -> tuple[int, int, int]:
    """Трёхмерная сетка a×b×c (a ≤ b ≤ c ≤ max_side) на n символов."""
    best = None
    for a, b, c in product(range(1, max_side + 1), repeat=3):
        if a <= b <= c and a * b * c >= n:
            key = (a * b * c - n, c - a)
            if best is None or key < best[0]:
                best = (key, (a, b, c))
    if best is None:
        raise ValueError(f"{n} символов не помещаются в куб со стороной до {max_side}")
    return best[1]


def checkerboard_blanks(n: int) -> int:
    """Пустых клеток в верхней строке таблицы с пропусками.

    Вместимость при b пустых клетках: (10 − b) однозначных + 10·b двузначных.
    """
    for blanks in range(1, 10):
        if 10 - blanks + 10 * blanks >= n:
            return blanks
    raise ValueError(f"{n} символов не помещаются в таблицу с пропусками")


@dataclass(frozen=True)
class Grids:
    polybius: tuple[int, int]
    fractionation: tuple[int, int, int]
    checkerboard_blanks: int


def grids_for(alphabet: Alphabet, settings=None) -> Grids:
    """Размеры сеток для алфавита с учётом ручных переопределений из настроек."""
    n = alphabet.size
    max_side = settings["grids.polybius_max_side"] if settings else 9
    max_frac = settings["grids.fractionation_max_side"] if settings else 4
    poly = polybius_dims(n, max_side)
    frac = fractionation_dims(n, max_frac)
    blanks = checkerboard_blanks(n)
    if settings:
        prefix = f"grids.override.{alphabet.lang}."
        override = settings[prefix + "polybius"]
        if override and override[0] * override[1] >= n:
            poly = tuple(override)
        override = settings[prefix + "trifid"]
        if override and override[0] * override[1] * override[2] >= n:
            frac = tuple(override)
        override = settings[prefix + "checkerboard_blanks"]
        if override and 10 - override + 10 * override >= n:
            blanks = override
    return Grids(poly, frac, blanks)
