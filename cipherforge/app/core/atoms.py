"""Атомы режима B «Изобретение» (SPEC.md, раздел 10): элементарные обратимые
операции, выполнимые вручную, из которых программа сама собирает новые методы.

  B1  TABLE      — замена по смешанной таблице текущего алфавита (буквы или цифры);
  B2  ADD        — c = p ⊕ k по модулю (⊕: +, k − p, −); источник k: повтор ключевого
                   слова, автоключ по открытому тексту, по шифртексту, поток цепного
                   сложения из затравки, счётчик a·i + b;
  B3  SPLIT      — символ → координаты в смешанном квадрате (буквы → координаты);
  B4  MERGE      — координаты → символы по другому смешанному квадрату, подряд или
                   с периодом, как в бифиде (координаты → буквы);
  B5  VARCODE    — коды переменной длины по таблице с пропусками (буквы → цифры);
  B6  GRID       — запись в таблицу по пути P1 и чтение по пути P2, столбцы по ключу;
  B7  BLOCK      — перестановка внутри блоков по узору из ключа;
  B8  REVERSE    — разворот отрезков;
  B9  INTERLEAVE — k потоков (каждый k-й символ), склеенных в порядке ключа;
  B10 SWAP       — обмен соседних пар по битам ключа;
  B11 NULLS      — пустышка после каждых m символов (m — из ключа);
  B12 EXPAND     — поток цепного сложения из короткой затравки, прибавляемый к тексту.

Поток ключа всегда выводится из короткого ключа: схем «ключ длиной с сообщение»
здесь нет. Между SPLIT и MERGE допустимы только перестановки (тип «координаты»).
"""

from __future__ import annotations

import math

import numpy as np

from app.core import kernels as K
from app.core.genome import COORDS, DIGITS, LETTERS, OPS, OpSpec, log2_factorial, nearby, random_in, register
from app.core.keys import column_order, mixed_alphabet
from app.core.ops_classic.classic import CheckerboardOp, ColumnarOp, GammaOp, fit_length, keyword_bits

ATOM_OPS = tuple(f"B{i}" for i in range(1, 13))
ANY_KIND = (LETTERS, DIGITS, COORDS)
SIZE_RANGE = (2, 12)


def digit_stream(ctx, in_size: int) -> bool:
    """Поток цифр (у языков алфавит длиннее 10, у координат — короче)."""
    return in_size == 10


def symbol_word(rng, length: int, ctx, in_size: int) -> dict:
    """Ключевое слово из букв языка или (для цифр) из цифр."""
    if digit_stream(ctx, in_size):
        return {"digits": rng.integers(0, 10, length).astype(np.int32)}
    return {"keyword": rng.integers(0, ctx.letters, length).astype(np.int32)}


def word_codes(material: dict) -> np.ndarray:
    return np.asarray(material.get("keyword", material.get("digits")), dtype=np.int32)


def square_side(size: int) -> int:
    side = 2
    while side * side < size:
        side += 1
    return side


class TableOp(OpSpec):
    id, code, family = "B1", K.OP_SUBST, "substitution"
    names = {"ru": "TABLE — замена по смешанной таблице", "en": "TABLE — mixed-table substitution",
             "he": "TABLE — החלפה לפי טבלה מעורבבת"}
    in_kinds = (LETTERS, DIGITS)
    param_names = ("длина ключевого слова",)

    def key_length(self, params, ctx, in_size):
        return in_size

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.keyword_length),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.keyword_length),)

    def random_material(self, rng, params, ctx, in_size):
        return symbol_word(rng, params[0], ctx, in_size)

    def key_from_material(self, material, params, ctx, in_size):
        return mixed_alphabet(word_codes(material), in_size)

    def keyspace_bits(self, params, ctx, in_size):
        return min(log2_factorial(in_size), params[0] * math.log2(10 if digit_stream(ctx, in_size) else ctx.letters))

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return float(in_size), 2.0, 1.0


class AddOp(OpSpec):
    id, code, family = "B2", K.OP_ADD, "polyalphabetic"
    names = {"ru": "ADD — сложение с потоком ключа", "en": "ADD — addition of a key stream",
             "he": "ADD — חיבור עם זרם מפתח"}
    in_kinds = (LETTERS, DIGITS)
    param_names = ("действие", "источник", "длина ключа")
    SOURCES = ("ключевое слово", "автоключ по открытому тексту", "автоключ по шифртексту",
               "цепное сложение", "счётчик")

    def numba_params(self, params, ctx, in_size):
        a, b = ctx.lags(params[2])
        return [params[0], params[1], params[2], a, b]

    def key_length(self, params, ctx, in_size):
        return 2 if params[1] == 4 else params[2]

    def random_params(self, rng, ctx):
        return (int(rng.integers(0, 3)), int(rng.integers(0, 5)), random_in(rng, ctx.keyword_length))

    def mutate_params(self, params, rng, ctx):
        variant, source, length = params
        choice = rng.integers(0, 3)
        if choice == 0:
            variant = int(rng.integers(0, 3))
        elif choice == 1:
            source = int(rng.integers(0, 5))
        else:
            length = nearby(rng, length, ctx.keyword_length)
        return (variant, source, length)

    def random_material(self, rng, params, ctx, in_size):
        if params[1] == 4:
            return {"counter": rng.integers(1, in_size, 2).astype(np.int32)}
        return symbol_word(rng, params[2], ctx, in_size)

    def key_from_material(self, material, params, ctx, in_size):
        if params[1] == 4:
            return np.asarray(material["counter"], dtype=np.int32)[:2] % in_size
        return fit_length(word_codes(material), params[2]) % in_size

    def keyspace_bits(self, params, ctx, in_size):
        return 2 * math.log2(in_size) if params[1] == 4 else params[2] * math.log2(in_size)

    def material_chars(self, params, ctx):
        return 4 if params[1] == 4 else params[2]

    def cost(self, params, ctx, in_size):
        return float(params[2]), (5.0, 6.0, 6.0, 5.0, 6.0)[params[1]], 1.0


class SplitOp(OpSpec):
    id, code, family = "B3", K.OP_SPLIT, "fractionation"
    names = {"ru": "SPLIT — символ в координаты", "en": "SPLIT — symbol to coordinates",
             "he": "SPLIT — סימן לקואורדינטות"}
    in_kinds = (LETTERS,)
    param_names = ("длина ключевого слова",)

    def out_kind(self, in_kind):
        return COORDS

    def supports(self, ctx, in_kind, in_size, params):
        return in_kind == LETTERS and square_side(in_size) <= 9

    def out_size(self, params, ctx, in_kind, in_size):
        return square_side(in_size)

    def numba_params(self, params, ctx, in_size):
        return [params[0], square_side(in_size)]

    def key_length(self, params, ctx, in_size):
        return in_size

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.keyword_length),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], ctx.keyword_length),)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": rng.integers(0, ctx.letters, params[0]).astype(np.int32)}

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


class MergeOp(OpSpec):
    id, code, family = "B4", K.OP_MERGE, "fractionation"
    names = {"ru": "MERGE — координаты в символы", "en": "MERGE — coordinates to symbols",
             "he": "MERGE — קואורדינטות לסימנים"}
    in_kinds = (COORDS,)
    param_names = ("период (0 — подряд)", "длина ключевого слова")

    def out_kind(self, in_kind):
        return LETTERS

    def out_size(self, params, ctx, in_kind, in_size):
        return in_size * in_size

    def numba_params(self, params, ctx, in_size):
        return [params[0], params[1], in_size]

    def key_length(self, params, ctx, in_size):
        return in_size * in_size

    def random_params(self, rng, ctx):
        period = 0 if rng.random() < 0.3 else random_in(rng, ctx.period_range)
        return (period, random_in(rng, ctx.keyword_length))

    def mutate_params(self, params, rng, ctx):
        period, length = params
        if rng.random() < 0.5:
            period = 0 if rng.random() < 0.3 else random_in(rng, ctx.period_range)
        else:
            length = nearby(rng, length, ctx.keyword_length)
        return (period, length)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": rng.integers(0, ctx.letters, params[1]).astype(np.int32)}

    def key_from_material(self, material, params, ctx, in_size):
        return mixed_alphabet(material["keyword"], in_size * in_size)

    def keyspace_bits(self, params, ctx, in_size):
        low, high = ctx.period_range
        return keyword_bits(params[1], ctx) + math.log2(high - low + 2)

    def material_chars(self, params, ctx):
        return params[1] + len(str(params[0]))

    def cost(self, params, ctx, in_size):
        return float(in_size * in_size), 3.0, 0.5


class VarcodeOp(CheckerboardOp):
    id = "B5"
    names = {"ru": "VARCODE — коды переменной длины", "en": "VARCODE — variable-length codes",
             "he": "VARCODE — קודים באורך משתנה"}


class GridOp(OpSpec):
    id, code, family = "B6", K.OP_GRID, "transposition"
    names = {"ru": "GRID — запись и чтение таблицы по путям", "en": "GRID — table written and read along paths",
             "he": "GRID — כתיבה וקריאה של טבלה לפי מסלולים"}
    in_kinds = ANY_KIND
    param_names = ("ширина", "путь записи", "путь чтения")

    def key_length(self, params, ctx, in_size):
        return params[0]

    def keyed(self, params) -> bool:
        return params[2] == 0 or params[1] == 2

    def random_params(self, rng, ctx):
        return (random_in(rng, ctx.width_range), int(rng.integers(0, 3)), int(rng.integers(0, 4)))

    def mutate_params(self, params, rng, ctx):
        width, write, read = params
        choice = rng.integers(0, 3)
        if choice == 0:
            width = nearby(rng, width, ctx.width_range)
        elif choice == 1:
            write = int(rng.integers(0, 3))
        else:
            read = int(rng.integers(0, 4))
        return (width, write, read)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": rng.integers(0, ctx.letters, params[0]).astype(np.int32)}

    def key_from_material(self, material, params, ctx, in_size):
        return column_order(fit_length(material["keyword"], params[0]))

    def keyspace_bits(self, params, ctx, in_size):
        return log2_factorial(params[0]) if self.keyed(params) else 0.0

    def material_chars(self, params, ctx):
        return params[0] if self.keyed(params) else 0

    def cost(self, params, ctx, in_size):
        return float(params[0]), 2.5, 1.0


class BlockOp(OpSpec):
    id, code, family = "B7", K.OP_BLOCK, "transposition"
    names = {"ru": "BLOCK — перестановка внутри блоков", "en": "BLOCK — permutation within blocks",
             "he": "BLOCK — חילוף בתוך בלוקים"}
    in_kinds = ANY_KIND
    param_names = ("длина блока",)

    def key_length(self, params, ctx, in_size):
        return params[0]

    def random_params(self, rng, ctx):
        return (random_in(rng, SIZE_RANGE),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], SIZE_RANGE),)

    def random_material(self, rng, params, ctx, in_size):
        return {"keyword": rng.integers(0, ctx.letters, params[0]).astype(np.int32)}

    def key_from_material(self, material, params, ctx, in_size):
        return column_order(fit_length(material["keyword"], params[0]))

    def keyspace_bits(self, params, ctx, in_size):
        return log2_factorial(params[0])

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return float(params[0]), 2.0, 1.0


class ReverseOp(OpSpec):
    id, code, family = "B8", K.OP_REVERSE, "transposition"
    names = {"ru": "REVERSE — разворот отрезков", "en": "REVERSE — reversal of segments",
             "he": "REVERSE — היפוך מקטעים"}
    in_kinds = ANY_KIND
    param_names = ("длина отрезка",)

    def key_length(self, params, ctx, in_size):
        return 0

    def random_params(self, rng, ctx):
        return (random_in(rng, SIZE_RANGE),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], SIZE_RANGE),)

    def random_material(self, rng, params, ctx, in_size):
        return {}

    def key_from_material(self, material, params, ctx, in_size):
        return np.zeros(0, dtype=np.int32)

    def keyspace_bits(self, params, ctx, in_size):
        return 0.0

    def cost(self, params, ctx, in_size):
        return 0.0, 1.0, 1.0


class InterleaveOp(ColumnarOp):
    id = "B9"
    family = "transposition"
    names = {"ru": "INTERLEAVE — потоки в порядке ключа", "en": "INTERLEAVE — streams in key order",
             "he": "INTERLEAVE — זרמים לפי סדר המפתח"}
    in_kinds = ANY_KIND
    param_names = ("число потоков",)


class SwapOp(OpSpec):
    id, code, family = "B10", K.OP_SWAP, "transposition"
    names = {"ru": "SWAP — обмен соседних пар по битам ключа", "en": "SWAP — swapping neighbour pairs by key bits",
             "he": "SWAP — החלפת זוגות סמוכים לפי סיביות המפתח"}
    in_kinds = ANY_KIND
    param_names = ("число битов",)

    def key_length(self, params, ctx, in_size):
        return params[0]

    def random_params(self, rng, ctx):
        return (random_in(rng, (3, 12)),)

    def mutate_params(self, params, rng, ctx):
        return (nearby(rng, params[0], (3, 12)),)

    def random_material(self, rng, params, ctx, in_size):
        return {"digits": rng.integers(0, 10, params[0]).astype(np.int32)}

    def key_from_material(self, material, params, ctx, in_size):
        return (fit_length(material["digits"], params[0]) % 2).astype(np.int32)

    def keyspace_bits(self, params, ctx, in_size):
        return float(params[0])

    def material_chars(self, params, ctx):
        return params[0]

    def cost(self, params, ctx, in_size):
        return float(params[0]), 1.0, 1.0


class NullsOp(OpSpec):
    id, code, family = "B11", K.OP_NULLS, "nulls"
    names = {"ru": "NULLS — пустышки через каждые m символов", "en": "NULLS — a null after every m symbols",
             "he": "NULLS — סימן ריק אחרי כל m סימנים"}
    in_kinds = (LETTERS, DIGITS)
    param_names = ()

    def key_length(self, params, ctx, in_size):
        return 1

    def random_params(self, rng, ctx):
        return ()

    def mutate_params(self, params, rng, ctx):
        return ()

    def random_material(self, rng, params, ctx, in_size):
        return {"every": int(rng.integers(3, 10))}

    def key_from_material(self, material, params, ctx, in_size):
        return np.asarray([min(9, max(3, int(material["every"])))], dtype=np.int32)

    def keyspace_bits(self, params, ctx, in_size):
        return math.log2(7)

    def material_chars(self, params, ctx):
        return 1

    def cost(self, params, ctx, in_size):
        return 1.0, 1.0, 1.25


class ExpandOp(GammaOp):
    id = "B12"
    family = "gamma"
    names = {"ru": "EXPAND — поток цепного сложения", "en": "EXPAND — chain-addition stream",
             "he": "EXPAND — זרם של שרשור חיבורים"}
    in_kinds = (LETTERS, DIGITS)

    def random_material(self, rng, params, ctx, in_size):
        return symbol_word(rng, params[0], ctx, in_size)

    def key_from_material(self, material, params, ctx, in_size):
        return fit_length(word_codes(material), params[0]) % in_size

    def keyspace_bits(self, params, ctx, in_size):
        return params[0] * math.log2(in_size)


for _atom in (TableOp(), AddOp(), SplitOp(), MergeOp(), VarcodeOp(), GridOp(), BlockOp(), ReverseOp(),
              InterleaveOp(), SwapOp(), NullsOp(), ExpandOp()):
    register(_atom)

for _op, _param in {"B1": (0, "keyword_length"), "B2": (2, "keyword_length"), "B3": (0, "keyword_length"),
                    "B4": (1, "keyword_length"), "B5": (0, "keyword_length"), "B6": (0, "width_range"),
                    "B9": (0, "width_range"), "B12": (0, "seed_length")}.items():
    OPS[_op].length_param = _param
