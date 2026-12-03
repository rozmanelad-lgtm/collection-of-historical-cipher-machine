"""Задачи для отдельного процесса: проверка оценщика, скорость, атаки на один шифр.

Каждая задача получает папку настроек и все значения настроек (как в окне
программы), сама загружает корпуса и модели и возвращает обычные словари:
их можно передать из процесса в процесс и сохранить в JSON.
"""

from __future__ import annotations

import numpy as np

from app import paths
from app.attacks.calibration import calibrate, measure_speed, result_dict
from app.attacks.checks import run_checks, weighted_checks
from app.attacks.common import lang_data, make_trial
from app.attacks.suite import reserve_attacks, run_attack, training_attacks
from app.config.loader import Settings
from app.core.genome import Genome


def settings_from(user_dir: str, values: dict) -> Settings:
    paths.configure_numba_cache()
    settings = Settings.load(user_dir)
    settings.update(values)
    return settings


def calibration_job(user_dir: str, values: dict, languages: list, seed: int, progress=None) -> dict:
    settings = settings_from(user_dir, values)
    return calibrate(settings, languages, np.random.default_rng(seed), progress)


def speed_job(user_dir: str, values: dict, languages: list, seed: int, progress=None) -> dict:
    settings = settings_from(user_dir, values)
    return measure_speed(settings, languages, np.random.default_rng(seed), progress=progress)


def cipher_attack_job(user_dir: str, values: dict, chain: str, lang: str, level: int, length: int,
                      seed: int, with_reserve: bool, progress=None) -> dict:
    """Все включённые обучающие (и, по желанию, резервные) атаки на один шифр и проверки C1–C6."""
    settings = settings_from(user_dir, values)
    rng = np.random.default_rng(seed)
    data = lang_data(lang, settings)
    genome = Genome.parse(chain if ":" in chain else "A:" + chain)
    plan = [(code, 1.0) for code in training_attacks(settings)]
    if with_reserve:
        plan += reserve_attacks(settings)
    results = []
    for done, (code, boost) in enumerate(plan, 1):
        results.append(result_dict(run_attack(code, genome, data, settings, level, length, rng, boost)))
        if progress:
            progress(done, len(plan) + 1, f"атака {code}" + (f" ×{boost:g}" if boost != 1.0 else ""))
    trial = make_trial(genome, data, length, rng)
    checks = run_checks(trial, data, settings, rng)
    if progress:
        progress(len(plan) + 1, len(plan) + 1, "проверки")
    return {"chain": chain, "lang": lang, "level": level, "length": length,
            "baseline": data.model.baseline, "threshold": settings["attacks.broken_threshold"],
            "attacks": results, "checks": {k: float(v) for k, v in checks.items()},
            "checks_total": weighted_checks(checks, settings)}
