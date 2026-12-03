"""Оценка кандидата — функция приспособленности, «вознаграждение» (SPEC.md, раздел 14).

Две цели по умолчанию: F1 — стойкость S (больше — лучше), F2 — трудоёмкость T
в минутах на эталонное сообщение с учётом ошибок (меньше — лучше).

Стойкость. Для каждой пары (атака a, язык ℓ) копятся точности r из всех
прогонов кандидата (обучающие атаки уровней 1 и 2). r̄ — среднее (настройка
«консервативно» — максимум); u(a, ℓ) = clip(1 − (r̄ − b_ℓ)/(1 − b_ℓ), 0, 1);
S_ℓ = w_att · min_a u(a, ℓ) + w_chk · Σ_c w_c · s_c(ℓ); S — минимум (или
среднее) S_ℓ по языкам. Поправка на неполноту: S_eff = S − κ · (1 − покрытие),
покрытие — доля применимых пар (тип обучающей атаки, язык), уже испытанных.

Трудоёмкость. T0 = (подготовка + операций_на_букву × L) × секунд_на_операцию / 60;
E — доля испорченного открытого текста после одной ручной ошибки отправителя
(неверный символ, пропуск, перестановка соседних) на случайном этапе, среднее
по опытам; «испорчено» — сколько правок (расстояние Левенштейна) нужно, чтобы
восстановить текст; T = T0 · (1 + λ · E). Берётся самый трудоёмкий из языков.

Жёсткие ограничения: нарушитель всегда хуже любого допустимого кандидата,
а среди нарушителей лучше тот, у кого нарушение меньше. Для NSGA-II это
сделано значениями целей: у нарушителя S = −10 − v, T = 10⁶ · (1 + v).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from numba import njit

from app.attacks.bruteforce import brute_force_total
from app.attacks.checks import weighted_checks
from app.attacks.layered import TRANSPOSITION_OPS, outer_block
from app.core import kernels as K
from app.core.genome import COORDS, DIGITS, OPS, Genome, GenomeError, build_pipeline

INFEASIBLE_S = -10.0
INFEASIBLE_T = 1e6
FAMILY_WORDS = {            # слова шаблона режима A → семейства операций
    "замена": "substitution", "многоалфавитная": "polyalphabetic", "дробление": "fractionation",
    "гамма": "gamma", "перестановка": "transposition", "индикатор": "indicator", "любая": "*", "*": "*",
}


# ------------------------------------------------------------------ накопленные результаты

@dataclass
class CandidateStats:
    """Всё, что известно о геноме. Одинаковые геномы не пересчитываются с нуля,
    а получают дополнительные испытания (результаты копятся)."""

    genome: str
    accuracies: dict = field(default_factory=dict)    # "T2|ru" → [точности] обучающих атак (уровни 1–2)
    inapplicable: dict = field(default_factory=dict)  # "T6|ru" → сколько раз оказалась неприменима
    checks: dict = field(default_factory=dict)        # "ru" → {"C1": [оценки], …}
    applicable: dict = field(default_factory=dict)    # "ru" → [статически применимые обучающие атаки]
    static: dict = field(default_factory=dict)        # "ru" → [все статически применимые атаки]
    runs: int = 0                                     # прогонов уровня 1
    l2_runs: int = 0                                  # испытаний уровня 2
    attacks: int = 0                                  # атак всего
    cost: dict | None = None                          # трудоёмкость (считается один раз)
    violation: float = 0.0
    problems: list = field(default_factory=list)
    l3: dict = field(default_factory=dict)            # "ru" → "T2×5" → "400" → [точности]
    born: int = 0                                     # поколение, где появился впервые
    reversible: bool = True

    def add_attacks(self, lang: str, results: list[dict], training: list[str]) -> None:
        for result in results:
            self.attacks += 1
            key = f"{result['attack']}|{lang}"
            if not result["applicable"]:
                self.inapplicable[key] = self.inapplicable.get(key, 0) + 1
            elif result["attack"] in training and not result["extra"].get("boost"):
                self.accuracies.setdefault(key, []).append(float(result["accuracy"]))

    def add_checks(self, lang: str, scores: dict) -> None:
        bucket = self.checks.setdefault(lang, {})
        for code, value in scores.items():
            if code.startswith("C"):
                bucket.setdefault(code, []).append(float(value))

    def add_level3(self, lang: str, result: dict, length: int) -> None:
        boost = result["extra"].get("boost")
        name = result["attack"] + (f"×{boost:g}" if boost else "")
        bucket = self.l3.setdefault(lang, {}).setdefault(name, {})
        bucket.setdefault(str(length), []).append(float(result["accuracy"]) if result["applicable"] else None)
        self.attacks += 1

    def tried(self, lang: str, code: str) -> int:
        return len(self.accuracies.get(f"{code}|{lang}", ()))


def unit(r: float, baseline: float) -> float:
    """u = clip(1 − (r − b)/(1 − b), 0, 1): 1 — атака не лучше угадывания, 0 — взлом."""
    return float(min(1.0, max(0.0, 1.0 - (r - baseline) / (1.0 - baseline))))


def strength(stats: CandidateStats, settings, langs: list[str], baselines: dict,
             training: list[str]) -> dict:
    """S, S_eff, стойкость по языкам (обычная и с поправкой), покрытие."""
    aggregate = np.max if settings["fitness.attack_aggregate"] == "max" else np.mean
    w_att, w_chk, kappa = settings["fitness.w_att"], settings["fitness.w_chk"], settings["fitness.kappa"]
    by_lang, by_lang_eff, worst = {}, {}, {}
    pairs_total = pairs_tried = 0
    for lang in langs:
        b = baselines[lang]
        units = {}
        for code in training:
            values = stats.accuracies.get(f"{code}|{lang}")
            if values:
                units[code] = unit(float(aggregate(values)), b)
        attack_part = min(units.values()) if units else 1.0
        worst[lang] = min(units, key=units.get) if units else ""
        scores = {code: float(np.mean(v)) for code, v in stats.checks.get(lang, {}).items() if v}
        check_part = weighted_checks(scores, settings) if scores else 0.0
        s_lang = w_att * attack_part + w_chk * check_part
        total = tried = 0
        for code in stats.applicable.get(lang, training):
            if code not in training:
                continue
            key = f"{code}|{lang}"
            if stats.inapplicable.get(key) and not stats.accuracies.get(key):
                continue                              # оказалась неприменимой — в покрытие не входит
            total += 1
            tried += bool(stats.accuracies.get(key))
        pairs_total += total
        pairs_tried += tried
        by_lang[lang] = s_lang
        by_lang_eff[lang] = s_lang - kappa * (1.0 - (tried / total if total else 1.0))
    if not by_lang:
        return {"S": 0.0, "S_eff": 0.0, "by_lang": {}, "by_lang_eff": {}, "coverage": 0.0, "weakest": {}}
    values = list(by_lang.values())
    s = min(values) if settings["fitness.language_aggregate"] == "min" else float(np.mean(values))
    coverage = pairs_tried / pairs_total if pairs_total else 1.0
    return {"S": s, "S_eff": s - kappa * (1.0 - coverage), "by_lang": by_lang, "by_lang_eff": by_lang_eff,
            "coverage": coverage, "weakest": worst}


# ------------------------------------------------------------------ применимость атак

def length_preserving(pipeline, rng) -> bool:
    """Длина шифртекста всегда равна длине открытого текста (нужно атакам T1 и T6)."""
    for n in (97, 300):
        x = rng.integers(0, pipeline.ctx.size, n).astype(np.int32)
        keys, _ = pipeline.random_key(rng)
        if len(pipeline.encrypt(x, keys)) != n:
            return False
    return True


def static_applicable(pipeline, settings, rng) -> set[str]:
    """Какие атаки вообще могут сработать на этой цепочке (T6 ещё проверит период)."""
    codes = {"T2", "T4", "T5"}
    if length_preserving(pipeline, rng):
        codes |= {"T1", "T6"}
    if outer_block(pipeline) is not None:
        codes.add("T3")
    total = brute_force_total(pipeline)
    if 0 <= total <= 2 ** settings["attacks.T7.max_keyspace_bits"]:
        codes.add("T7")
    return {code for code in codes if settings[f"attacks.{code}.enabled"]}


# ------------------------------------------------------------------ трудоёмкость

@njit(cache=True)
def edit_distance(a, b):
    """Расстояние Левенштейна: сколько вставок, удалений и замен превращают a в b."""
    n, m = a.shape[0], b.shape[0]
    previous = np.arange(m + 1)
    current = np.empty(m + 1, np.int64)
    for i in range(1, n + 1):
        current[0] = i
        for j in range(1, m + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
        previous, current = current, previous
    return previous[m]


def simulate_error(pipeline, keys, plaintext, rng) -> float:
    """Одна ручная ошибка отправителя на случайном этапе; доля испорченного текста."""
    steps = pipeline.encrypt_steps(plaintext, keys)
    stages = len(pipeline.specs)
    s = int(rng.integers(0, stages))
    data = steps[s + 1].copy()
    size = int(pipeline.sizes[s + 1])
    kind = int(rng.integers(0, 3)) if len(data) >= 2 else 0
    if len(data) == 0:
        return 0.0
    if kind == 0:                                     # неверный символ
        i = int(rng.integers(0, len(data)))
        data[i] = (data[i] + int(rng.integers(1, max(size, 2)))) % max(size, 2)
    elif kind == 1:                                   # пропущенный символ
        data = np.delete(data, int(rng.integers(0, len(data))))
    else:                                             # переставлены соседние символы
        i = int(rng.integers(0, len(data) - 1))
        data[i], data[i + 1] = data[i + 1], data[i]
    offsets = pipeline.offsets
    for j in range(s + 1, stages):                    # дальше отправитель шифрует без ошибок
        data = K.stage_encrypt(pipeline.ops[j], pipeline.params[j], keys[offsets[j]:offsets[j + 1]],
                               data.astype(np.int32), pipeline.sizes[j], pipeline.sizes[j + 1])
    guess = pipeline.decrypt(data, keys)
    # Испорчено столько, сколько правок нужно, чтобы восстановить текст: пропуск одной буквы
    # в простой замене портит одну букву, а сдвиг в перестановке — много.
    return min(1.0, float(edit_distance(guess.astype(np.int32), plaintext.astype(np.int32))) / len(plaintext))


def cost_for(pipeline, settings, rng) -> dict:
    """T0, E и T для одного языка."""
    prep, per_letter, growth = pipeline.cost()
    length = settings["cost.reference_length"]
    minutes0 = (prep + per_letter * length) * settings["cost.seconds_per_op"] / 60.0
    trials = max(1, settings["cost.error_trials"])
    probs = np.asarray(pipeline.ctx.unigram[:pipeline.ctx.size], dtype=float)
    probs = probs / probs.sum() if probs.sum() > 0 else None
    spread = 0.0
    for _ in range(trials):
        plaintext = rng.choice(pipeline.ctx.size, size=length, p=probs).astype(np.int32)
        keys, _ = pipeline.random_key(rng)
        spread += simulate_error(pipeline, keys, plaintext, rng)
    spread /= trials
    return {"prep": prep, "per_letter": per_letter, "growth": growth, "minutes0": minutes0,
            "error": spread, "minutes": minutes0 * (1.0 + settings["cost.lambda"] * spread)}


def combined_cost(per_lang: dict) -> dict:
    """Итог по языкам: самый трудоёмкий язык (время, рост длины) и среднее распространение ошибок."""
    worst = max(per_lang.values(), key=lambda c: c["minutes"])
    result = dict(worst)
    result["error"] = float(np.mean([c["error"] for c in per_lang.values()]))
    result["per_lang"] = per_lang
    return result


def max_minutes(settings) -> float:
    """Наибольшее допустимое время (точка отсчёта гиперобъёма)."""
    ops = settings["constraints.max_prep_ops"] + settings["constraints.max_ops_per_letter"] \
        * settings["cost.reference_length"]
    return ops * settings["cost.seconds_per_op"] / 60.0 * (1.0 + settings["cost.lambda"])


# ------------------------------------------------------------------ ограничения

def parse_template(text: str) -> list[str]:
    """«дробление → гамма → перестановка» → ["fractionation", "gamma", "transposition"]."""
    parts = [p.strip().lower() for p in text.replace("→", ",").replace(">", ",").replace(";", ",").split(",")]
    families = []
    for part in parts:
        if not part:
            continue
        if part not in FAMILY_WORDS:
            raise ValueError(f"неизвестный класс операции «{part}»; можно: " + ", ".join(FAMILY_WORDS))
        families.append(FAMILY_WORDS[part])
    return families


def max_stages(settings, mode: str) -> int:
    return settings["mode_b.max_stages"] if mode == "B" else settings["mode_a.max_stages"]


def violations(genome: Genome, contexts: dict, settings) -> tuple[float, list[str], dict]:
    """Сумма нарушений (0 — допустим), их описания и цепочки по языкам."""
    total, problems, pipelines = 0.0, [], {}

    def add(amount: float, text: str) -> None:
        nonlocal total
        total += amount
        problems.append(text)

    limit = max_stages(settings, genome.mode)
    if len(genome) > limit:
        add(len(genome) - limit, f"этапов {len(genome)} > {limit}")
    for lang, ctx in contexts.items():
        try:
            pipelines[lang] = build_pipeline(genome, ctx)
        except GenomeError as exc:
            add(10.0, f"{lang}: {exc}")
    if len(pipelines) < len(contexts):
        return total, problems, pipelines
    if not settings["genome.allow_digit_ciphertext"] and any(p.kinds[-1] == DIGITS for p in pipelines.values()):
        add(1.0, "цифровой шифртекст запрещён")
    if any(p.kinds[-1] == COORDS for p in pipelines.values()):
        add(10.0, "шифртекст из координат (нет MERGE в конце)")
    material = max(p.material_chars() for p in pipelines.values())
    if material > settings["keys.max_material_chars"]:
        add((material - settings["keys.max_material_chars"]) / settings["keys.max_material_chars"],
            f"ключ {material} симв. > {settings['keys.max_material_chars']}")
    bits = min(p.keyspace_bits() for p in pipelines.values())
    need = settings["keys.min_keyspace_bits"]
    if bits < need and settings["keys.keyspace_mode"] == "hard":
        add((need - bits) / need, f"ключ {bits:.0f} бит < {need}")
    costs = [p.cost() for p in pipelines.values()]
    prep = max(c[0] for c in costs)
    per_letter = max(c[1] for c in costs)
    growth = max(c[2] for c in costs)
    if per_letter > settings["constraints.max_ops_per_letter"]:
        limit_ops = settings["constraints.max_ops_per_letter"]
        add((per_letter - limit_ops) / limit_ops, f"операций на букву {per_letter:.1f} > {limit_ops:g}")
    if prep > settings["constraints.max_prep_ops"]:
        add((prep - settings["constraints.max_prep_ops"]) / settings["constraints.max_prep_ops"],
            f"подготовка {prep:.0f} > {settings['constraints.max_prep_ops']}")
    if growth > settings["constraints.max_length_growth"]:
        add((growth - settings["constraints.max_length_growth"]) / settings["constraints.max_length_growth"],
            f"рост длины {growth:.2f} > {settings['constraints.max_length_growth']:g}")
    ops = [stage.op for stage in genome.stages]
    if genome.mode == "A":
        for op in ops:
            if op in settings["mode_a.forbidden_ops"] or not settings.get(f"mode_a.ops.{op}.enabled", True):
                add(1.0, f"операция {op} выключена или запрещена")
        for op in settings["mode_a.required_ops"]:
            if op not in ops:
                add(1.0, f"нет обязательной операции {op}")
        codes = [OPS[op].code for op in ops]
        if settings["mode_a.order.last_stage_transposition"] and codes and codes[-1] not in TRANSPOSITION_OPS:
            add(1.0, "последний этап — не перестановка")
        run_limit = settings["mode_a.order.max_consecutive_transpositions"]
        if run_limit > 0:
            run = longest = 0
            for code in codes:
                run = run + 1 if code in TRANSPOSITION_OPS else 0
                longest = max(longest, run)
            if longest > run_limit:
                add(1.0, f"перестановок подряд {longest} > {run_limit}")
        template = parse_template(settings["mode_a.template"]) if settings["mode_a.template"].strip() else []
        if template:
            if len(template) != len(ops):
                add(1.0, "цепочка не по шаблону (число этапов)")
            else:
                for family, op in zip(template, ops):
                    if family != "*" and OPS[op].family != family:
                        add(1.0, f"этап {op} не по шаблону")
    elif settings["mode_b.require_nonlinear_and_transposition"]:
        families = {OPS[op].family for op in ops}
        if not families & {"substitution", "fractionation"} or "transposition" not in families:
            add(1.0, "нужны нелинейная замена и перестановка")
    return total, problems, pipelines


# ------------------------------------------------------------------ цели

def objectives(stats: CandidateStats, power: dict, settings) -> tuple[float, ...]:
    """Значения целей для DEAP (знак учтён весами: S → max, T и длина ключа → min)."""
    mode = settings["fitness.objectives"]
    v = stats.violation
    if v > 0 or stats.cost is None:
        v = max(v, 1.0)
        bad = INFEASIBLE_T * (1.0 + v)
        if mode == "one":
            return (INFEASIBLE_S - v,)
        if mode == "three":
            return (INFEASIBLE_S - v, bad, bad)
        return (INFEASIBLE_S - v, bad)
    s_eff = power["S_eff"]
    if settings["keys.keyspace_mode"] == "soft":
        bits = stats.cost.get("bits", settings["keys.min_keyspace_bits"])
        need = settings["keys.min_keyspace_bits"]
        s_eff -= max(0.0, (need - bits) / need)
    minutes = stats.cost["minutes"]
    if mode == "one":
        return (s_eff - settings["fitness.single.alpha"] * minutes / 60.0
                - settings["fitness.single.beta"] * stats.cost["error"],)
    if mode == "three":
        return (s_eff, minutes, float(stats.cost.get("material", 0)))
    return (s_eff, minutes)


def weights(settings) -> tuple[float, ...]:
    mode = settings["fitness.objectives"]
    if mode == "one":
        return (1.0,)
    if mode == "three":
        return (1.0, -1.0, -1.0)
    return (1.0, -1.0)


def hypervolume(points: list[tuple[float, float]], max_t: float) -> float:
    """Гиперобъём в двух измерениях (S вверх, T влево) от точки (S = 0, T = max_t)."""
    useful = sorted((t, s) for s, t in points if s > 0 and t < max_t)
    area, best_s = 0.0, 0.0
    for i, (t, s) in enumerate(useful):
        best_s = max(best_s, s)
        next_t = useful[i + 1][0] if i + 1 < len(useful) else max_t
        area += (next_t - t) * best_s
    return area


def wilson(successes: int, trials: int, z: float = 1.96) -> tuple[float, float]:
    """Интервал Уилсона для доли взломов."""
    if trials == 0:
        return 0.0, 1.0
    p = successes / trials
    centre = (p + z * z / (2 * trials)) / (1 + z * z / trials)
    half = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials)) / (1 + z * z / trials)
    return max(0.0, centre - half), min(1.0, centre + half)


def level3_summary(stats: CandidateStats, threshold: float) -> dict:
    """Итог уровня 3 по языкам: минимальная длина взлома (большинство повторов
    взломано хотя бы одной атакой), какие атаки ломали и на какой длине."""
    summary = {}
    for lang, by_attack in stats.l3.items():
        lengths = sorted({int(length) for bucket in by_attack.values() for length in bucket})
        broken_at, attacks = None, {}
        for name, bucket in by_attack.items():
            rows = {}
            for length in lengths:
                values = bucket.get(str(length), [])
                applicable = [v for v in values if v is not None]
                hits = sum(v >= threshold for v in applicable)
                rows[str(length)] = {"broken": hits, "trials": len(applicable), "of": len(values),
                                     "mean": float(np.mean(applicable)) if applicable else None,
                                     "wilson": wilson(hits, len(applicable))}
            attacks[name] = rows
        for length in lengths:
            for rows in attacks.values():
                row = rows.get(str(length))
                if row and row["trials"] and row["broken"] * 2 > row["trials"]:
                    broken_at = length
                    break
            if broken_at is not None:
                break
        failed = sorted(name for name, rows in attacks.items()
                        if any(r["trials"] and r["broken"] * 2 > r["trials"] for r in rows.values()))
        passed = sorted(name for name, rows in attacks.items()
                        if name not in failed and any(r["trials"] for r in rows.values()))
        summary[lang] = {"min_break_length": broken_at, "max_length": lengths[-1] if lengths else None,
                         "attacks": attacks, "failed": failed, "passed": passed}
    return summary
