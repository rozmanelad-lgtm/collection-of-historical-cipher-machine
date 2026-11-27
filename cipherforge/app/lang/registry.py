"""Корпуса и языковые модели для всей программы (в каждом процессе — свой запас).

prepare(lang, settings) возвращает (корпус, модель) с учётом настроек очистки
и языковой модели; повторный вызов с теми же настройками и файлами корпуса
отдаёт готовое из памяти, а модель — из кеша в cache/.
"""

from __future__ import annotations

from app.core.alphabets import alphabet_from_settings
from app.lang.corpus import Corpus, load_corpus, user_files
from app.lang.ngrams import LanguageModel, load_model

_prepared: dict[tuple, tuple[Corpus, LanguageModel]] = {}


def language_key(lang: str, settings) -> tuple:
    files = tuple((f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in user_files(lang))
    return (lang, settings["text.ru_keep_yo"], settings["text.ru_hard_to_soft"],
            settings["text.space_as_symbol"], settings["text.digits"],
            settings["corpus.heldout_fraction"], settings["lm.attack_ngram"],
            settings["lm.smoothing_k"], files)


def prepare(lang: str, settings) -> tuple[Corpus, LanguageModel]:
    key = language_key(lang, settings)
    if key not in _prepared:
        alphabet = alphabet_from_settings(lang, settings)
        corpus = load_corpus(lang, alphabet, settings["corpus.heldout_fraction"])
        model = load_model(corpus, settings["lm.attack_ngram"], settings["lm.smoothing_k"])
        _prepared[key] = (corpus, model)
    return _prepared[key]


def clear() -> None:
    _prepared.clear()
