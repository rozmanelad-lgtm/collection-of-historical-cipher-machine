"""Модель шифра (SPEC.md, раздел 8): геном, реестр операций, цепочка для языка.

Геном — цепочка этапов. Этап = операция + параметры, НЕ зависящие от языка
(длина ключевого слова, период, ширина таблицы…). Для каждого языка цепочка
достраивается: размеры алфавитов на каждом шаге, сетки, массивы для numba.
Так один шифр работает для всех выбранных языков.

Типы данных между этапами: L — буквы (алфавит языка, после дробления — с
дополнительными символами), D — цифры 0–9, C — координаты в квадрате
(режим B: SPLIT даёт координаты, MERGE собирает из них символы; между ними
допустимы только перестановки, поэтому координаты всегда остаются в сетке).
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field

import numpy as np

from app.core import kernels as K
from app.core.alphabets import Alphabet, Grids, alphabet_from_settings, grids_for
from app.core.keys import chain_lags

LETTERS, DIGITS, COORDS = "L", "D", "C"


class GenomeError(ValueError):
    """Цепочка несогласована (типы, размеры алфавита и т. п.)."""


@dataclass(frozen=True)
class LangContext:
    """Всё о языке, что нужно операциям."""

    lang: str
    alphabet: Alphabet
    grids: Grids
    unigram: np.ndarray            # вероятности символов алфавита
    keyword_length: tuple[int, int] = (5, 10)
    period_range: tuple[int, int] = (3, 10)
    width_range: tuple[int, int] = (4, 12)
    seed_length: tuple[int, int] = (5, 10)
    rails_range: tuple[int, int] = (2, 8)
    indicator_length: int = 5
    lag_settings: tuple[int, int] = (0, 0)
    polybius_max_side: int = 9
    fractionation_max_side: int = 4

    @property
    def size(self) -> int:
        return self.alphabet.size

    @property
    def letters(self) -> int:
        return self.alphabet.letters

    def lags(self, seed_length: int) -> tuple[int, int]:
        a, b = self.lag_settings
        return chain_lags(seed_length, {"keys.chain_lag_a": a, "keys.chain_lag_b": b})

    def freq_order(self, size: int) -> list[int]:
        """Символы 0…size−1 по убыванию частоты (лишние символы — в конце)."""
        probs = [float(self.unigram[s]) if s < len(self.unigram) else 0.0 for s in range(size)]
        return sorted(range(size), key=lambda s: (-probs[s], s))


def make_context(lang: str, settings, unigram: np.ndarray | None = None) -> LangContext:
    alphabet = alphabet_from_settings(lang, settings)
    if unigram is None:
        unigram = np.full(alphabet.size, 1.0 / alphabet.size)
    return LangContext(
        lang, alphabet, grids_for(alphabet, settings), np.asarray(unigram, dtype=float),
        tuple(settings["keys.keyword_length"]), tuple(settings["keys.period_range"]),
        tuple(settings["keys.width_range"]), tuple(settings["keys.seed_length"]),
        tuple(settings["keys.rails_range"]), settings["keys.indicator_length"],
        (settings["keys.chain_lag_a"], settings["keys.chain_lag_b"]),
        settings["grids.polybius_max_side"], settings["grids.fractionation_max_side"])


def default_context(lang: str, unigram=None) -> LangContext:
    """Контекст с настройками по умолчанию (для тестов и примеров)."""
    from app.config.loader import Settings
    import tempfile
    return make_context(lang, Settings.load(user_dir=tempfile.mkdtemp()), unigram)


@dataclass(frozen=True)
class Stage:
    op: str
    params: tuple[int, ...] = ()

    def label(self) -> str:
        return f"{self.op}({','.join(str(p) for p in self.params)})"


@dataclass(frozen=True)
class Genome:
    stages: tuple[Stage, ...]
    mode: str = "A"

    def canonical(self) -> str:
        return self.mode + ":" + "|".join(stage.label() for stage in self.stages)

    def digest(self) -> str:
        return hashlib.sha1(self.canonical().encode()).hexdigest()[:12]

    def __len__(self) -> int:
        return len(self.stages)

    @staticmethod
    def parse(text: str) -> "Genome":
        mode, _, body = text.partition(":")
        stages = []
        for part in body.split("|"):
            op, _, rest = part.partition("(")
            params = tuple(int(v) for v in rest.rstrip(")").split(",") if v)
            stages.append(Stage(op, params))
        return Genome(tuple(stages), mode)


# ------------------------------------------------------------------ реестр операций

class OpSpec:
    """Общий интерфейс операции (и режима A, и режима B)."""

    id = ""
    code = 0
    family = ""                    # substitution, polyalphabetic, fractionation, gamma, transposition, indicator
    names = {"ru": "", "en": "", "he": ""}
    in_kinds: tuple[str, ...] = (LETTERS,)
    param_names: tuple[str, ...] = ()
    ops_per_symbol = 1.0
    length_param: tuple[int, str] | None = None   # (номер параметра «длина ключа», его диапазон в LangContext)

    def out_kind(self, in_kind: str) -> str:
        return in_kind

    def supports(self, ctx: LangContext, in_kind: str, in_size: int, params: tuple) -> bool:
        return in_kind in self.in_kinds

    def out_size(self, params, ctx, in_kind, in_size) -> int:
        return in_size

    def numba_params(self, params, ctx, in_size) -> list[int]:
        return list(params)

    def key_length(self, params, ctx, in_size) -> int:
        raise NotImplementedError

    def random_params(self, rng: np.random.Generator, ctx: LangContext) -> tuple:
        raise NotImplementedError

    def mutate_params(self, params: tuple, rng, ctx) -> tuple:
        return self.random_params(rng, ctx)

    def random_material(self, rng, params, ctx, in_size) -> dict:
        """Что человек запоминает: ключевое слово (коды букв), цифры, номер маршрута…"""
        raise NotImplementedError

    def key_from_material(self, material: dict, params, ctx, in_size) -> np.ndarray:
        """Ключ для шифрования, полученный из запоминаемого материала."""
        raise NotImplementedError

    def human_key(self, rng, params, ctx, in_size) -> tuple[np.ndarray, dict]:
        """Ключ так, как его получит человек (из ключевого слова и т. п.) + что запомнить."""
        material = self.random_material(rng, params, ctx, in_size)
        return self.key_from_material(material, params, ctx, in_size), material

    def keyspace_bits(self, params, ctx, in_size) -> float:
        raise NotImplementedError

    def material_chars(self, params, ctx) -> int:
        """Сколько символов ключа нужно запомнить или записать."""
        return 0

    def cost(self, params, ctx, in_size) -> tuple[float, float, float]:
        """(операций подготовки, операций на символ входа, во сколько раз растёт длина)."""
        return 0.0, self.ops_per_symbol, 1.0


OPS: dict[str, OpSpec] = {}


def register(spec: OpSpec) -> OpSpec:
    OPS[spec.id] = spec
    return spec


def random_in(rng: np.random.Generator, bounds: tuple[int, int]) -> int:
    return int(rng.integers(bounds[0], bounds[1] + 1))


def random_keyword(rng, length: int, ctx: LangContext) -> np.ndarray:
    """Случайное «ключевое слово» из букв языка."""
    return rng.integers(0, ctx.letters, length).astype(np.int32)


def nearby(rng, value: int, bounds: tuple[int, int]) -> int:
    """Соседнее значение в пределах диапазона (для мутации параметров)."""
    step = int(rng.choice([-2, -1, 1, 2]))
    return int(min(bounds[1], max(bounds[0], value + step)))


# ------------------------------------------------------------------ цепочка для языка

@dataclass
class Pipeline:
    genome: Genome
    ctx: LangContext
    ops: np.ndarray                       # int32[S]
    params: np.ndarray                    # int32[S, P_MAX]
    sizes: np.ndarray                     # int32[S+1]: размер алфавита до и после каждого этапа
    kinds: list[str]                      # тип данных до и после каждого этапа
    offsets: np.ndarray                   # int32[S+1]: границы отрезков ключа
    specs: list[OpSpec] = field(default_factory=list)

    @property
    def key_size(self) -> int:
        return int(self.offsets[-1])

    def random_key(self, rng: np.random.Generator) -> tuple[np.ndarray, list[dict]]:
        keys = np.zeros(self.key_size, dtype=np.int32)
        materials = []
        for i, (stage, spec) in enumerate(zip(self.genome.stages, self.specs)):
            key, material = spec.human_key(rng, stage.params, self.ctx, int(self.sizes[i]))
            keys[self.offsets[i]:self.offsets[i + 1]] = key
            materials.append(material)
        return keys, materials

    def key_from_materials(self, materials: list[dict]) -> np.ndarray:
        """Ключ всей цепочки из запоминаемого материала каждого этапа."""
        keys = np.zeros(self.key_size, dtype=np.int32)
        for i, (stage, spec, material) in enumerate(zip(self.genome.stages, self.specs, materials)):
            keys[self.offsets[i]:self.offsets[i + 1]] = spec.key_from_material(
                material, stage.params, self.ctx, int(self.sizes[i]))
        return keys

    def new_message(self, keys: np.ndarray, rng: np.random.Generator) -> np.ndarray:
        """Тот же основной ключ, новые группы-индикаторы (для нескольких сообщений)."""
        keys = keys.copy()
        for i in range(len(self.specs)):
            if int(self.ops[i]) == K.OP_INDICATOR:
                main, group = int(self.params[i][0]), int(self.params[i][1])
                start = int(self.offsets[i]) + main
                keys[start:start + group] = rng.integers(0, int(self.sizes[i]), group)
        return keys

    def encrypt(self, plaintext: np.ndarray, keys: np.ndarray) -> np.ndarray:
        return K.pipeline_encrypt(np.asarray(plaintext, dtype=np.int32), self.ops, self.params,
                                  keys, self.offsets, self.sizes)

    def decrypt(self, ciphertext: np.ndarray, keys: np.ndarray) -> np.ndarray:
        return K.pipeline_decrypt(np.asarray(ciphertext, dtype=np.int32), self.ops, self.params,
                                  keys, self.offsets, self.sizes)

    def encrypt_steps(self, plaintext: np.ndarray, keys: np.ndarray) -> list[np.ndarray]:
        """Промежуточные результаты после каждого этапа (для «Испытать шифр» и описаний)."""
        data = np.asarray(plaintext, dtype=np.int32)
        steps = [data]
        for i in range(len(self.specs)):
            data = K.stage_encrypt(self.ops[i], self.params[i], keys[self.offsets[i]:self.offsets[i + 1]],
                                   data, self.sizes[i], self.sizes[i + 1])
            steps.append(data)
        return steps

    def keyspace_bits(self) -> float:
        return sum(spec.keyspace_bits(stage.params, self.ctx, int(self.sizes[i]))
                   for i, (stage, spec) in enumerate(zip(self.genome.stages, self.specs)))

    def material_chars(self) -> int:
        return sum(spec.material_chars(stage.params, self.ctx)
                   for stage, spec in zip(self.genome.stages, self.specs))

    def cost(self) -> tuple[float, float, float]:
        """(подготовка, операций на букву открытого текста, итоговый рост длины)."""
        prep, per_letter, growth = 0.0, 0.0, 1.0
        for i, (stage, spec) in enumerate(zip(self.genome.stages, self.specs)):
            p, per_symbol, factor = spec.cost(stage.params, self.ctx, int(self.sizes[i]))
            prep += p
            per_letter += per_symbol * growth
            growth *= factor
        return prep, per_letter, growth


def build_pipeline(genome: Genome, ctx: LangContext) -> Pipeline:
    if not genome.stages:
        raise GenomeError("пустая цепочка")
    kind, size = LETTERS, ctx.size
    ops, params, sizes, kinds, offsets, specs = [], [], [size], [kind], [0], []
    for stage in genome.stages:
        spec = OPS.get(stage.op)
        if spec is None:
            raise GenomeError(f"неизвестная операция {stage.op}")
        if not spec.supports(ctx, kind, size, stage.params):
            raise GenomeError(f"{stage.op} не принимает {kind}[{size}] ({ctx.lang})")
        row = spec.numba_params(stage.params, ctx, size)
        new_size = spec.out_size(stage.params, ctx, kind, size)
        offsets.append(offsets[-1] + spec.key_length(stage.params, ctx, size))
        ops.append(spec.code)
        params.append(row + [0] * (K.P_MAX - len(row)))
        kind = spec.out_kind(kind)
        size = new_size
        sizes.append(size)
        kinds.append(kind)
        specs.append(spec)
    return Pipeline(genome, ctx, np.asarray(ops, np.int32), np.asarray(params, np.int32),
                    np.asarray(sizes, np.int32), kinds, np.asarray(offsets, np.int32), specs)


def check_genome(genome: Genome, ctxs: list[LangContext], allow_digits: bool = True) -> list[str]:
    """Причины, по которым геном не годится (пусто — годится для всех языков)."""
    problems = []
    for ctx in ctxs:
        try:
            pipeline = build_pipeline(genome, ctx)
        except GenomeError as exc:
            problems.append(str(exc))
            continue
        if pipeline.kinds[-1] == DIGITS and not allow_digits:
            problems.append("цифровой шифртекст запрещён настройками")
    return problems


def log2_factorial(n: int) -> float:
    return math.lgamma(n + 1) / math.log(2)
