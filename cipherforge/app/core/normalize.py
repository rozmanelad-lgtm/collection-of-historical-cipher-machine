"""Очистка текста (SPEC.md, раздел 6): из произвольного текста — массив кодов символов.

  * EN: верхний регистр, A–Z.
  * RU: верхний регистр; Ё → Е (если не «Сохранять Ё»); Ъ → Ь (если включено).
  * HE: конечные формы ך ם ן ף ץ → כ מ נ פ צ; макаф → пробел; огласовки и знаки
    кантилляции (U+0591–U+05C7), гереш и гершаим удаляются.
  * Пробелы удаляются, если не включён «Пробел как символ» (тогда любой разрыв
    между словами — один символ пробела). Цифры удаляются или остаются символами.
  * Всё, что не входит в алфавит, удаляется.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import numpy as np

from app.core.alphabets import DIGIT_SYMBOLS, SPACE_SYMBOL, Alphabet

HEBREW_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
HEBREW_MAQAF = "־"
_HEBREW_MARKS = re.compile("[֑-ׇ׳״]")   # огласовки, кантилляция, гереш, гершаим
_GAPS = re.compile(r"\s+")


def _prepare(text: str, alphabet: Alphabet) -> str:
    """Приводит текст к символам алфавита; всё прочее превращает в пробелы."""
    text = unicodedata.normalize("NFC", text)
    if alphabet.lang == "he":
        text = text.replace(HEBREW_MAQAF, " ")
        text = _HEBREW_MARKS.sub("", text).translate(HEBREW_FINALS)
    else:
        text = text.upper()
        if alphabet.lang == "ru":
            if not alphabet.keep_yo:
                text = text.replace("Ё", "Е")
            if alphabet.hard_to_soft:
                text = text.replace("Ъ", "Ь")
    # Неизвестные символы → разрыв между словами (пробел), чтобы «слово,слово» не слиплось.
    return _not_allowed(alphabet).sub(" ", text)


@lru_cache(maxsize=None)
def _not_allowed(alphabet: Alphabet) -> re.Pattern:
    allowed = alphabet.letter_symbols + (DIGIT_SYMBOLS if alphabet.digits else "")
    return re.compile("[^" + re.escape(allowed) + "]")


def clean_text(text: str, alphabet: Alphabet) -> str:
    """Очищенный текст в символах алфавита (пробел — SPACE_SYMBOL, если включён)."""
    prepared = _prepare(text, alphabet)
    if alphabet.space:
        return _GAPS.sub(" ", prepared).strip().replace(" ", SPACE_SYMBOL)
    return _GAPS.sub("", prepared)


def encode(text: str, alphabet: Alphabet) -> np.ndarray:
    """Строка из символов алфавита → массив кодов (int16)."""
    table = {ord(ch): i for i, ch in enumerate(alphabet.symbols)}
    codes = [table[ord(ch)] for ch in text]
    return np.asarray(codes, dtype=np.int16)


def clean(text: str, alphabet: Alphabet) -> np.ndarray:
    """Произвольный текст → массив кодов символов алфавита."""
    cleaned = clean_text(text, alphabet)
    if alphabet.size <= 255:
        # Быстро и для длинных корпусов: каждый символ → один байт с его кодом.
        table = {ord(ch): chr(i) for i, ch in enumerate(alphabet.symbols)}
        raw = cleaned.translate(table).encode("latin-1")
        return np.frombuffer(raw, dtype=np.uint8).astype(np.int16)
    return encode(cleaned, alphabet)


def decode(codes, alphabet: Alphabet) -> str:
    """Массив кодов → строка символов алфавита."""
    symbols = alphabet.symbols
    return "".join(symbols[int(c)] for c in codes)


def letters_count(text: str, alphabet: Alphabet) -> int:
    """Сколько символов алфавита останется после очистки."""
    return len(clean_text(text, alphabet))
