"""Тесты 2–5 (раздел 22): обратимость операций и цепочек, типы, ключевые процедуры,
известные ответы классических шифров."""

import numpy as np
import pytest

from app.core import kernels as K
from app.core.alphabets import make_alphabet
from app.core.genome import (DIGITS, LETTERS, Genome, GenomeError, OPS, Stage, build_pipeline,
                             check_genome, default_context)
from app.core.keys import chain_addition, column_order, mixed_alphabet, myszkowski_labels
from app.core.normalize import clean, decode
from app.core.ops_classic import classic
from app.evolve.benchmarks import BENCHMARKS

LANGS = ("en", "ru", "he")
CONTEXTS = {lang: default_context(lang) for lang in LANGS}
LENGTHS = (1, 2, 7, 99, 300, 2000)


def genome_for(op: str, params: tuple) -> Genome:
    """Операциям на цифрах нужна цифровая цепочка перед ними."""
    if OPS[op].in_kinds == (DIGITS,):
        return Genome((Stage("A5", (6,)), Stage(op, params)))
    return Genome((Stage(op, params),))


# ------------------------------------------------------------------ тест 2: обратимость

@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("op", classic.CLASSIC_OPS)
def test_every_operation_is_reversible(op, lang):
    """1000 случайных случаев на операцию и язык, длины 1, 2, 7, 99, 300, 2000."""
    ctx = CONTEXTS[lang]
    rng = np.random.default_rng(hash((op, lang)) % 2**32)
    spec = OPS[op]
    for case in range(1000):
        pipeline = build_pipeline(genome_for(op, spec.random_params(rng, ctx)), ctx)
        n = LENGTHS[case % len(LENGTHS)]
        plaintext = rng.integers(0, ctx.size, n).astype(np.int32)
        keys, _ = pipeline.random_key(rng)
        ciphertext = pipeline.encrypt(plaintext, keys)
        assert np.array_equal(pipeline.decrypt(ciphertext, keys), plaintext), (op, lang, n)


def random_genome(rng, ctx, max_stages=4) -> Genome:
    """Случайная согласованная по типам цепочка из 1…max_stages этапов."""
    while True:
        stages, kind, size = [], LETTERS, ctx.size
        for _ in range(int(rng.integers(1, max_stages + 1))):
            candidates = [op for op, spec in OPS.items()
                          if kind in spec.in_kinds]
            op = str(rng.choice(candidates))
            params = OPS[op].random_params(rng, ctx)
            if not OPS[op].supports(ctx, kind, size, params):
                continue
            size = OPS[op].out_size(params, ctx, kind, size)
            kind = OPS[op].out_kind(kind)
            stages.append(Stage(op, params))
        if stages:
            return Genome(tuple(stages))


@pytest.mark.parametrize("lang", LANGS)
def test_random_chains_are_reversible(lang):
    ctx = CONTEXTS[lang]
    rng = np.random.default_rng(42)
    for case in range(300):
        genome = random_genome(rng, ctx)
        pipeline = build_pipeline(genome, ctx)
        n = LENGTHS[case % len(LENGTHS)]
        plaintext = rng.integers(0, ctx.size, n).astype(np.int32)
        keys, _ = pipeline.random_key(rng)
        assert np.array_equal(pipeline.decrypt(pipeline.encrypt(plaintext, keys), keys), plaintext), \
            genome.canonical()


@pytest.mark.parametrize("name", list(BENCHMARKS))
def test_benchmarks_work_in_all_languages(name):
    rng = np.random.default_rng(3)
    _, genome = BENCHMARKS[name]
    assert check_genome(genome, list(CONTEXTS.values())) == []
    for ctx in CONTEXTS.values():
        pipeline = build_pipeline(genome, ctx)
        plaintext = rng.integers(0, ctx.size, 300).astype(np.int32)
        keys, materials = pipeline.random_key(rng)
        assert len(materials) == len(genome)
        assert np.array_equal(pipeline.decrypt(pipeline.encrypt(plaintext, keys), keys), plaintext)


def test_attack_moves_keep_keys_valid():
    """Соседние и случайные ключи (для атак) тоже расшифровывают обратно."""
    rng = np.random.default_rng(9)
    K.seed_numba(9)
    ctx = CONTEXTS["ru"]
    for op in classic.CLASSIC_OPS:
        pipeline = build_pipeline(genome_for(op, OPS[op].random_params(rng, ctx)), ctx)
        keys, _ = pipeline.random_key(rng)
        for _ in range(50):
            for i in range(len(pipeline.specs)):
                segment = keys[pipeline.offsets[i]:pipeline.offsets[i + 1]]
                if rng.random() < 0.5:
                    K.stage_neighbor(pipeline.ops[i], pipeline.params[i], segment, pipeline.sizes[i])
                else:
                    K.stage_random_key(pipeline.ops[i], pipeline.params[i], segment, pipeline.sizes[i])
            plaintext = rng.integers(0, ctx.size, 99).astype(np.int32)
            assert np.array_equal(pipeline.decrypt(pipeline.encrypt(plaintext, keys), keys), plaintext), op


def test_steps_and_message_indicators():
    rng = np.random.default_rng(1)
    ctx = CONTEXTS["en"]
    pipeline = build_pipeline(BENCHMARKS["vic"][1], ctx)
    keys, _ = pipeline.random_key(rng)
    plaintext = rng.integers(0, ctx.size, 200).astype(np.int32)
    steps = pipeline.encrypt_steps(plaintext, keys)
    assert len(steps) == len(pipeline.specs) + 1
    assert np.array_equal(steps[-1], pipeline.encrypt(plaintext, keys))
    other = pipeline.new_message(keys, rng)
    assert not np.array_equal(other, keys)                      # другой индикатор
    second = pipeline.encrypt(plaintext, other)
    assert not np.array_equal(second, steps[-1])
    assert np.array_equal(pipeline.decrypt(second, other), plaintext)


# ------------------------------------------------------------------ тест 3: типы

def test_type_mismatch_is_rejected():
    ctx = CONTEXTS["en"]
    with pytest.raises(GenomeError):
        build_pipeline(Genome((Stage("A8", (5,)),)), ctx)            # гамма на буквах
    with pytest.raises(GenomeError):
        build_pipeline(Genome((Stage("A5", (6,)), Stage("A1", (6,)))), ctx)   # замена букв на цифрах
    with pytest.raises(GenomeError):
        build_pipeline(Genome(()), ctx)
    assert check_genome(Genome((Stage("A5", (6,)),)), [ctx], allow_digits=False)
    assert check_genome(Genome((Stage("A5", (6,)),)), [ctx], allow_digits=True) == []


def test_kinds_and_sizes_along_the_chain():
    ctx = CONTEXTS["ru"]
    pipeline = build_pipeline(Genome((Stage("A7", (3, 5, 6)), Stage("A2", (0, 5)),
                                      Stage("A5", (6,)), Stage("A9", (7,)))), ctx)
    assert pipeline.kinds == ["L", "L", "L", "D", "D"]
    assert pipeline.sizes.tolist() == [32, 64, 64, 10, 10]        # трифид 4×4×4 для 32 букв


def test_genome_canonical_form_roundtrip():
    genome = BENCHMARKS["vic"][1]
    assert Genome.parse(genome.canonical()) == genome
    assert genome.digest() == Genome.parse(genome.canonical()).digest()


# ------------------------------------------------------------------ тест 4: ключевые процедуры

def test_mixed_alphabet():
    en = make_alphabet("en")
    word = clean("KRYPTOS", en)
    assert decode(mixed_alphabet(word, 26), en) == "KRYPTOSABCDEFGHIJLMNQUVWXZ"


def test_column_order_and_myszkowski():
    en = make_alphabet("en")
    assert column_order(clean("ZEBRAS", en)).tolist() == [4, 2, 1, 3, 5, 0]
    assert myszkowski_labels(clean("TOMATO", en)).tolist() == [3, 2, 1, 0, 3, 2]   # A=0 M=1 O=2 T=3


def test_chain_addition():
    seed = np.array([7, 7, 6, 5, 1], dtype=np.int32)
    assert chain_addition(seed, 6, 10, 5, 4).tolist() == [4, 3, 1, 6, 5, 7]


# ------------------------------------------------------------------ тест 5: известные ответы

def run(op, params, key, text, alphabet, m_in, m_out):
    row = np.zeros(K.P_MAX, np.int32)
    row[:len(params)] = params
    plaintext = clean(text, alphabet).astype(np.int32)
    out = K.stage_encrypt(op, row, np.asarray(key, np.int32), plaintext, m_in, m_out)
    assert np.array_equal(K.stage_decrypt(op, row, np.asarray(key, np.int32), out, m_in, m_out), plaintext)
    return out


def test_vigenere_lemon():
    en = make_alphabet("en")
    out = run(K.OP_VIG, [0, 5], clean("LEMON", en), "ATTACKATDAWN", en, 26, 26)
    assert decode(out, en) == "LXFOPVEFRNHR"


def test_columnar_zebras():
    en = make_alphabet("en")
    out = run(K.OP_COLUMNAR, [6], column_order(clean("ZEBRAS", en)),
              "WE ARE DISCOVERED FLEE AT ONCE", en, 26, 26)
    assert decode(out, en) == "EVLNACDTESEAROFODEECWIREE"


def test_polybius_plain_alphabet():
    en = make_alphabet("en")
    out = run(K.OP_POLY, [0, 3, 9], np.arange(26), "HELLO", en, 26, 10)
    assert "".join(map(str, out)) == "1815232326"


def test_straddling_checkerboard_wikipedia_example():
    """   0 1 2 3 4 5 6 7 8 9
          E T   A O N   R I S
       2  B C D F G H J K L M
       6  P Q   U V W X Y Z     → ATTACKATDAWN = 3113212731223655"""
    en = make_alphabet("en")
    cells = {}
    for digit, letter in zip([0, 1, 3, 4, 5, 7, 8, 9], "ETAONRIS"):
        cells[letter] = digit
    for col, letter in enumerate("BCDFGHJKLM"):
        cells[letter] = 10 + col
    for col, letter in zip([0, 1, 3, 4, 5, 6, 7, 8], "PQUVWXYZ"):
        cells[letter] = 20 + col
    key = [2, 6] + [cells[letter] for letter in en.symbols]
    out = run(K.OP_CB, [0, 2], key, "ATTACKATDAWN", en, 26, 10)
    assert "".join(map(str, out)) == "3113212731223655"


def test_homophone_counts():
    ctx = CONTEXTS["en"]
    counts = classic.homophone_counts(ctx, 26)
    assert counts.sum() == 100 and counts.min() >= 1
