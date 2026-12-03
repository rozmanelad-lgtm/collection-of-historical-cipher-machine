"""Операторы генетического алгоритма (SPEC.md, раздел 16): случайный геном,
скрещивание, мутации, починка типов.

Годный геном — согласованная по типам цепочка из 1…K этапов, которая строится
на всех выбранных языках, не даёт запрещённого цифрового шифртекста и (если
задан) соответствует шаблону режима A. Остальные ограничения (размер ключа,
трудоёмкость) проверяет функция приспособленности.

Скрещивание — одноточечное (или двухточечное) в точках, где совпадает тип
данных; у одинаковых операций — обмен параметрами. Если потомок не годится,
он чинится заменой этапа на стыке; не вышло — остаётся родитель (отказ).
"""

from __future__ import annotations

import numpy as np

from app.core.genome import COORDS, DIGITS, LETTERS, OPS, Genome, GenomeError, Stage, build_pipeline, nearby
from app.core.ops_classic import classic
from app.evolve.fitness import max_stages, parse_template

MUTATIONS = ("change_param", "replace_stage", "insert_stage", "delete_stage", "swap_stages",
             "keyword_length")


def mode_ops(mode: str) -> tuple[str, ...]:
    if mode == "B":
        from app.core.atoms import ATOM_OPS
        return ATOM_OPS
    return classic.CLASSIC_OPS


def allowed_ops(settings, mode: str) -> list[str]:
    """Операции, из которых можно собирать шифры в этом режиме."""
    if mode == "B":
        return [op for op in mode_ops("B") if settings[f"mode_b.atoms.{op}.enabled"]]
    return [op for op in mode_ops("A")
            if settings[f"mode_a.ops.{op}.enabled"] and op not in settings["mode_a.forbidden_ops"]]


class GenomeFactory:
    """Всё о том, какие геномы годятся и как их менять."""

    def __init__(self, settings, mode: str, contexts: dict, rng: np.random.Generator):
        self.settings, self.mode, self.contexts, self.rng = settings, mode, contexts, rng
        self.ctx = next(iter(contexts.values()))
        self.ops = allowed_ops(settings, mode)
        if not self.ops:
            raise ValueError("Не включено ни одной операции — включите их на вкладке «Методы».")
        self.max_len = max_stages(settings, mode)
        template = settings["mode_a.template"].strip() if mode == "A" else ""
        self.template = parse_template(template) if template else []
        if self.template:
            self.max_len = len(self.template)
        low = max(1, settings["ga.init_min_stages"])
        high = settings["ga.init_max_stages"] or self.max_len
        self.init_range = (min(low, self.max_len), max(min(high, self.max_len), min(low, self.max_len)))
        self.allow_digits = settings["genome.allow_digit_ciphertext"]

    # --- проверки
    def ops_at(self, position: int) -> list[str]:
        if not self.template:
            return self.ops
        family = self.template[position] if position < len(self.template) else None
        return [op for op in self.ops if family in (None, "*") or OPS[op].family == family]

    def valid(self, genome: Genome) -> bool:
        if not 1 <= len(genome) <= self.max_len:
            return False
        if self.template and (len(genome) != len(self.template) or any(
                family != "*" and OPS[stage.op].family != family
                for family, stage in zip(self.template, genome.stages))):
            return False
        if any(stage.op not in self.ops for stage in genome.stages):
            return False
        for ctx in self.contexts.values():
            try:
                pipeline = build_pipeline(genome, ctx)
            except (GenomeError, ValueError, KeyError, IndexError):
                return False
            if pipeline.kinds[-1] == DIGITS and not self.allow_digits:
                return False
            if pipeline.kinds[-1] == COORDS:          # координаты должны снова стать символами (MERGE)
                return False
        return True

    def kinds(self, genome: Genome) -> list[str]:
        """Тип данных перед каждым этапом и после последнего."""
        kinds, kind = [LETTERS], LETTERS
        for stage in genome.stages:
            kind = OPS[stage.op].out_kind(kind)
            kinds.append(kind)
        return kinds

    # --- создание
    def random_stage(self, position: int, kind: str) -> Stage | None:
        options = [op for op in self.ops_at(position) if kind in OPS[op].in_kinds]
        if not options:
            return None
        op = str(self.rng.choice(options))
        return Stage(op, OPS[op].random_params(self.rng, self.ctx))

    def random_genome(self, attempts: int = 400) -> Genome:
        for _ in range(attempts):
            n = len(self.template) if self.template else int(self.rng.integers(self.init_range[0],
                                                                               self.init_range[1] + 1))
            stages, kind = [], LETTERS
            for position in range(n):
                stage = self.random_stage(position, kind)
                if stage is None:
                    break
                stages.append(stage)
                kind = OPS[stage.op].out_kind(kind)
            genome = Genome(tuple(stages), self.mode)
            if len(stages) == n and self.valid(genome):
                return genome
        raise ValueError("Не удаётся собрать ни одного годного шифра: проверьте операции, шаблон "
                         "и запрет цифрового шифртекста.")

    # --- скрещивание
    def crossover(self, a: Genome, b: Genome, two_point: bool = False) -> tuple[Genome, Genome]:
        if a == b:
            return a, b
        same = [(i, j) for i, sa in enumerate(a.stages) for j, sb in enumerate(b.stages)
                if sa.op == sb.op and sa.params != sb.params]
        if same and self.rng.random() < 0.5:           # одинаковые операции — обмен параметрами
            i, j = same[int(self.rng.integers(0, len(same)))]
            child_a = self.replace(a, i, Stage(a.stages[i].op, b.stages[j].params))
            child_b = self.replace(b, j, Stage(b.stages[j].op, a.stages[i].params))
            return self.keep(child_a, a), self.keep(child_b, b)
        ka, kb = self.kinds(a), self.kinds(b)
        if two_point:
            cuts = [(i1, i2, j1, j2)
                    for i1 in range(len(a) + 1) for i2 in range(i1, len(a) + 1)
                    for j1 in range(len(b) + 1) for j2 in range(j1, len(b) + 1)
                    if ka[i1] == kb[j1] and ka[i2] == kb[j2] and (i2 - i1) + (j2 - j1) > 0
                    and a.stages[i1:i2] != b.stages[j1:j2]]
            if cuts:
                i1, i2, j1, j2 = cuts[int(self.rng.integers(0, len(cuts)))]
                child_a = Genome(a.stages[:i1] + b.stages[j1:j2] + a.stages[i2:], self.mode)
                child_b = Genome(b.stages[:j1] + a.stages[i1:i2] + b.stages[j2:], self.mode)
                return self.repaired(child_a, a, i1), self.repaired(child_b, b, j1)
        cuts = [(i, j) for i in range(len(a) + 1) for j in range(len(b) + 1)
                if ka[i] == kb[j] and not (i == 0 and j == 0) and not (i == len(a) and j == len(b))
                and i + len(b) - j >= 1 and j + len(a) - i >= 1]
        if not cuts:
            return a, b
        i, j = cuts[int(self.rng.integers(0, len(cuts)))]
        child_a = Genome(a.stages[:i] + b.stages[j:], self.mode)
        child_b = Genome(b.stages[:j] + a.stages[i:], self.mode)
        return self.repaired(child_a, a, i), self.repaired(child_b, b, j)

    def replace(self, genome: Genome, index: int, stage: Stage) -> Genome:
        stages = list(genome.stages)
        stages[index] = stage
        return Genome(tuple(stages), self.mode)

    def keep(self, child: Genome, parent: Genome) -> Genome:
        return child if self.valid(child) else parent

    def repaired(self, child: Genome, parent: Genome, junction: int) -> Genome:
        """Починка потомка: обрезать лишнее, затем заменить этап на стыке; иначе — родитель."""
        if len(child) > self.max_len:
            child = Genome(child.stages[:self.max_len], self.mode)
        if self.valid(child):
            return child
        for _ in range(20):
            if not child.stages:
                break
            index = min(junction, len(child) - 1)
            kind = self.kinds(child)[index]
            stage = self.random_stage(index, kind)
            if stage is None:
                break
            candidate = self.replace(child, index, stage)
            if self.valid(candidate):
                return candidate
        return parent

    # --- мутации
    def mutate(self, genome: Genome, weights: dict, count: int = 1) -> Genome:
        for _ in range(max(1, count)):
            genome = self.mutate_once(genome, weights)
        return genome

    def mutate_once(self, genome: Genome, weights: dict) -> Genome:
        names = [name for name in MUTATIONS if weights.get(name, 0) > 0]
        if not names:
            return genome
        probs = np.asarray([weights[name] for name in names], dtype=float)
        for _ in range(10):
            name = names[int(self.rng.choice(len(names), p=probs / probs.sum()))]
            candidate = getattr(self, "m_" + name)(genome)
            if candidate is not None and candidate != genome and self.valid(candidate):
                return candidate
        return genome

    def m_change_param(self, genome: Genome) -> Genome:
        i = int(self.rng.integers(0, len(genome)))
        stage = genome.stages[i]
        return self.replace(genome, i, Stage(stage.op, OPS[stage.op].mutate_params(stage.params, self.rng,
                                                                                     self.ctx)))

    def m_replace_stage(self, genome: Genome) -> Genome | None:
        i = int(self.rng.integers(0, len(genome)))
        stage = self.random_stage(i, self.kinds(genome)[i])
        return None if stage is None else self.replace(genome, i, stage)

    def m_insert_stage(self, genome: Genome) -> Genome | None:
        if self.template or len(genome) >= self.max_len:
            return None
        i = int(self.rng.integers(0, len(genome) + 1))
        stage = self.random_stage(i, self.kinds(genome)[i])
        if stage is None:
            return None
        return Genome(genome.stages[:i] + (stage,) + genome.stages[i:], self.mode)

    def m_delete_stage(self, genome: Genome) -> Genome | None:
        if self.template or len(genome) <= 1:
            return None
        i = int(self.rng.integers(0, len(genome)))
        return Genome(genome.stages[:i] + genome.stages[i + 1:], self.mode)

    def m_swap_stages(self, genome: Genome) -> Genome | None:
        if len(genome) < 2:
            return None
        i = int(self.rng.integers(0, len(genome) - 1))
        stages = list(genome.stages)
        stages[i], stages[i + 1] = stages[i + 1], stages[i]
        return Genome(tuple(stages), self.mode)

    def m_keyword_length(self, genome: Genome) -> Genome | None:
        options = [i for i, stage in enumerate(genome.stages) if OPS[stage.op].length_param]
        if not options:
            return None
        i = options[int(self.rng.integers(0, len(options)))]
        stage = genome.stages[i]
        index, bounds_name = OPS[stage.op].length_param
        params = list(stage.params)
        params[index] = nearby(self.rng, params[index], getattr(self.ctx, bounds_name))
        return self.replace(genome, i, Stage(stage.op, tuple(params)))
