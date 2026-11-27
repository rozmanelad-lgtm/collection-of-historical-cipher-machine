"""Корпуса текстов (SPEC.md, раздел 7): загрузка, очистка, разбиение 90/10.

Тексты пользователя лежат в corpus/<язык>/*.txt (UTF-8). Если их нет, берётся
встроенный стартовый корпус (app/data/corpus/<язык>.txt.xz, около 2,2 млн букв),
чтобы программа работала сразу.

Очищенный корпус режется на куски по 20 000 символов. Отложенная часть (по
умолчанию 10 % кусков, равномерно по всему корпусу) нужна только для тестовых
открытых текстов и никогда не используется для статистики.
"""

from __future__ import annotations

import hashlib
import lzma
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app import paths, resources
from app.core.alphabets import Alphabet
from app.core.normalize import clean

CHUNK = 20_000
BUILTIN_NAME = "встроенный стартовый корпус"


@dataclass
class Corpus:
    lang: str
    alphabet: Alphabet
    stats: np.ndarray            # для статистики (90 %)
    heldout: np.ndarray          # отложенная часть (10 %) — только для тестовых текстов
    sources: list[str] = field(default_factory=list)
    builtin: bool = False
    digest: str = ""             # хеш очищенного текста, алфавита и разбиения

    @property
    def letters(self) -> int:
        return len(self.stats) + len(self.heldout)


def corpus_dir(lang: str) -> Path:
    return paths.CORPUS_DIR / lang


def user_files(lang: str) -> list[Path]:
    folder = corpus_dir(lang)
    return sorted(folder.glob("*.txt")) if folder.is_dir() else []


def read_texts(lang: str) -> tuple[list[tuple[str, str]], bool]:
    """Тексты корпуса: файлы пользователя или встроенный стартовый корпус."""
    files = user_files(lang)
    if files:
        return [(f.name, f.read_text(encoding="utf-8", errors="replace")) for f in files], False
    data = lzma.decompress(resources.resource_bytes(f"data/corpus/{lang}.txt.xz"))
    return [(BUILTIN_NAME, data.decode("utf-8"))], True


def split_heldout(codes: np.ndarray, fraction: float) -> tuple[np.ndarray, np.ndarray]:
    """Делит по кускам: кусок i отложен, если floor((i+1)·доля) > floor(i·доля)."""
    chunks = [codes[i:i + CHUNK] for i in range(0, len(codes), CHUNK)]
    stats, heldout = [], []
    for i, chunk in enumerate(chunks):
        (heldout if int((i + 1) * fraction) > int(i * fraction) else stats).append(chunk)
    empty = np.zeros(0, dtype=np.int16)
    return (np.concatenate(stats) if stats else empty, np.concatenate(heldout) if heldout else empty)


def load_corpus(lang: str, alphabet: Alphabet, heldout_fraction: float = 0.1) -> Corpus:
    texts, builtin = read_texts(lang)
    parts = [clean(text, alphabet) for _, text in texts]
    codes = np.concatenate(parts) if parts else np.zeros(0, dtype=np.int16)
    stats, heldout = split_heldout(codes, heldout_fraction)
    digest = hashlib.sha256(codes.tobytes() + alphabet.symbols.encode("utf-8")
                            + f"|{heldout_fraction}|{CHUNK}".encode()).hexdigest()[:16]
    return Corpus(lang, alphabet, stats, heldout, [name for name, _ in texts], builtin, digest)


def sample_heldout(corpus: Corpus, length: int, rng: np.random.Generator) -> np.ndarray:
    """Случайный отрывок заданной длины из отложенной части (тестовый открытый текст)."""
    if len(corpus.heldout) < length:
        raise ValueError(f"Отложенная часть корпуса ({corpus.lang}) короче {length} символов")
    start = int(rng.integers(0, len(corpus.heldout) - length + 1))
    return corpus.heldout[start:start + length].copy()
