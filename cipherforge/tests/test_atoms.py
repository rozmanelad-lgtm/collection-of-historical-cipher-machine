"""Режим B (SPEC.md, раздел 10): атомы обратимы на трёх языках, на буквах, цифрах
и координатах; поиск в режиме B работает; описания атомов строятся."""

import numpy as np
import pytest

from app.config.loader import Settings
from app.core import atoms
from app.core.genome import COORDS, DIGITS, LETTERS, OPS, Genome, Stage, build_pipeline, default_context
from app.evolve.engine import Engine, new_run_dir
from app.evolve.naming import cipher_name, plain_name
from app.evolve.operators import GenomeFactory
from app.report import describe

LANGS = ("en", "ru", "he")
CONTEXTS = {lang: default_context(lang) for lang in LANGS}
LENGTHS = (1, 2, 7, 99, 300, 2000)


def chains(op: str, rng, ctx) -> list[Genome]:
    spec = OPS[op]
    params = spec.random_params(rng, ctx)
    if op == "B4":
        return [Genome((Stage("B3", (6,)), Stage("B4", params)), "B")]
    out = []
    if LETTERS in spec.in_kinds:
        out.append(Genome((Stage(op, params),), "B"))
    if DIGITS in spec.in_kinds:
        out.append(Genome((Stage("A5", (6,)), Stage(op, params)), "B"))
    if COORDS in spec.in_kinds:
        out.append(Genome((Stage("B3", (6,)), Stage(op, params), Stage("B4", (0, 6))), "B"))
    return out


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("op", atoms.ATOM_OPS)
def test_every_atom_is_reversible(op, lang):
    """1000 случайных случаев на атом и язык (на буквах, цифрах и координатах)."""
    ctx = CONTEXTS[lang]
    rng = np.random.default_rng(hash((op, lang)) % 2**32)
    cases = 0
    while cases < 1000:
        for genome in chains(op, rng, ctx):
            pipeline = build_pipeline(genome, ctx)
            n = LENGTHS[cases % len(LENGTHS)]
            plaintext = rng.integers(0, ctx.size, n).astype(np.int32)
            keys, _ = pipeline.random_key(rng)
            assert np.array_equal(pipeline.decrypt(pipeline.encrypt(plaintext, keys), keys), plaintext), \
                (genome.canonical(), lang, n)
            cases += 1


def test_mode_b_genomes_end_in_symbols(tmp_path):
    settings = Settings.load(tmp_path)
    factory = GenomeFactory(settings, "B", CONTEXTS, np.random.default_rng(5))
    for _ in range(40):
        genome = factory.random_genome()
        assert genome.mode == "B" and all(s.op.startswith("B") for s in genome.stages)
        assert all(build_pipeline(genome, ctx).kinds[-1] != COORDS for ctx in CONTEXTS.values())


def test_mode_b_tiny_run(tmp_path):
    settings = Settings.load(tmp_path / "config")
    settings.update({"run.mode": "B", "run.languages": ["en"], "ga.population": 8, "ga.generations": 2,
                     "ga.seed": 2, "ladder.l1.attacks_per_run": 1, "ladder.l1.sa_iterations": 800,
                     "ladder.l1.sa_restarts": 1, "ladder.l2.sa_iterations": 800, "ladder.l2.sa_restarts": 1,
                     "ladder.l2.extra_attacks": 1, "ladder.l3.max_finalists": 2, "ladder.l3.text_lengths": [120],
                     "ladder.l3.repeats": 1, "ladder.l3.sa_iterations": 800, "ladder.l3.sa_restarts": 1,
                     "ladder.l3.per_language_finalists": 1, "attacks.reserve_boost.enabled": False,
                     "keys.min_keyspace_bits": 40, "cost.error_trials": 4})
    summary = Engine(settings, new_run_dir(tmp_path / "results", "B"), str(settings.user_dir), processes=0).run()
    assert summary["mode"] == "B"
    assert any(c["kind"] == "benchmark" for c in summary["candidates"])       # эталоны — для сравнения


@pytest.mark.parametrize("genome", ["B:B3(6)|B9(7)|B4(4,7)", "B:B2(1,3,6)|B6(8,2,0)|B10(5)",
                                    "B:B1(7)|B7(5)|B8(4)|B11()", "B:B5(8)|B12(6)|B2(0,4,5)", "B:B2(2,1,5)|B2(0,2,6)"])
def test_atoms_are_described_in_three_languages(genome, tmp_path):
    settings = Settings.load(tmp_path)
    candidate = {"kind": "finalist", "genome": genome, "name": cipher_name(genome, "ru"),
                 "names": {lang: cipher_name(genome, lang) for lang in ("ru", "en", "he")},
                 "file_name": plain_name(genome), "strength": 0.8, "strength_by_lang": {}, "minutes": 60.0,
                 "error_spread": 0.1, "key_chars": 20, "key_bits": 90.0, "accuracy": {}, "level3": {}}
    summary = {"run_id": "test", "languages": list(LANGS), "baselines": {}, "candidates": [candidate],
               "finished": "2026-12-03"}
    for lang in ("ru", "en", "he"):
        text = describe.description_text(candidate, summary, settings, lang)
        assert all(len(line) <= 78 for line in text.splitlines())
