"""Операции режима A «Классика» (SPEC.md, раздел 9): A1–A14.

Для каждой операции: параметры (не зависят от языка), ключ «как у человека»
(из ключевого слова или затравки), размер пространства ключей в битах, сколько
символов ключа запоминать, трудоёмкость (операций на символ взяты из раздела 14).
Шифрование и расшифровка — в app/core/kernels.py (numba).
"""

from __future__ import annotations

import math

import numpy as np

from app.core import kernels as K
from app.core.alphabets import checkerboard_blanks, polybius_dims
from app.core.genome import (DIGITS, LETTERS, OPS, LangContext, OpSpec, log2_factorial, nearby,
                             random_in, random_keyword, register)
from app.core.keys import column_order, mixed_alphabet, myszkowski_labels


def keyword_bits(length: int, ctx: LangContext) -> float:
    return length * math.log2(ctx.letters)


def fit_length(codes, length: int) -> np.ndarray:
    """Слово нужной длины: длинное обрезается, короткое повторяется по кругу."""
    codes = np.asarray(codes, dtype=np.int32)
    if len(codes) == 0:
        raise ValueError("пустой ключ")
    return np.resize(codes, length).astype(np.int32)


def fubini(n: int) -> int:
    """Число упорядоченных разбиений (нумераций столбцов с повторами)."""
    table = [1]
    for m in range(1, n + 1):
        table.append(sum(math.comb(m, k) * table[m - k] for k in range(1, m + 1)))
    return table[n]


def homophone_counts(ctx: LangContext, size: int) -> np.ndarray:
    """Число кодов 00–99 у каждого символа: пропорционально частоте, не меньше одного."""
    probs = np.array([ctx.unigram[s] if s < len(ctx.unigram) else 0.0 for s in range(size)])
    probs = probs / probs.sum() if probs.sum() > 0 else np.full(size, 1.0 / size)
    counts = np.ones(size, dtype=int)
    extra = 100 - size
    raw = probs * extra
    counts += np.floor(raw).astype(int)
    for s in np.argsort(-(raw - np.floor(raw)))[:100 - counts.sum()]:
        counts[s] += 1
    return counts


def fractionation_side(nd: int, size: int, ctx: LangContext) -> int | None:
    """Сторона квадрата/куба для дробления (координаты должны иметь одинаковый диапазон)."""
    limit = ctx.polybius_max_side if nd == 2 else ctx.fractionation_max_side
    for side in range(2, limit + 1):
        if side ** nd >= size:
            return side
    return None


class SubstitutionOp(OpSpec):
    id, code, family = "A1", K.OP_SUBST, "substitution"
    names = {"ru": "Простая замена по смешанному алфавиту", "en": "Mixed-alphabet substitution",
             "he": "החלפה פשוטה באלפבית מעורבב"}
    param_names = ("длина ключевого слова",)

    def key_length(self, params, ctx, in_size):
        return in_size

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.keyword_length),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.keyword_length),)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": random_keyword(rng, params[0], ctx)}

    def key_from_material(self, material, params, ctx, in_size):
        return mixed_alphabet(material["keyword"], in_size)

    def keyspace_bits(self, params, ctx, in_size):
        return min(log2_factorial(in_size), keyword_bits(params[0], ctx))

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return float(in_size), 2.0, 1.0


class VigenereOp(OpSpec):
    id, code, family = "A2", K.OP_VIG, "polyalphabetic"
    names = {"ru": "Виженер / Бофор / вариант Бофора", "en": "Vigenère / Beaufort / variant Beaufort",
             "he": "ויז'נר / בופור"}
    param_names = ("вариант", "период")
    VARIANTS = ("Виженер", "Бофор", "вариант Бофора")

    def key_length(self, params, ctx, in_size):
        return params[1]

    def random_params(self, rng, ctx):
        return (int(rng.integers(0, 3)), random_in(rng, ctx.period_range))

    def mutate_params(self, params, rng, ctx):
        if rng.random() < 0.3:
            return (int(rng.integers(0, 3)), params[1])
        return (params[0], nearby(rng, params[1], ctx.period_range))

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": random_keyword(rng, params[1], ctx)}

    def key_from_material(self, material, params, ctx, in_size):
        return fit_length(material["keyword"], params[1]) % in_size

    def keyspace_bits(self, params, ctx, in_size):
        return keyword_bits(params[1], ctx)

    def material_chars(self, params, ctx):
        return params[1]

    def cost(self, params, ctx, in_size):
        return float(params[1]), 5.0, 1.0


class AutokeyOp(OpSpec):
    id, code, family = "A3", K.OP_AUTOKEY, "polyalphabetic"
    names = {"ru": "Автоключ по открытому тексту", "en": "Plaintext autokey", "he": "מפתח אוטומטי"}
    param_names = ("длина затравки",)

    def key_length(self, params, ctx, in_size):
        return params[0]

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.keyword_length),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.keyword_length),)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": random_keyword(rng, params[0], ctx)}

    def key_from_material(self, material, params, ctx, in_size):
        return fit_length(material["keyword"], params[0]) % in_size

    def keyspace_bits(self, params, ctx, in_size):
        return keyword_bits(params[0], ctx)

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return float(params[0]), 6.0, 1.0


class HomophonicOp(OpSpec):
    id, code, family = "A4", K.OP_HOMO, "substitution"
    names = {"ru": "Омофоническая замена (коды 00–99)", "en": "Homophonic substitution (codes 00–99)",
             "he": "החלפה הומופונית"}
    param_names = ("длина ключевого слова",)

    def out_kind(self, in_kind):
        return DIGITS

    def supports(self, ctx, in_kind, in_size, params):
        return in_kind == LETTERS and in_size <= 100

    def out_size(self, params, ctx, in_kind, in_size):
        return 10

    def key_length(self, params, ctx, in_size):
        return 100

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.keyword_length),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.keyword_length),)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": random_keyword(rng, params[0], ctx)}

    def key_from_material(self, material, params, ctx, in_size):
        counts = homophone_counts(ctx, in_size)
        code_to_sym = np.empty(100, dtype=np.int32)
        code = 0
        for symbol in mixed_alphabet(material["keyword"], in_size):
            code_to_sym[code:code + counts[symbol]] = symbol
            code += counts[symbol]
        return code_to_sym

    def keyspace_bits(self, params, ctx, in_size):
        return keyword_bits(params[0], ctx)

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return 100.0, 4.0, 2.0


class PolybiusOp(OpSpec):
    id, code, family = "A5", K.OP_POLY, "fractionation"
    names = {"ru": "Квадрат Полибия со смешанным алфавитом", "en": "Polybius square (mixed alphabet)",
             "he": "ריבוע פוליביוס"}
    param_names = ("длина ключевого слова",)

    @staticmethod
    def dims(ctx, in_size):
        if in_size == ctx.size:
            return ctx.grids.polybius
        return polybius_dims(in_size, ctx.polybius_max_side)

    def out_kind(self, in_kind):
        return DIGITS

    def supports(self, ctx, in_kind, in_size, params):
        if in_kind != LETTERS:
            return False
        try:
            self.dims(ctx, in_size)
        except ValueError:
            return False
        return True

    def out_size(self, params, ctx, in_kind, in_size):
        return 10

    def numba_params(self, params, ctx, in_size):
        rows, cols = self.dims(ctx, in_size)
        return [params[0], rows, cols]

    def key_length(self, params, ctx, in_size):
        return in_size

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.keyword_length),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.keyword_length),)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": random_keyword(rng, params[0], ctx)}

    def key_from_material(self, material, params, ctx, in_size):
        position = np.empty(in_size, dtype=np.int32)
        for cell, symbol in enumerate(mixed_alphabet(material["keyword"], in_size)):
            position[symbol] = cell
        return position

    def keyspace_bits(self, params, ctx, in_size):
        return keyword_bits(params[0], ctx)

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return float(in_size), 3.0, 2.0


class CheckerboardOp(OpSpec):
    id, code, family = "A6", K.OP_CB, "fractionation"
    names = {"ru": "Таблица с пропусками (straddling checkerboard)", "en": "Straddling checkerboard",
             "he": "לוח שחמט מדלג"}
    param_names = ("длина ключевого слова",)

    @staticmethod
    def blanks(ctx, in_size):
        if in_size == ctx.size:
            return ctx.grids.checkerboard_blanks
        return checkerboard_blanks(in_size)

    def out_kind(self, in_kind):
        return DIGITS

    def supports(self, ctx, in_kind, in_size, params):
        if in_kind != LETTERS:
            return False
        try:
            self.blanks(ctx, in_size)
        except ValueError:
            return False
        return True

    def out_size(self, params, ctx, in_kind, in_size):
        return 10

    def numba_params(self, params, ctx, in_size):
        return [params[0], self.blanks(ctx, in_size)]

    def key_length(self, params, ctx, in_size):
        return self.blanks(ctx, in_size) + in_size

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.keyword_length),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.keyword_length),)

    def random_material(self, rng, params, ctx, in_size):
        b = self.blanks(ctx, in_size)
        return {"keyword": random_keyword(rng, params[0], ctx),
                "blanks": np.sort(rng.choice(10, b, replace=False)).astype(np.int32)}

    def key_from_material(self, material, params, ctx, in_size):
        b = self.blanks(ctx, in_size)
        word = material["keyword"]
        blank_digits = np.asarray(material["blanks"], dtype=np.int32)
        if len(set(blank_digits.tolist())) != b or not all(0 <= d <= 9 for d in blank_digits):
            raise ValueError(f"нужно {b} разных цифр пустых клеток")
        top_cells = [d for d in range(10) if d not in set(blank_digits.tolist())]
        frequent = set(ctx.freq_order(in_size)[:10 - b])     # самые частые — в верхнюю строку
        mixed = mixed_alphabet(word, in_size)
        cells = np.empty(in_size, dtype=np.int32)
        top = [s for s in mixed if s in frequent]
        rest = [s for s in mixed if s not in frequent]
        for cell, symbol in zip(top_cells, top):
            cells[symbol] = cell
        for i, symbol in enumerate(rest):
            cells[symbol] = 10 + i
        return np.concatenate([blank_digits, cells]).astype(np.int32)

    def keyspace_bits(self, params, ctx, in_size):
        return keyword_bits(params[0], ctx) + math.log2(math.comb(10, self.blanks(ctx, in_size)))

    def material_chars(self, params, ctx):
        return params[0] + self.blanks(ctx, ctx.size)

    def cost(self, params, ctx, in_size):
        b = self.blanks(ctx, in_size)
        top = ctx.freq_order(in_size)[:10 - b]
        single = sum(float(ctx.unigram[s]) for s in top if s < len(ctx.unigram))
        return float(in_size + 10), 2.5, 2.0 - min(single, 1.0)


class FractionationOp(OpSpec):
    id, code, family = "A7", K.OP_FRAC, "fractionation"
    names = {"ru": "Бифид/трифид — дробление с периодом", "en": "Bifid/trifid fractionation",
             "he": "ביפיד/טריפיד"}
    param_names = ("измерений (2 или 3)", "период", "длина ключевого слова")

    def supports(self, ctx, in_kind, in_size, params):
        return in_kind == LETTERS and fractionation_side(params[0], in_size, ctx) is not None

    def out_size(self, params, ctx, in_kind, in_size):
        return fractionation_side(params[0], in_size, ctx) ** params[0]

    def numba_params(self, params, ctx, in_size):
        side = fractionation_side(params[0], in_size, ctx)
        return [params[0], params[1], params[2], side, side, side]

    def key_length(self, params, ctx, in_size):
        return self.out_size(params, ctx, LETTERS, in_size)

    def random_params(self, rng, ctx):
        return (int(rng.choice([2, 3])), random_in(rng, ctx.period_range), random_in(rng, ctx.keyword_length))

    def mutate_params(self, params, rng, ctx):
        nd, period, length = params
        choice = rng.integers(0, 3)
        if choice == 0:
            nd = 5 - nd
        elif choice == 1:
            period = nearby(rng, period, ctx.period_range)
        else:
            length = nearby(rng, length, ctx.keyword_length)
        return (nd, period, length)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": random_keyword(rng, params[2], ctx)}

    def key_from_material(self, material, params, ctx, in_size):
        cells = self.key_length(params, ctx, in_size)
        symbols = mixed_alphabet(material["keyword"], in_size).tolist() + list(range(in_size, cells))
        return np.asarray(symbols, dtype=np.int32)

    def keyspace_bits(self, params, ctx, in_size):
        low, high = ctx.period_range
        return keyword_bits(params[2], ctx) + math.log2(max(1, high - low + 1))

    def material_chars(self, params, ctx):
        return params[2] + len(str(params[1]))

    def cost(self, params, ctx, in_size):
        return float(in_size), 7.0 if params[0] == 2 else 9.0, 1.0


class GammaOp(OpSpec):
    id, code, family = "A8", K.OP_GAMMA, "gamma"
    names = {"ru": "Цифровая гамма (цепное сложение)", "en": "Digit gamma (chain addition)",
             "he": "גמא ספרתית"}
    in_kinds = (DIGITS,)
    param_names = ("длина затравки",)

    def numba_params(self, params, ctx, in_size):
        a, b = ctx.lags(params[0])
        return [params[0], a, b]

    def key_length(self, params, ctx, in_size):
        return params[0]

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.seed_length),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.seed_length),)

    def random_material(self, rng, params, ctx, in_size):
        return {"digits": rng.integers(0, 10, params[0]).astype(np.int32)}

    def key_from_material(self, material, params, ctx, in_size):
        return fit_length(material["digits"], params[0]) % 10

    def keyspace_bits(self, params, ctx, in_size):
        return params[0] * math.log2(10)

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return float(params[0]), 4.0, 1.0


class ColumnarOp(OpSpec):
    id, code, family = "A9", K.OP_COLUMNAR, "transposition"
    names = {"ru": "Перестановка по столбцам (нерегулярная)", "en": "Columnar transposition (irregular)",
             "he": "חילוף עמודות"}
    in_kinds = (LETTERS, DIGITS)
    param_names = ("ширина",)
    prep_factor, per_symbol = 1.0, 2.0

    def key_length(self, params, ctx, in_size):
        return params[0]

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.width_range),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.width_range),)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": random_keyword(rng, params[0], ctx)}

    def key_from_material(self, material, params, ctx, in_size):
        return column_order(fit_length(material["keyword"], params[0]))

    def keyspace_bits(self, params, ctx, in_size):
        return log2_factorial(params[0])

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return self.prep_factor * params[0], self.per_symbol, 1.0


class DisruptedOp(ColumnarOp):
    id, code = "A10", K.OP_DISRUPTED
    names = {"ru": "Нарушенная перестановка (треугольные области, как в VIC)",
             "en": "Disrupted transposition (VIC-style)", "he": "חילוף משובש"}
    prep_factor, per_symbol = 2.0, 3.0


class RouteOp(OpSpec):
    id, code, family = "A11", K.OP_ROUTE, "transposition"
    names = {"ru": "Маршрутная перестановка", "en": "Route transposition", "he": "חילוף מסלול"}
    in_kinds = (LETTERS, DIGITS)
    param_names = ("ширина",)
    ROUTES = ("спираль", "змейка по столбцам", "диагонали", "змейка по строкам")

    def key_length(self, params, ctx, in_size):
        return 1

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.width_range),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.width_range),)

    def random_material(self, rng, params, ctx, in_size):
        return {"route": int(rng.integers(0, K.ROUTES))}

    def key_from_material(self, material, params, ctx, in_size):
        return np.asarray([int(material["route"]) % K.ROUTES], dtype=np.int32)

    def keyspace_bits(self, params, ctx, in_size):
        return math.log2(K.ROUTES)

    def material_chars(self, params, ctx):
        return 1

    def cost(self, params, ctx, in_size):
        return float(params[0]), 2.0, 1.0


class RailFenceOp(OpSpec):
    id, code, family = "A12", K.OP_RAIL, "transposition"
    names = {"ru": "Зигзаг (rail fence)", "en": "Rail fence", "he": "גדר מסילה"}
    in_kinds = (LETTERS, DIGITS)
    param_names = ("рядов",)

    def key_length(self, params, ctx, in_size):
        return 1

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.rails_range),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.rails_range),)

    def random_material(self, rng, params, ctx, in_size):
        return {"offset": int(rng.integers(0, 2 * (params[0] - 1)))}

    def key_from_material(self, material, params, ctx, in_size):
        return np.asarray([int(material["offset"]) % (2 * (params[0] - 1))], dtype=np.int32)

    def keyspace_bits(self, params, ctx, in_size):
        return math.log2(2 * (params[0] - 1))

    def material_chars(self, params, ctx):
        return 1

    def cost(self, params, ctx, in_size):
        return float(params[0]), 1.5, 1.0


class MyszkowskiOp(OpSpec):
    id, code, family = "A13", K.OP_MYSZ, "transposition"
    names = {"ru": "Перестановка Мышковского", "en": "Myszkowski transposition", "he": "חילוף מישקובסקי"}
    in_kinds = (LETTERS, DIGITS)
    param_names = ("ширина",)

    def key_length(self, params, ctx, in_size):
        return params[0]

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.width_range),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.width_range),)

    def random_material(self, rng, params, ctx, in_size):
        # слово из немногих разных букв, чтобы были повторы (в этом и смысл шифра)
        letters = rng.choice(ctx.letters, max(2, params[0] * 2 // 3), replace=False)
        return {"keyword": rng.choice(letters, params[0]).astype(np.int32)}

    def key_from_material(self, material, params, ctx, in_size):
        return myszkowski_labels(fit_length(material["keyword"], params[0]))

    def keyspace_bits(self, params, ctx, in_size):
        return math.log2(fubini(params[0]))

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return float(params[0]), 2.5, 1.0


class IndicatorOp(OpSpec):
    id, code, family = "A14", K.OP_INDICATOR, "indicator"
    names = {"ru": "Индикатор сообщения", "en": "Message indicator", "he": "מחוון הודעה"}
    in_kinds = (LETTERS, DIGITS)
    param_names = ("длина основного ключа",)

    def numba_params(self, params, ctx, in_size):
        group = ctx.indicator_length
        a, b = ctx.lags(max(params[0], group))
        return [params[0], group, a, b]

    def key_length(self, params, ctx, in_size):
        return params[0] + ctx.indicator_length

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.seed_length),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.seed_length),)

    def random_material(self, rng, params, ctx, in_size):
        return {"main": rng.integers(0, in_size, params[0]).astype(np.int32),
                "group": rng.integers(0, in_size, ctx.indicator_length).astype(np.int32)}

    def key_from_material(self, material, params, ctx, in_size):
        main = fit_length(material["main"], params[0]) % in_size
        group = fit_length(material["group"], ctx.indicator_length) % in_size
        return np.concatenate([main, group]).astype(np.int32)

    def keyspace_bits(self, params, ctx, in_size):
        return params[0] * math.log2(in_size)

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return float(params[0] + 2 * ctx.indicator_length), 4.0, 1.0


for _spec in (SubstitutionOp(), VigenereOp(), AutokeyOp(), HomophonicOp(), PolybiusOp(),
              CheckerboardOp(), FractionationOp(), GammaOp(), ColumnarOp(), DisruptedOp(),
              RouteOp(), RailFenceOp(), MyszkowskiOp(), IndicatorOp()):
    register(_spec)
CLASSIC_OPS = tuple(f"A{i}" for i in range(1, 15))

# Какой параметр — «длина ключа» (для мутации «изменить длину ключевого слова»).
for _op, _param in {"A1": (0, "keyword_length"), "A2": (1, "period_range"), "A3": (0, "keyword_length"),
                    "A4": (0, "keyword_length"), "A5": (0, "keyword_length"), "A6": (0, "keyword_length"),
                    "A7": (2, "keyword_length"), "A8": (0, "seed_length"), "A9": (0, "width_range"),
                    "A10": (0, "width_range"), "A11": (0, "width_range"), "A12": (0, "rails_range"),
                    "A13": (0, "width_range"), "A14": (0, "seed_length")}.items():
    OPS[_op].length_param = _param
