"""Величины, которые вычисляются из настроек и не хранятся отдельно."""

from __future__ import annotations

import math

ATTACK_CODES = ("T1", "T2", "T3", "T4", "T5", "T6", "T7")


def total_runs(s) -> int:
    """Прогонов всего = популяция × поколения (раздел 17)."""
    return s["ga.population"] * s["ga.generations"]


def l2_candidates(s) -> int:
    """Сколько лучших кандидатов поколения идёт на уровень 2 (не меньше одного)."""
    return max(1, math.ceil(round(s["ga.population"] * s["ladder.l2.top_fraction"], 9)))


def l3_attack_types(s) -> int:
    """Типов атак на уровне 3: все включённые обучающие и резервные плюс усиленные."""
    count = sum(1 for code in ATTACK_CODES if s[f"attacks.{code}.enabled"])
    if s["attacks.reserve_boost.enabled"]:
        count += sum(1 for code in s["attacks.reserve_boost.attacks"]
                     if s[f"attacks.{code}.enabled"])
    return count


def attack_counts(s, languages=None) -> tuple[int, int, int]:
    """Атак на уровнях 1, 2 и 3 (с учётом языков и перезапусков)."""
    langs = len(s["run.languages"] if languages is None else languages)
    level1 = total_runs(s) * s["ladder.l1.attacks_per_run"]
    level2 = l2_candidates(s) * s["ga.generations"] * s["ladder.l2.extra_attacks"]
    level3 = (s["ladder.l3.max_finalists"] * l3_attack_types(s)
              * len(s["ladder.l3.text_lengths"]) * s["ladder.l3.repeats"])
    factor = langs * s["ga.restarts"]
    return level1 * factor, level2 * factor, level3 * factor


def estimate_attacks(s, languages=None) -> int:
    """Ориентировочное число атак за весь прогон (как в таблице раздела 17).

    Уровень 1: каждый прогон × атак на прогон.
    Уровень 2: лучшие в каждом поколении × дополнительных атак.
    Уровень 3: финалисты × типы атак × длины текста × повторы.
    Всё — на каждом выбранном языке и для каждого перезапуска.
    """
    return sum(attack_counts(s, languages))
