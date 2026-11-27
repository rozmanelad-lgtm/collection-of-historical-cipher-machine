"""Тест 6 (раздел 22): калибровка атак на трёх языках; проверки C1–C6 и атаки T1–T7."""

import numpy as np
import pytest

from app.attacks import checks
from app.attacks.calibration import calibrate, weak_genomes
from app.attacks.common import lang_data, make_trial
from app.attacks.known_plaintext import accuracy_outside
from app.attacks.layered import outer_block
from app.attacks.suite import ATTACK_FUNCTIONS, reserve_attacks, run_attack, training_attacks
from app.config.loader import Settings
from app.core import kernels as K
from app.core.genome import Genome, Stage, build_pipeline
from app.lang.ngrams import score_codes

LANGS = ("en", "ru", "he")


@pytest.fixture(scope="module")
def settings(tmp_path_factory):
    return Settings.load(tmp_path_factory.mktemp("config"))


@pytest.fixture(scope="module")
def data(settings):
    return {lang: lang_data(lang, settings) for lang in LANGS}


def genome(*stages) -> Genome:
    return Genome(tuple(Stage(op, params) for op, params in stages))


# ------------------------------------------------------------------ тест 6: калибровка

def test_calibration_breaks_weak_ciphers_on_three_languages(settings):
    report = calibrate(settings, list(LANGS), np.random.default_rng(2026))
    for row in report["rows"]:
        assert row["accuracy"] >= settings["calibration.min_accuracy"], row
    for control in report["control"]:
        assert control["passed"], control
    assert report["passed"]
    assert {row["lang"] for row in report["rows"]} == set(LANGS)
    assert {row["cipher"] for row in report["rows"]} == {"simple", "vigenere", "columnar"}


def test_calibration_genomes_follow_settings(settings):
    ciphers = weak_genomes(settings)
    assert ciphers["vigenere"][1].stages[0].params == (0, settings["calibration.vigenere_period"])
    assert ciphers["columnar"][1].stages[0].params == (settings["calibration.max_columnar_width"],)


# ------------------------------------------------------------------ проверки C1–C6

def test_ic_check_separates_language_from_noise(data):
    model, rng = data["en"].model, np.random.default_rng(1)
    trial = make_trial(genome(("A1", (8,))), data["en"], 600, rng)
    noise = rng.integers(0, 26, 600).astype(np.int32)
    assert checks.check_ic(trial.ciphertext, 26, model.baseline, 26) < 0.3
    assert checks.check_ic(noise, 26, model.baseline, 26) > 0.8


@pytest.mark.parametrize("lang", LANGS)
def test_period_check_finds_vigenere_period(data, lang):
    rng = np.random.default_rng(7)
    size = data[lang].ctx.size
    trial = make_trial(genome(("A2", (0, 5))), data[lang], 300, rng)
    score, period = checks.check_period(trial.ciphertext, size, 30, 3.0, rng)
    assert period == 5 and score < 0.5
    noise = rng.integers(0, size, 300).astype(np.int32)
    assert checks.check_period(noise, size, 30, 3.0, rng) == (1.0, 0)


def test_familywise_z_is_stricter_than_raw():
    assert checks.familywise_z(3.0, 29) < 3.0
    assert checks.familywise_z(10.0, 29) > 9.0
    assert checks.familywise_z(-1.0, 29) == 0.0


def test_repeat_check(data):
    rng = np.random.default_rng(3)
    plain = make_trial(genome(("A1", (8,))), data["en"], 600, rng).ciphertext
    noise = rng.integers(0, 26, 600).astype(np.int32)
    assert checks.check_repeats(plain, 26, 3) < 0.5
    assert checks.check_repeats(noise, 26, 3) > 0.5


def test_smoothness_and_diffusion(data, settings):
    rng = np.random.default_rng(4)
    trial = make_trial(genome(("A1", (8,))), data["en"], 300, rng)
    smooth = checks.check_smoothness(trial.pipeline, trial.keys, trial.ciphertext, trial.plaintext,
                                     data["en"].model.baseline, [1, 2, 4], rng)
    assert smooth < 0.5                      # почти верный ключ простой замены даёт почти верный текст
    assert checks.check_diffusion(trial.pipeline, trial.keys, trial.plaintext, rng) < 0.05
    result = checks.run_checks(trial, data["en"], settings, rng)
    assert set(result) >= {"C1", "C2", "C3", "C4", "C5", "C6", "period"}
    assert 0.0 <= checks.weighted_checks(result, settings) <= 1.0


def test_key_size_check():
    assert checks.check_key_size(64, 128) == 0.5
    assert checks.check_key_size(300, 128) == 1.0


# ------------------------------------------------------------------ атаки

def test_attack_lists_follow_settings(settings):
    assert training_attacks(settings) == ["T1", "T2", "T4", "T5", "T6", "T7"]
    assert reserve_attacks(settings) == [("T3", 1.0), ("T2", 5.0), ("T4", 5.0)]


def test_not_applicable_attacks_are_marked(data, settings):
    rng = np.random.default_rng(5)
    polybius = make_trial(genome(("A5", (6,))), data["en"], 300, rng)         # шифртекст вдвое длиннее
    assert not ATTACK_FUNCTIONS["T1"](polybius, data["en"], settings, 1, rng).applicable
    assert not ATTACK_FUNCTIONS["T6"](polybius, data["en"], settings, 1, rng).applicable
    simple = make_trial(genome(("A1", (8,))), data["en"], 300, rng)
    assert not ATTACK_FUNCTIONS["T3"](simple, data["en"], settings, 1, rng).applicable
    assert not ATTACK_FUNCTIONS["T7"](simple, data["en"], settings, 1, rng).applicable
    result = ATTACK_FUNCTIONS["T7"](simple, data["en"], settings, 1, rng)
    assert result.accuracy == 0.0 and result.note


def test_outer_block_of_transpositions(data):
    ctx = data["en"].ctx
    assert outer_block(build_pipeline(genome(("A1", (8,)), ("A9", (8,)), ("A12", (3,))), ctx)) == (1, 3)
    assert outer_block(build_pipeline(genome(("A9", (8,)), ("A1", (8,))), ctx)) == (0, 1)   # замена снаружи
    assert outer_block(build_pipeline(genome(("A9", (8,)), ("A2", (0, 5))), ctx)) is None
    assert outer_block(build_pipeline(genome(("A1", (8,)),), ctx)) is None


def test_layered_attack_breaks_substitution_under_transposition(data, settings):
    rng = np.random.default_rng(6)
    trial = make_trial(genome(("A1", (8,)), ("A12", (3,))), data["en"], 600, rng)
    result = ATTACK_FUNCTIONS["T3"](trial, data["en"], settings, 2, rng)
    assert result.applicable and result.accuracy >= 0.9


def test_brute_force_breaks_small_key_space(data, settings):
    rng = np.random.default_rng(8)
    for stages in ((("A12", (5,)),), (("A11", (8,)), ("A9", (6,)))):
        result = run_attack("T7", genome(*stages), data["ru"], settings, 1, 300, rng)
        assert result.applicable and result.accuracy == 1.0, stages


def test_known_plaintext_accuracy_excludes_known_piece():
    truth = np.arange(10, dtype=np.int32)
    guess = truth.copy()
    guess[:4] = -1
    assert accuracy_outside(guess, truth, 0, 4) == 1.0
    assert accuracy_outside(guess, truth, 4, 4) == pytest.approx(2 / 6)


def test_attacks_are_deterministic_for_fixed_seed(data, settings):
    def run():
        rng = np.random.default_rng(11)
        return [run_attack(code, genome(("A2", (0, 4)), ("A9", (7,))), data["he"], settings, 1, 200, rng).accuracy
                for code in ("T2", "T4", "T6")]
    assert run() == run()


def test_annealing_moves_keep_permutations_valid():
    K.seed_numba(3)
    params = np.zeros(K.P_MAX, np.int32)
    key = np.arange(9, dtype=np.int32)
    for _ in range(2000):
        K.stage_move(K.OP_COLUMNAR, params, key, 26)
        assert sorted(key.tolist()) == list(range(9))


def test_fast_score_matches_reference():
    def reference(codes, logp, size, n):
        total, index, modulus, valid = 0.0, 0, size ** (n - 1), 0
        for c in codes:
            if c < 0 or c >= size:
                valid, index = 0, 0
                total -= 20.0
                continue
            index = (index % modulus) * size + c
            valid += 1
            if valid >= n:
                total += float(logp[index])
        return total

    rng = np.random.default_rng(5)
    for _ in range(300):
        size, n = int(rng.integers(2, 35)), int(rng.integers(1, 5))
        logp = rng.normal(size=size ** n).astype(np.float32)
        codes = rng.integers(-1, size + 1, int(rng.integers(0, 150))).astype(np.int32)
        assert score_codes(codes, logp, size, n) == pytest.approx(reference(codes, logp, size, n), abs=1e-4)
