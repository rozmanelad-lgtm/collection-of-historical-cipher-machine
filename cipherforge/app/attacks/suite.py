"""Набор атак T1–T7 (SPEC.md, раздел 13): запуск по коду, обучающие и резервные.

Для каждой атаки берётся новый случайный ключ и новый отрывок из отложенной
части корпуса. Неприменимая атака возвращается с флагом applicable=False и
не считается пройденной.
"""

from __future__ import annotations

import numpy as np

from app.attacks.bruteforce import attack_t7
from app.attacks.common import AttackResult, LangData, make_trial
from app.attacks.depth import attack_t5
from app.attacks.known_plaintext import attack_t4
from app.attacks.layered import attack_t3
from app.attacks.mono import attack_t1
from app.attacks.periodic import attack_t6
from app.attacks.sa_generic import attack_t2
from app.config.derived import ATTACK_CODES
from app.core.genome import Genome

ATTACK_FUNCTIONS = {"T1": attack_t1, "T2": attack_t2, "T3": attack_t3, "T4": attack_t4,
                    "T5": attack_t5, "T6": attack_t6, "T7": attack_t7}


def training_attacks(settings) -> list[str]:
    return [code for code in ATTACK_CODES
            if settings[f"attacks.{code}.enabled"] and settings[f"attacks.{code}.role"] == "training"]


def reserve_attacks(settings) -> list[tuple[str, float]]:
    """Резервные атаки: (код, во сколько раз усилена). Усиленные — те же атаки с большим бюджетом."""
    result = [(code, 1.0) for code in ATTACK_CODES
              if settings[f"attacks.{code}.enabled"] and settings[f"attacks.{code}.role"] == "reserve"]
    if settings["attacks.reserve_boost.enabled"]:
        boost = float(settings["attacks.reserve_boost.multiplier"])
        result += [(code, boost) for code in settings["attacks.reserve_boost.attacks"]
                   if settings[f"attacks.{code}.enabled"]]
    return result


def run_attack(code: str, genome: Genome, data: LangData, settings, level: int, length: int,
               rng: np.random.Generator, boost: float = 1.0) -> AttackResult:
    """Одна атака на новом ключе и новом отрывке текста длины length."""
    trial = make_trial(genome, data, length, rng)
    result = ATTACK_FUNCTIONS[code](trial, data, settings, level, rng, boost)
    if boost != 1.0:
        result.extra["boost"] = boost
    return result
