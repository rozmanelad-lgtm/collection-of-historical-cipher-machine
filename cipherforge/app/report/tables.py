"""Таблицы для описаний: то, что человек готовит по ключу (смешанные алфавиты,
квадраты, порядок столбцов, гамма…), — построенные по настоящему ключу примера."""

from __future__ import annotations

import numpy as np

from app.core import kernels as K
from app.core.display import stream_symbols
from app.core.genome import DIGITS
from app.core.keys import chain_addition


def spaced(items, width: int = 2) -> str:
    return "".join(str(item).ljust(width) for item in items).rstrip()


def mixed_order(code_to_sym: np.ndarray) -> list[int]:
    order = []
    for s in code_to_sym:
        if int(s) not in order:
            order.append(int(s))
    return order


def column_numbers(order: np.ndarray) -> list[int]:
    numbers = [0] * len(order)
    for rank, column in enumerate(order):
        numbers[int(column)] = rank + 1
    return numbers


def triangle_mask(n: int, order: np.ndarray) -> list[str]:
    """Разметка нарушенной перестановки (# — клетка треугольной области)."""
    w = len(order)
    rows = (n + w - 1) // w
    mask = [["." for _ in range(w)] for _ in range(rows)]
    row = rank = 0
    while row < rows and rank < w:
        start = int(order[rank])
        t = 0
        while row < rows and start + t < w:
            for c in range(start + t, w):
                mask[row][c] = "#"
            row += 1
            t += 1
        rank += 1
    lines = []
    for r in range(rows):
        cells = mask[r][:w if (r + 1) * w <= n else n - r * w]
        lines.append(spaced(cells))
    return lines


def zigzag(symbols: str, rails: int, offset: int) -> list[str]:
    period = 2 * (rails - 1)
    rows = [[" "] * len(symbols) for _ in range(rails)]
    for i, ch in enumerate(symbols):
        phase = (i + offset) % period
        r = phase if phase < rails else period - phase
        rows[r][i] = ch
    return ["".join(row).rstrip() for row in rows]


def stage_tables(op: str, p: np.ndarray, key: np.ndarray, ctx, kind: str, m: int, x_in: np.ndarray,
                 material: dict, texts: dict, width: int, m_out: int | None = None) -> list[str]:
    """Строки таблицы для одного этапа примера."""
    lab = texts["labels"]
    sym = stream_symbols(ctx, kind, m)
    show = lambda codes: "".join(sym[int(c)] if 0 <= int(c) < len(sym) else "?" for c in codes)
    lines: list[str] = []
    if op == "A1":
        w = max(len(lab["plain_row"]), len(lab["cipher_row"]))
        lines += [f"{lab['plain_row']:<{w}}  {sym[:m]}", f"{lab['cipher_row']:<{w}}  {show(key)}"]
    elif op in ("A2", "A3"):
        letters = [sym[int(c)] for c in key]
        lines += [f"{lab['letters']:<8} {spaced(letters, 4)}", f"{lab['shifts']:<8} {spaced(key.tolist(), 4)}"]
    elif op == "A4":
        for s in mixed_order(key):
            codes = [f"{c:02d}" for c in range(100) if int(key[c]) == s]
            lines.append(f"{sym[s]}: {' '.join(codes)}")
    elif op == "A5":
        rows, cols = int(p[1]), int(p[2])
        at = {int(cell): s for s, cell in enumerate(key)}
        lines.append("    " + spaced(range(1, cols + 1)))
        for r in range(rows):
            lines.append(f"{r + 1:>2}  " + spaced(sym[at[r * cols + c]] if r * cols + c in at else "."
                                                 for c in range(cols)))
    elif op == "A6":
        b = int(p[1])
        blanks = [int(d) for d in key[:b]]
        cells = key[b:]
        at = {int(cell): s for s, cell in enumerate(cells)}
        lines.append("    " + spaced(range(10)))
        lines.append("    " + spaced("-" if d in blanks else sym[at[d]] if d in at else "." for d in range(10)))
        for j, digit in enumerate(blanks):
            lines.append(f"{digit:>2}  " + spaced(sym[at[10 + 10 * j + c]] if 10 + 10 * j + c in at else "."
                                                 for c in range(10)))
    elif op == "A7":
        nd, side = int(p[0]), int(p[3])
        sym = stream_symbols(ctx, kind, m_out or side ** nd)          # с лишними клетками
        if nd == 2:
            lines.append("    " + spaced(range(side)))
            for r in range(side):
                lines.append(f"{r:>2}  " + spaced(sym[int(key[r * side + c])] for c in range(side)))
        else:
            for z in range(side):
                lines.append(f"{lab['layer']} {z}:")
                lines.append("    " + spaced(range(side)))
                for r in range(side):
                    lines.append(f"{r:>2}  " + spaced(sym[int(key[(z * side + r) * side + c])] for c in range(side)))
    elif op == "A8":
        a, b = int(p[1]), int(p[2])
        stream = chain_addition(np.asarray(key, np.int32), 25, m, a, b)
        lines.append(f"{lab['seed']}: {''.join(str(int(d)) for d in key)}")
        groups = "".join(str(int(d)) for d in stream)
        lines.append(f"{lab['stream']}: {' '.join(groups[i:i + 5] for i in range(0, 25, 5))} …")
    elif op in ("A9", "A10", "A13"):
        word = material.get("keyword")
        letters = [ctx.alphabet.symbols[int(c)] for c in np.resize(word, len(key))] if word is not None else []
        numbers = column_numbers(key) if op != "A13" else [int(v) + 1 for v in key]
        if letters:
            lines.append(spaced(letters, 3))
        lines.append(spaced(numbers, 3))
        if op == "A10":
            mask = triangle_mask(len(x_in), key)
            lines.append(lab["triangle"] + ":")
            lines += mask[:14] + (["…"] if len(mask) > 14 else [])
    elif op == "A11":
        lines.append(f"{lab['route']}: {texts['routes'][int(key[0]) % K.ROUTES]}")
    elif op == "A12":
        rails, offset = int(p[0]), int(key[0])
        count = min(len(x_in), width - 12)
        lines.append(f"{lab['rails']}: {rails}; {lab['first'].format(n=count)}:")
        lines += zigzag(show(x_in[:count]), rails, offset)
    elif op in ("B1",):
        w = max(len(lab["plain_row"]), len(lab["cipher_row"]))
        lines += [f"{lab['plain_row']:<{w}}  {sym[:m]}", f"{lab['cipher_row']:<{w}}  {show(key)}"]
    elif op == "B2":
        source = int(p[1])
        if source in (0, 1, 2):
            lines += [f"{lab['letters']:<8} {spaced([sym[int(c)] for c in key], 4)}",
                      f"{lab['numbers']:<8} {spaced(key.tolist(), 4)}"]
        elif source == 3:
            stream = chain_addition(np.asarray(key, np.int32), 20, m, int(p[3]), int(p[4]))
            lines += [f"{lab['seed']}: {show(key)}", f"{lab['stream']}: {show(stream)} …"]
        else:
            stream = [(int(key[0]) * i + int(key[1])) % m for i in range(20)]
            lines += [f"a = {int(key[0])}, b = {int(key[1])}", f"{lab['stream']}: {show(stream)} …"]
    elif op == "B3":
        side = int(p[1])
        at = {int(cell): s for s, cell in enumerate(key)}
        lines.append("    " + spaced(range(side)))
        for r in range(side):
            lines.append(f"{r:>2}  " + spaced(sym[at[r * side + c]] if r * side + c in at else "."
                                             for c in range(side)))
    elif op == "B4":
        side = int(p[2])
        out_sym = stream_symbols(ctx, "L", side * side)
        lines.append("    " + spaced(range(side)))
        for r in range(side):
            lines.append(f"{r:>2}  " + spaced(out_sym[int(key[r * side + c])] for c in range(side)))
    elif op == "B5":
        return stage_tables("A6", p, key, ctx, kind, m, x_in, material, texts, width, m_out)
    elif op in ("B6", "B7", "B9"):
        word = material.get("keyword")
        if word is not None:
            lines.append(spaced([ctx.alphabet.symbols[int(c)] for c in np.resize(word, len(key))], 3))
            lines.append(spaced(column_numbers(key), 3))
    elif op == "B10":
        digits = material.get("digits", key)
        lines += [spaced([int(d) for d in np.resize(digits, len(key))], 3), spaced(key.tolist(), 3)]
    elif op == "B11":
        lines.append(f"m = {int(key[0])}")
    elif op == "B12":
        stream = chain_addition(np.asarray(key, np.int32), 20, m, int(p[1]), int(p[2]))
        lines += [f"{lab['seed']}: {show(key)}", f"{lab['stream']}: {show(stream)} …"]
    elif op == "A14":
        s, g = int(p[0]), int(p[1])
        main, group = key[:s], key[s:s + g]
        length = max(s, g)
        seed = np.asarray([(int(main[i % s]) + int(group[i % g])) % m for i in range(length)], np.int32)
        stream = chain_addition(seed, 20, m, min(int(p[2]), length), min(int(p[3]), length))
        position = int(np.sum(main)) % (len(x_in) + 1)
        sep = " " if kind == DIGITS else ""
        lines += [f"{lab['main']}: {sep.join(show(main))}", f"{lab['group']}: {sep.join(show(group))}",
                  f"{lab['mixed_seed']}: {sep.join(show(seed))}",
                  f"{lab['stream']}: {sep.join(show(stream))} …",
                  f"{lab['position']}: {position}"]
    return lines
