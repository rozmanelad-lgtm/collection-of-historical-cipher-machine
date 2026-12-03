"""Этапы 5–6 (раздел 22, тесты 7–8): функция приспособленности, операторы,
детерминизм оценки при фиксированном seed, сохранение и восстановление прогресса."""

import json
import os

import numpy as np
import pytest

from app.config.loader import Settings
from app.core.genome import Genome, Stage, build_pipeline, default_context
from app.evolve import fitness
from app.evolve.engine import Engine, StopRun, load_checkpoint, new_run_dir
from app.evolve.naming import cipher_name
from app.evolve.operators import GenomeFactory

LANGS = ("en", "ru", "he")
TINY = {"ga.population": 8, "ga.generations": 3, "ga.seed": 7,
        "ladder.l1.attacks_per_run": 1, "ladder.l1.sa_iterations": 800, "ladder.l1.sa_restarts": 1,
        "ladder.l2.sa_iterations": 800, "ladder.l2.sa_restarts": 1, "ladder.l2.extra_attacks": 1,
        "ladder.l3.max_finalists": 2, "ladder.l3.text_lengths": [120], "ladder.l3.repeats": 1,
        "ladder.l3.sa_iterations": 800, "ladder.l3.sa_restarts": 1, "ladder.l3.per_language_finalists": 1,
        "attacks.reserve_boost.enabled": False, "cost.error_trials": 4}


@pytest.fixture
def settings(tmp_path):
    return Settings.load(tmp_path / "config")


@pytest.fixture(scope="module")
def contexts():
    return {lang: default_context(lang) for lang in LANGS}


def tiny(settings, langs=("en",), **extra):
    settings.update({**TINY, "run.languages": list(langs), **extra})
    return settings


# ------------------------------------------------------------------ функция приспособленности

def test_unit_and_strength(settings):
    assert fitness.unit(0.05, 0.05) == 1.0          # не лучше угадывания — атака провалилась
    assert fitness.unit(1.0, 0.05) == 0.0           # всё восстановлено — взлом
    stats = fitness.CandidateStats("A:A1(8)", applicable={"en": ["T1", "T2"]})
    stats.add_attacks("en", [{"attack": "T1", "applicable": True, "accuracy": 0.95, "extra": {}},
                             {"attack": "T2", "applicable": True, "accuracy": 0.10, "extra": {}}], ["T1", "T2"])
    stats.add_checks("en", {"C1": 0.0, "C2": 1.0, "period": 0})
    power = fitness.strength(stats, settings, ["en"], {"en": 0.065}, ["T1", "T2"])
    assert power["S"] < 0.2                          # слабейшая атака (T1) определяет стойкость
    assert power["coverage"] == 1.0 and power["S_eff"] == pytest.approx(power["S"])


def test_coverage_penalty(settings):
    stats = fitness.CandidateStats("A:A9(8)", applicable={"en": ["T2", "T4", "T5"]})
    stats.add_attacks("en", [{"attack": "T2", "applicable": True, "accuracy": 0.05, "extra": {}}],
                      ["T2", "T4", "T5"])
    power = fitness.strength(stats, settings, ["en"], {"en": 0.065}, ["T2", "T4", "T5"])
    assert power["coverage"] == pytest.approx(1 / 3)
    assert power["S_eff"] == pytest.approx(power["S"] - settings["fitness.kappa"] * (2 / 3))


def test_violations_and_infeasible_objectives(settings, contexts):
    weak = Genome((Stage("A9", (6,)),))              # 6! ключей — меньше 2^80
    v, problems, _ = fitness.violations(weak, contexts, settings)
    assert v > 0 and any("бит" in p for p in problems)
    strong = Genome((Stage("A6", (8,)), Stage("A9", (9,)), Stage("A10", (11,)), Stage("A14", (5,))))
    assert fitness.violations(strong, contexts, settings)[0] == 0
    stats = fitness.CandidateStats(weak.canonical(), violation=v)
    worse = fitness.objectives(stats, {"S_eff": 1.0}, settings)
    assert worse[0] < -5 and worse[1] > 1e5          # нарушитель хуже любого допустимого


def test_template_constraint(settings, contexts):
    settings.set("mode_a.template", "дробление → перестановка")
    good = Genome((Stage("A5", (8,)), Stage("A9", (9,))))
    bad = Genome((Stage("A9", (9,)), Stage("A5", (8,))))
    assert not any("шаблон" in p for p in fitness.violations(good, contexts, settings)[1])
    assert any("шаблон" in p for p in fitness.violations(bad, contexts, settings)[1])
    with pytest.raises(ValueError):
        fitness.parse_template("гамма → нечто")


def test_error_spread_and_cost(settings, contexts):
    rng = np.random.default_rng(1)
    subst = build_pipeline(Genome((Stage("A1", (8,)),)), contexts["ru"])
    columnar = build_pipeline(Genome((Stage("A9", (8,)),)), contexts["ru"])
    e_subst = fitness.cost_for(subst, settings, rng)["error"]
    e_col = fitness.cost_for(columnar, settings, rng)["error"]
    assert e_subst < 0.05                            # ошибка в замене портит одну-две буквы
    assert e_col > e_subst                           # пропуск в перестановке сдвигает много букв
    cost = fitness.cost_for(subst, settings, rng)
    assert cost["minutes"] >= cost["minutes0"] > 0


def test_hypervolume_and_wilson():
    assert fitness.hypervolume([], 100) == 0
    assert fitness.hypervolume([(0.5, 10.0)], 100) == pytest.approx(45.0)
    assert fitness.hypervolume([(0.5, 10.0), (0.8, 50.0)], 100) == pytest.approx(0.5 * 40 + 0.8 * 50)
    low, high = fitness.wilson(5, 10)
    assert low < 0.5 < high


def test_names_are_stable_and_in_three_scripts():
    genome = "A:A6(8)|A9(9)"
    names = [cipher_name(genome, lang) for lang in ("en", "ru", "he")]
    assert names == [cipher_name(genome, lang) for lang in ("en", "ru", "he")]
    assert names[0].isascii() and any("Ѐ" <= ch <= "ӿ" for ch in names[1])
    assert any("֐" <= ch <= "׿" for ch in names[2])


# ------------------------------------------------------------------ операторы

def test_operators_keep_genomes_valid(settings, contexts):
    factory = GenomeFactory(settings, "A", contexts, np.random.default_rng(3))
    weights = {name: 1.0 for name in ("change_param", "replace_stage", "insert_stage", "delete_stage",
                                      "swap_stages", "keyword_length")}
    genomes = [factory.random_genome() for _ in range(30)]
    assert all(factory.valid(g) for g in genomes)
    for i in range(60):
        a, b = genomes[i % 30], genomes[(i * 7 + 3) % 30]
        for child in factory.crossover(a, b, two_point=bool(i % 2)):
            assert factory.valid(child)
        assert factory.valid(factory.mutate(a, weights, 2))


def test_operators_respect_template(settings, contexts):
    settings.set("mode_a.template", "дробление, гамма, перестановка")
    factory = GenomeFactory(settings, "A", contexts, np.random.default_rng(4))
    for _ in range(20):
        g = factory.random_genome()
        assert [s.op for s in g.stages][1] == "A8" and len(g) == 3


# ------------------------------------------------------------------ прогон

def run_engine(settings, run_dir, processes=0, control=None, state=None):
    return Engine(settings, run_dir, str(settings.user_dir), processes=processes, control=control,
                  state=state).run()


def picks(summary):
    return [(c["kind"], c["genome"], round(c["strength"], 9)) for c in summary["candidates"]]


def test_tiny_run_writes_all_result_files(settings, tmp_path):
    run_dir = new_run_dir(tmp_path / "results", "A")
    summary = run_engine(tiny(settings), run_dir)
    for name in ("pareto.json", "history.csv", "evaluations.csv", "checkpoint.pkl", "log.txt"):
        assert os.path.exists(os.path.join(run_dir, name)), name
    kinds = {c["kind"] for c in summary["candidates"]}
    assert {"benchmark", "language_best"} <= kinds
    with open(os.path.join(run_dir, "pareto.json"), encoding="utf-8") as f:
        assert json.load(f)["languages"] == ["en"]


def test_evaluation_is_deterministic_for_fixed_seed(settings, tmp_path):
    """Тест 7: тот же seed — те же результаты, и в одном процессе, и в пуле процессов."""
    tiny(settings)
    first = run_engine(settings, new_run_dir(tmp_path / "a", "A"))
    second = run_engine(settings, new_run_dir(tmp_path / "b", "A"))
    pooled = run_engine(settings, new_run_dir(tmp_path / "c", "A"), processes=2)
    assert picks(first) == picks(second) == picks(pooled)


def test_stop_and_resume_continue_the_same_run(settings, tmp_path):
    """Тест 8: остановка с сохранением и продолжение дают тот же итог, что и прогон без остановки."""
    tiny(settings)
    whole = run_engine(settings, new_run_dir(tmp_path / "whole", "A"))
    run_dir = new_run_dir(tmp_path / "stopped", "A")
    holder = {}

    def control():
        engine = holder.get("engine")
        if engine and engine.state["generation"] == 2 and engine.state["phase"] == "search":
            raise StopRun()

    engine = Engine(settings, run_dir, str(settings.user_dir), processes=0, control=control)
    holder["engine"] = engine
    with pytest.raises(StopRun):
        engine.run()
    saved = load_checkpoint(run_dir)
    assert saved["state"]["generation"] == 1 and not saved["state"]["finished"]
    resumed = run_engine(settings, run_dir, state=saved["state"])
    assert picks(resumed) == picks(whole)
