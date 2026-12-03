"""Оценка кандидатов в процессах-исполнителях (SPEC.md, раздел 18).

Каждый процесс один раз загружает корпуса и языковые модели (initializer),
дальше получает задачи — обычные словари — и возвращает результаты тоже
словарями. Задача: геном, зерно случайности и список работ:

  * "checks"      — проверки C1–C6 на каждом языке;
  * "applicable"  — какие атаки вообще применимы (один раз на геном);
  * "cost"        — трудоёмкость и распространение ошибок (один раз на геном);
  * "attacks"     — [{"lang", "attack", "level", "length", "boost"}, …].

Каждая атака — с новым случайным ключом и новым отрывком отложенной части
корпуса. Зёрна задач выводятся из зерна прогона, поэтому результат не зависит
от того, какой процесс и когда взял задачу.
"""

from __future__ import annotations

import numpy as np

from app import paths
from app.attacks.calibration import result_dict
from app.attacks.checks import run_checks
from app.attacks.common import lang_data, make_trial
from app.attacks.suite import run_attack
from app.config.loader import Settings
from app.core.genome import Genome, build_pipeline
from app.evolve.fitness import combined_cost, cost_for, static_applicable

_WORKER: dict = {}


def worker_settings(user_dir: str, values: dict) -> Settings:
    settings = Settings.load(user_dir)
    settings.update(values)
    return settings


def init_worker(user_dir: str, values: dict, languages: list) -> None:
    """Начало работы процесса: настройки прогона, корпуса и модели всех языков."""
    paths.configure_numba_cache()
    settings = worker_settings(user_dir, values)
    _WORKER["settings"] = settings
    _WORKER["data"] = {lang: lang_data(lang, settings) for lang in languages}


def reversible(pipeline, rng) -> bool:
    """Выборочная проверка обратимости (провал — ошибка в коде)."""
    for n in (1, 37, 300):
        x = rng.integers(0, pipeline.ctx.size, n).astype(np.int32)
        keys, _ = pipeline.random_key(rng)
        if not np.array_equal(pipeline.decrypt(pipeline.encrypt(x, keys), keys), x):
            return False
    return True


def evaluate(task: dict) -> dict:
    """Выполнить одну задачу (в процессе-исполнителе или в этом же процессе)."""
    settings, data = _WORKER["settings"], _WORKER["data"]
    rng = np.random.default_rng(task["seed"])
    genome = Genome.parse(task["genome"])
    out = {"genome": task["genome"], "langs": {}, "attacks": [], "cost": None, "attack_count": 0}
    pipelines = {lang: build_pipeline(genome, d.ctx) for lang, d in data.items()}
    for lang, pipeline in pipelines.items():
        info = {"reversible": reversible(pipeline, rng)}
        if task.get("applicable"):
            info["applicable"] = sorted(static_applicable(pipeline, settings, rng))
        if task.get("checks"):
            trial = make_trial(genome, data[lang], settings["ladder.l1.text_length"], rng, pipeline=pipeline)
            checks = run_checks(trial, data[lang], settings, rng)
            info["checks"] = {k: float(v) for k, v in checks.items()}
        out["langs"][lang] = info
    if task.get("cost"):
        per_lang = {lang: cost_for(p, settings, rng) for lang, p in pipelines.items()}
        cost = combined_cost(per_lang)
        cost["material"] = max(p.material_chars() for p in pipelines.values())
        cost["bits"] = min(p.keyspace_bits() for p in pipelines.values())
        out["cost"] = cost
    for job in task.get("attacks", ()):
        result = run_attack(job["attack"], genome, data[job["lang"]], settings, job["level"],
                            job["length"], rng, job.get("boost", 1.0))
        out["attacks"].append({"lang": job["lang"], "level": job["level"], "length": job["length"],
                               "result": result_dict(result)})
        out["attack_count"] += 1
    return out
