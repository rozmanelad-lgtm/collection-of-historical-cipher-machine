"""Тест 1 (раздел 22): алфавиты, очистка текста, сетки, корпуса и языковые модели."""

import numpy as np
import pytest

from app.core.alphabets import (checkerboard_blanks, fractionation_dims, make_alphabet,
                                polybius_dims)
from app.core.normalize import clean, clean_text, decode
from app.lang.corpus import CHUNK, load_corpus, sample_heldout, split_heldout
from app.lang.ngrams import accuracy, load_model, ngram_counts, normalized_accuracy, score


# ------------------------------------------------------------------ алфавиты и сетки

def test_alphabet_sizes():
    assert make_alphabet("en").size == 26
    assert make_alphabet("ru").size == 32 and "Ё" not in make_alphabet("ru").symbols
    assert make_alphabet("ru", keep_yo=True).size == 33
    assert make_alphabet("ru", hard_to_soft=True).size == 31
    assert make_alphabet("he").size == 22
    assert make_alphabet("en", space=True).size == 27
    assert make_alphabet("en", space=True, digits=True).size == 37


@pytest.mark.parametrize("lang,poly,frac,blanks", [
    ("en", (3, 9), (3, 3, 3), 2), ("ru", (4, 8), (2, 4, 4), 3), ("he", (4, 6), (2, 3, 4), 2)])
def test_grid_sizes_match_spec_table(lang, poly, frac, blanks):
    n = make_alphabet(lang).size
    assert polybius_dims(n) == poly
    assert fractionation_dims(n) == frac
    assert checkerboard_blanks(n) == blanks
    assert 10 - blanks == {"en": 8, "ru": 7, "he": 8}[lang]    # букв с одной цифрой


def test_grids_recomputed_for_options():
    assert polybius_dims(make_alphabet("ru", keep_yo=True).size) == (5, 7)      # 33 буквы: 2 лишних клетки
    assert polybius_dims(make_alphabet("en", space=True).size) == (3, 9)        # 27 = 3×9


# ------------------------------------------------------------------ очистка

def test_hebrew_finals_niqqud_geresh_maqaf():
    he = make_alphabet("he")
    assert clean_text("שָׁלוֹם", he) == "שלומ"                      # огласовки, конечная מ
    assert clean_text("ךםןףץ", he) == "כמנפצ"                       # все конечные формы
    assert clean_text("צה״ל ג׳ירפה", he) == "צהלגירפה"               # гершаим и гереш
    assert clean_text("בית־ספר", make_alphabet("he", space=True)) == "בית+ספר"   # макаф → пробел
    assert clean_text("בְּרֵאשִׁ֖ית", he) == "בראשית"                  # знаки кантилляции


def test_russian_yo_and_hard_sign():
    assert clean_text("Ёжик съел", make_alphabet("ru")) == "ЕЖИКСЪЕЛ"
    assert clean_text("Ёжик съел", make_alphabet("ru", keep_yo=True)) == "ЁЖИКСЪЕЛ"
    assert clean_text("съел", make_alphabet("ru", hard_to_soft=True)) == "СЬЕЛ"


def test_spaces_and_digits():
    en = make_alphabet("en")
    assert clean_text("Hello,  World! 42", en) == "HELLOWORLD"
    assert clean_text("Hello,  World! 42", make_alphabet("en", space=True)) == "HELLO+WORLD"
    assert clean_text("A1 B", make_alphabet("en", space=True, digits=True)) == "A1+B"
    assert clean_text("word,word", make_alphabet("en", space=True)) == "WORD+WORD"   # знак → разрыв


def test_clean_returns_codes_and_decodes_back():
    ru = make_alphabet("ru")
    codes = clean("Привет, мир!", ru)
    assert codes.dtype == np.int16 and codes.max() < ru.size
    assert decode(codes, ru) == "ПРИВЕТМИР"


# ------------------------------------------------------------------ корпуса

def test_heldout_split_is_disjoint_and_about_ten_percent():
    positions = np.arange(CHUNK * 50, dtype=np.int64)       # каждое значение = своя позиция
    stats, heldout = split_heldout(positions, 0.1)
    assert len(stats) + len(heldout) == len(positions)
    assert len(heldout) == 5 * CHUNK
    assert not set(stats.tolist()) & set(heldout.tolist())
    starts = sorted(set((heldout // CHUNK).tolist()))
    assert starts == [9, 19, 29, 39, 49]                      # равномерно по всему корпусу


@pytest.mark.parametrize("lang", ["en", "ru", "he"])
def test_builtin_corpus_is_big_enough(lang):
    corpus = load_corpus(lang, make_alphabet(lang))
    assert corpus.builtin
    assert corpus.letters >= 2_000_000                 # минимум из раздела 7
    assert 0.08 < len(corpus.heldout) / corpus.letters < 0.12


def test_user_corpus_replaces_builtin(tmp_path, monkeypatch):
    from app import paths
    monkeypatch.setattr(paths, "CORPUS_DIR", tmp_path)
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "mine.txt").write_text("The quick brown fox. " * 3000, encoding="utf-8")
    corpus = load_corpus("en", make_alphabet("en"))
    assert not corpus.builtin and corpus.sources == ["mine.txt"]


# ------------------------------------------------------------------ языковые модели

def test_ngram_counts():
    counts = ngram_counts(np.array([0, 1, 0, 1, 0], dtype=np.int16), 2, 2)
    assert counts.tolist() == [0, 2, 2, 0]        # 00, 01, 10, 11


@pytest.mark.parametrize("lang", ["en", "ru", "he"])
def test_language_model_prefers_real_text(lang):
    corpus = load_corpus(lang, make_alphabet(lang))
    model = load_model(corpus, use_cache=False)
    rng = np.random.default_rng(7)
    text = sample_heldout(corpus, 300, rng)
    assert score(model, text) > score(model, rng.permutation(text)) + 300
    assert set(model.tables) == {1, 2, 3, 4}
    assert model.tables[4].dtype == np.float32 and len(model.tables[4]) == corpus.alphabet.size ** 4


def test_english_baseline_close_to_spec():
    model = load_model(load_corpus("en", make_alphabet("en")), use_cache=False)
    assert abs(model.baseline - 0.066) < 0.004


def test_model_cache_roundtrip(tmp_path, monkeypatch):
    from app import paths
    monkeypatch.setattr(paths, "CACHE_DIR", tmp_path)
    corpus = load_corpus("he", make_alphabet("he"))
    first = load_model(corpus)
    assert list(tmp_path.glob("lm_he_*.npz"))
    second = load_model(corpus)
    assert np.array_equal(first.logp, second.logp) and first.baseline == second.baseline


def test_accuracy_helpers():
    truth = np.array([1, 2, 3, 4], dtype=np.int16)
    assert accuracy(truth, truth) == 1.0
    assert accuracy(np.array([1, 0, 3, 0], dtype=np.int16), truth) == 0.5
    assert normalized_accuracy(0.066, 0.066) == 0.0 and normalized_accuracy(1.0, 0.066) == 1.0
