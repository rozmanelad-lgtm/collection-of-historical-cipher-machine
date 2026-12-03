"""Калибровка оценщика и скорости (SPEC.md, разделы 13 и 18).

Проверка оценщика. Атаки должны взламывать заведомо слабые шифры на тексте
300 букв во всех выбранных языках с точностью не ниже 0,9:
  * простую замену (A1);
  * Виженера с периодом 5 (A2);
  * одинарную перестановку по столбцам (A9) наибольшей ширины из настройки
    (по умолчанию 10) — самый трудный из допустимых случаев.
Для каждого шифра запускаются все включённые обучающие атаки, засчитывается
лучшая точность.

Контроль. «Шифртекст» — случайный шум, не связанный с открытым текстом. Атаки,
которые работают с одним шифртекстом (T1, T2, T3, T4, T6, T7), не должны найти
больше случайного совпадения: точность каждой должна отличаться от базовой
линии языка не больше чем на допуск (по умолчанию 0,1).

Если калибровка не прошла, прогон не запускается и показывается отчёт.
Результат — обычные словари и списки (их можно передать между процессами
и сохранить в calibration.json).
"""

from __future__ import annotations

import os
import time
from dataclasses import asdict, replace

import numpy as np

from app.attacks.common import AttackResult, lang_data, make_trial, sa_params
from app.attacks.suite import ATTACK_FUNCTIONS, training_attacks
from app.config import derived
from app.core.genome import Genome, Stage
from app.evolve.benchmarks import BENCHMARKS

WEAK_CIPHERS = ("simple", "vigenere", "columnar")
CONTROL_ATTACKS = ("T1", "T2", "T3", "T4", "T6", "T7")    # работают с одним шифртекстом


def weak_genomes(settings) -> dict[str, tuple[str, Genome]]:
    """Слабые шифры калибровки: имя → (название, геном)."""
    period = settings["calibration.vigenere_period"]
    width = settings["calibration.max_columnar_width"]
    keyword = settings["keys.keyword_length"][1]
    return {
        "simple": ("Простая замена", Genome((Stage("A1", (keyword,)),))),
        "vigenere": (f"Виженер, период {period}", Genome((Stage("A2", (0, period)),))),
        "columnar": (f"Перестановка по столбцам, ширина {width}", Genome((Stage("A9", (width,)),))),
    }


def result_dict(result: AttackResult) -> dict:
    data = asdict(result)
    data["extra"] = {key: (value.item() if hasattr(value, "item") else value)
                     for key, value in data["extra"].items()}
    return data


def calibrate(settings, languages=None, rng=None, progress=None) -> dict:
    """Проверка оценщика. progress(сделано, всего, текст) — для окна программы."""
    rng = rng or np.random.default_rng()
    languages = list(settings["run.languages"] if languages is None else languages)
    length = settings["calibration.text_length"]
    threshold = settings["calibration.min_accuracy"]
    tolerance = settings["calibration.control_tolerance"]
    attacks = training_attacks(settings)
    control_attacks = [code for code in attacks if code in CONTROL_ATTACKS]
    ciphers = weak_genomes(settings)
    total = len(languages) * (len(ciphers) * len(attacks) + len(control_attacks))
    done = 0
    started = time.perf_counter()
    rows, controls = [], []

    def step(text: str) -> None:
        nonlocal done
        done += 1
        if progress:
            progress(done, total, text)

    for lang in languages:
        data = lang_data(lang, settings)
        for name, (title, genome) in ciphers.items():
            results = []
            for code in attacks:
                trial = make_trial(genome, data, length, rng)
                results.append(ATTACK_FUNCTIONS[code](trial, data, settings, 1, rng))
                step(f"{lang.upper()}: {title} — {code}")
            applicable = [r for r in results if r.applicable]
            best = max(applicable, key=lambda r: r.accuracy) if applicable else None
            rows.append({"lang": lang, "cipher": name, "title": title,
                         "best_attack": best.attack if best else "",
                         "accuracy": best.accuracy if best else 0.0,
                         "passed": bool(best and best.accuracy >= threshold),
                         "attacks": [result_dict(r) for r in results]})
        # Контроль: шум вместо шифртекста.
        genome = ciphers["simple"][1]
        results = []
        for code in control_attacks:
            trial = make_trial(genome, data, length, rng)
            noise = rng.integers(0, int(trial.pipeline.sizes[-1]), len(trial.ciphertext)).astype(np.int32)
            results.append(ATTACK_FUNCTIONS[code](replace(trial, ciphertext=noise), data, settings, 1, rng))
            step(f"{lang.upper()}: контроль — {code}")
        applicable = [r for r in results if r.applicable]
        worst = max(applicable, key=lambda r: abs(r.accuracy - data.model.baseline)) if applicable else None
        controls.append({"lang": lang, "baseline": data.model.baseline,
                         "accuracy": worst.accuracy if worst else data.model.baseline,
                         "attack": worst.attack if worst else "",
                         "passed": all(abs(r.accuracy - data.model.baseline) <= tolerance for r in applicable),
                         "attacks": [result_dict(r) for r in results]})
    passed = all(row["passed"] for row in rows) and all(c["passed"] for c in controls)
    return {"passed": passed, "languages": languages, "text_length": length,
            "min_accuracy": threshold, "control_tolerance": tolerance,
            "attacks": attacks, "rows": rows, "control": controls,
            "seconds": time.perf_counter() - started}


# ------------------------------------------------------------------ скорость

def worker_count(settings) -> int:
    """Число процессов: из настройки или «ядер − 1» (не меньше одного)."""
    if settings["perf.processes"] > 0:
        return int(settings["perf.processes"])
    return max(1, (os.cpu_count() or 2) - 1)


def measure_speed(settings, languages=None, rng=None, repeats: int = 3, progress=None) -> dict:
    """Скорость атаки T2 уровня 1 на 300 буквах и ожидаемое время прогона с текущими
    настройками. Замер — на VIC-подобном эталоне из четырёх этапов: такие цепочки
    типичны для финалистов, а на коротких цепочках время сильно занижается."""
    rng = rng or np.random.default_rng()
    languages = list(settings["run.languages"] if languages is None else languages)
    genome = BENCHMARKS["vic"][1]
    length = settings["ladder.l1.text_length"]
    iterations, restarts = sa_params(settings, 1)
    times = []
    total = len(languages) * (repeats + 1)
    done = 0
    for lang in languages:
        data = lang_data(lang, settings)
        for attempt in range(repeats + 1):            # первый раз — прогрев (загрузка кода numba)
            trial = make_trial(genome, data, length, rng)
            result = ATTACK_FUNCTIONS["T2"](trial, data, settings, 1, rng)
            if attempt:
                times.append(result.seconds)
            done += 1
            if progress:
                progress(done, total, f"{lang.upper()}: замер {attempt}")
    per_attack = float(np.median(times)) if times else 0.0
    per_10k = per_attack / max(1, iterations * restarts) * 10000
    workers = worker_count(settings)
    attacks = derived.estimate_attacks(settings, languages)
    return {"seconds_per_attack": per_attack, "ms_per_10k_iterations": per_10k * 1000,
            "attacks_per_second": workers / per_attack if per_attack > 0 else 0.0,
            "workers": workers, "estimated_attacks": attacks,
            "estimated_hours": estimated_seconds(settings, languages, per_attack) / workers / 3600,
            "languages": languages}


def estimated_seconds(settings, languages, per_attack: float) -> float:
    """Время всех атак прогона: атаки уровней 2 и 3 дороже — больше итераций и длиннее тексты."""
    s = settings
    level1, level2, level3 = derived.attack_counts(s, languages)
    budget1 = s["ladder.l1.sa_iterations"] * s["ladder.l1.sa_restarts"]
    length1 = s["ladder.l1.text_length"]
    ratio2 = (s["ladder.l2.sa_iterations"] * s["ladder.l2.sa_restarts"] / budget1
              * float(np.mean(s["ladder.l2.text_lengths"])) / length1)
    ratio3 = (s["ladder.l3.sa_iterations"] * s["ladder.l3.sa_restarts"] / budget1
              * float(np.mean(s["ladder.l3.text_lengths"])) / length1)
    types = max(1, derived.l3_attack_types(s))
    boosted = len(s["attacks.reserve_boost.attacks"]) if s["attacks.reserve_boost.enabled"] else 0
    multiplier = s["attacks.reserve_boost.multiplier"]
    ratio3 *= (types - boosted + boosted * multiplier * multiplier) / types   # усиленные — в m² дороже
    return per_attack * (level1 + level2 * ratio2 + level3 * ratio3)
