"""Ядра шифрования на numba: зашифровка и расшифровка массивов кодов (int32).

Каждая операция задаётся кодом (OP_*), строкой параметров p (int32[P_MAX]) и
отрезком ключа key (int32). m_in — размер алфавита на входе операции (сторона
открытого текста), m_out — на выходе (сторона шифртекста).
Символ −1 означает «недопустимый» (так бывает при расшифровке неверным ключом);
он не роняет расчёт, а просто портит результат.

Параметры по операциям (p[0], p[1], …):
  SUBST     [длина слова]                       ключ: perm[m]          (c = perm[x])
  VIG       [вариант, период]                   ключ: сдвиги[период]   (0 Виженер, 1 Бофор, 2 вариант Бофора)
  AUTOKEY   [длина затравки]                    ключ: затравка
  HOMO      [длина слова]                       ключ: символ каждого кода 00–99
  POLY      [длина слова, строк, столбцов]      ключ: клетка каждого символа
  CB        [длина слова, пустых]               ключ: пустые цифры, затем клетка каждого символа
  FRAC      [измерений, период, длина слова, d0, d1, d2]   ключ: символ в каждой клетке (перестановка G)
  GAMMA     [длина затравки, a, b]              ключ: цифры затравки
  COLUMNAR  [ширина]                            ключ: порядок столбцов
  DISRUPTED [ширина]                            ключ: порядок столбцов
  ROUTE     [ширина]                            ключ: [маршрут 0–3]
  RAIL      [рядов]                             ключ: [сдвиг]
  MYSZ      [ширина]                            ключ: номера столбцов (с повторами)
  INDICATOR [длина ключа, длина группы, a, b]   ключ: основной ключ, затем группа-индикатор
"""

import numpy as np
from numba import njit

from app.core.keys import chain_addition

OP_SUBST, OP_VIG, OP_AUTOKEY, OP_HOMO, OP_POLY, OP_CB, OP_FRAC = 1, 2, 3, 4, 5, 6, 7
OP_GAMMA, OP_COLUMNAR, OP_DISRUPTED, OP_ROUTE, OP_RAIL, OP_MYSZ, OP_INDICATOR = 8, 9, 10, 11, 12, 13, 14
# Атомы режима B (SPEC.md, раздел 10); TABLE, VARCODE, INTERLEAVE, EXPAND используют ядра выше.
OP_ADD, OP_SPLIT, OP_MERGE, OP_GRID, OP_BLOCK, OP_REVERSE, OP_SWAP, OP_NULLS = 15, 16, 17, 18, 19, 20, 21, 22
P_MAX = 8
ROUTES = 4      # 0 спираль, 1 змейка по столбцам, 2 диагонали, 3 змейка по строкам


# ------------------------------------------------------------------ замены

@njit(cache=True)
def _subst_enc(x, perm, m):
    out = np.empty(x.shape[0], np.int32)
    for i in range(x.shape[0]):
        v = x[i]
        out[i] = perm[v] if 0 <= v < m else -1
    return out


@njit(cache=True)
def _subst_dec(y, perm, m):
    inv = np.full(m, -1, np.int32)
    for i in range(m):
        if 0 <= perm[i] < m:
            inv[perm[i]] = i
    out = np.empty(y.shape[0], np.int32)
    for i in range(y.shape[0]):
        v = y[i]
        out[i] = inv[v] if 0 <= v < m else -1
    return out


@njit(cache=True)
def _vig(x, shifts, m, variant, decrypt):
    out = np.empty(x.shape[0], np.int32)
    period = shifts.shape[0]
    for i in range(x.shape[0]):
        v = x[i]
        if v < 0 or v >= m:
            out[i] = -1
            continue
        k = shifts[i % period]
        if variant == 1:                                  # Бофор: c = k − p (сам себе обратный)
            out[i] = (k - v) % m
        elif (variant == 0) != decrypt:                   # Виженер при зашифровке, вариант Бофора при расшифровке
            out[i] = (v + k) % m
        else:
            out[i] = (v - k) % m
    return out


@njit(cache=True)
def _autokey_enc(x, primer, m):
    out = np.empty(x.shape[0], np.int32)
    p = primer.shape[0]
    for i in range(x.shape[0]):
        k = primer[i] if i < p else x[i - p]
        v = x[i]
        out[i] = (v + k) % m if 0 <= v < m and 0 <= k < m else -1
    return out


@njit(cache=True)
def _autokey_dec(y, primer, m):
    out = np.empty(y.shape[0], np.int32)
    p = primer.shape[0]
    for i in range(y.shape[0]):
        k = primer[i] if i < p else out[i - p]
        v = y[i]
        out[i] = (v - k) % m if 0 <= v < m and 0 <= k < m else -1
    return out


@njit(cache=True)
def _homo_enc(x, code_to_sym, m):
    """Каждый символ по очереди получает свои коды 00–99 (по кругу), код — две цифры."""
    counts = np.zeros(m, np.int32)
    for c in range(100):
        s = code_to_sym[c]
        if 0 <= s < m:
            counts[s] += 1
    starts = np.zeros(m + 1, np.int32)
    for s in range(m):
        starts[s + 1] = starts[s] + counts[s]
    codes = np.empty(starts[m], np.int32)
    fill = starts[:m].copy()
    for c in range(100):
        s = code_to_sym[c]
        if 0 <= s < m:
            codes[fill[s]] = c
            fill[s] += 1
    used = np.zeros(m, np.int32)
    out = np.empty(2 * x.shape[0], np.int32)
    for i in range(x.shape[0]):
        s = x[i]
        if s < 0 or s >= m or counts[s] == 0:
            out[2 * i] = -1
            out[2 * i + 1] = -1
            continue
        code = codes[starts[s] + used[s] % counts[s]]
        used[s] += 1
        out[2 * i] = code // 10
        out[2 * i + 1] = code % 10
    return out


@njit(cache=True)
def _homo_dec(d, code_to_sym, m):
    n = d.shape[0] // 2
    out = np.empty(n, np.int32)
    for i in range(n):
        a, b = d[2 * i], d[2 * i + 1]
        if 0 <= a <= 9 and 0 <= b <= 9:
            s = code_to_sym[a * 10 + b]
            out[i] = s if 0 <= s < m else -1
        else:
            out[i] = -1
    return out


@njit(cache=True)
def _poly_enc(x, pos, m, cols):
    out = np.empty(2 * x.shape[0], np.int32)
    for i in range(x.shape[0]):
        s = x[i]
        if 0 <= s < m:
            cell = pos[s]
            out[2 * i] = cell // cols + 1
            out[2 * i + 1] = cell % cols + 1
        else:
            out[2 * i] = -1
            out[2 * i + 1] = -1
    return out


@njit(cache=True)
def _poly_dec(d, pos, m, rows, cols):
    sym_at = np.full(rows * cols, -1, np.int32)
    for s in range(m):
        if 0 <= pos[s] < rows * cols:
            sym_at[pos[s]] = s
    n = d.shape[0] // 2
    out = np.empty(n, np.int32)
    for i in range(n):
        r, c = d[2 * i] - 1, d[2 * i + 1] - 1
        out[i] = sym_at[r * cols + c] if 0 <= r < rows and 0 <= c < cols else -1
    return out


@njit(cache=True)
def _cb_enc(x, blanks, cells, m):
    """Таблица с пропусками: клетка < 10 — одна цифра, иначе цифра строки и цифра столбца."""
    out = np.empty(2 * x.shape[0], np.int32)
    k = 0
    for i in range(x.shape[0]):
        s = x[i]
        if s < 0 or s >= m:
            out[k] = -1
            k += 1
            continue
        c = cells[s]
        if c < 10:
            out[k] = c
            k += 1
        else:
            j = (c - 10) // 10
            out[k] = blanks[j]
            out[k + 1] = (c - 10) % 10
            k += 2
    return out[:k]


@njit(cache=True)
def _cb_dec(d, blanks, cells, m):
    b = blanks.shape[0]
    capacity = 10 + 10 * b
    sym_at = np.full(capacity, -1, np.int32)
    for s in range(m):
        if 0 <= cells[s] < capacity:
            sym_at[cells[s]] = s
    row_of = np.full(10, -1, np.int32)
    for j in range(b):
        if 0 <= blanks[j] <= 9:
            row_of[blanks[j]] = j
    out = np.empty(d.shape[0], np.int32)
    k = 0
    i = 0
    while i < d.shape[0]:
        v = d[i]
        if v < 0 or v > 9:
            out[k] = -1
            k += 1
            i += 1
            continue
        j = row_of[v]
        if j < 0:
            out[k] = sym_at[v]
            k += 1
            i += 1
        else:
            if i + 1 >= d.shape[0]:
                break
            w = d[i + 1]
            out[k] = sym_at[10 + 10 * j + w] if 0 <= w <= 9 else -1
            k += 1
            i += 2
    return out[:k]


@njit(cache=True)
def _frac(x, sym_at, nd, period, d0, d1, d2, m_in, decrypt):
    """Дробление (бифид/трифид) с периодом: координаты символов блока пишутся
    строками (все первые координаты, затем все вторые…) и читаются подряд."""
    g = d0 * d1 * (d2 if nd == 3 else 1)
    cell_of = np.full(g, -1, np.int32)
    for c in range(g):
        if 0 <= sym_at[c] < g:
            cell_of[sym_at[c]] = c
    n = x.shape[0]
    out = np.empty(n, np.int32)
    seq = np.empty(nd * max(period, 1), np.int32)
    m_valid = g if decrypt else m_in
    for start in range(0, n, period):
        k = min(period, n - start)
        bad = False
        for i in range(k):
            s = x[start + i]
            if s < 0 or s >= m_valid or cell_of[s] < 0:
                bad = True
                break
            cell = cell_of[s]
            if nd == 2:
                a, b, c = cell // d1, cell % d1, 0
            else:
                a, rem = cell // (d1 * d2), cell % (d1 * d2)
                b, c = rem // d2, rem % d2
            if decrypt:                          # шифртекст: координаты подряд
                seq[nd * i] = a
                seq[nd * i + 1] = b
                if nd == 3:
                    seq[nd * i + 2] = c
            else:                                # открытый текст: строки координат
                seq[i] = a
                seq[k + i] = b
                if nd == 3:
                    seq[2 * k + i] = c
        if bad:
            for i in range(k):
                out[start + i] = -1
            continue
        for i in range(k):
            if decrypt:
                a, b = seq[i], seq[k + i]
                c = seq[2 * k + i] if nd == 3 else 0
            else:
                a, b = seq[nd * i], seq[nd * i + 1]
                c = seq[nd * i + 2] if nd == 3 else 0
            cell = a * d1 + b if nd == 2 else (a * d1 + b) * d2 + c
            out[start + i] = sym_at[cell]
    return out


@njit(cache=True)
def _gamma(x, seed, m, lag_a, lag_b, decrypt):
    stream = chain_addition(seed, x.shape[0], m, lag_a, lag_b)
    out = np.empty(x.shape[0], np.int32)
    for i in range(x.shape[0]):
        v = x[i]
        if v < 0 or v >= m:
            out[i] = -1
        else:
            out[i] = (v - stream[i]) % m if decrypt else (v + stream[i]) % m
    return out


@njit(cache=True)
def _indicator_enc(x, main, group, m, lag_a, lag_b):
    """Индикатор: группа смешивается с основным ключом, цепным сложением даёт
    гамму сообщения; группа вставляется в шифртекст на место из ключа."""
    s, g, n = main.shape[0], group.shape[0], x.shape[0]
    length = max(s, g)
    seed = np.empty(length, np.int32)
    for i in range(length):
        seed[i] = (main[i % s] + group[i % g]) % m
    body = _gamma(x, seed, m, min(lag_a, length), min(lag_b, length), False)
    total = 0
    for i in range(s):
        total += main[i]
    pos = total % (n + 1)
    out = np.empty(n + g, np.int32)
    out[:pos] = body[:pos]
    out[pos:pos + g] = group
    out[pos + g:] = body[pos:]
    return out


@njit(cache=True)
def _indicator_dec(y, main, g, m, lag_a, lag_b):
    s = main.shape[0]
    n = y.shape[0] - g
    if n < 0:
        return np.full(0, -1, np.int32)
    total = 0
    for i in range(s):
        total += main[i]
    pos = total % (n + 1)
    group = y[pos:pos + g].copy()
    body = np.empty(n, np.int32)
    body[:pos] = y[:pos]
    body[pos:] = y[pos + g:]
    length = max(s, g)
    seed = np.empty(length, np.int32)
    for i in range(length):
        gi = group[i % g]
        if gi < 0 or gi >= m:
            return np.full(n, -1, np.int32)
        seed[i] = (main[i % s] + gi) % m
    return _gamma(body, seed, m, min(lag_a, length), min(lag_b, length), True)


# ------------------------------------------------------------------ перестановки

@njit(cache=True)
def columnar_perm(n, order):
    """π: шифртекст[t] = открытый[π[t]]. Запись по строкам, чтение столбцов по ключу."""
    w = order.shape[0]
    perm = np.empty(n, np.int32)
    t = 0
    for k in range(w):
        col = order[k]
        r = 0
        while r * w + col < n:
            perm[t] = r * w + col
            t += 1
            r += 1
    return perm


@njit(cache=True)
def disrupted_perm(n, order):
    """Нарушенная перестановка (как в шифре VIC): сначала заполняются клетки вне
    треугольных областей, затем сами области; чтение столбцов по ключу."""
    w = order.shape[0]
    rows = (n + w - 1) // w
    in_tri = np.zeros(rows * w, np.bool_)
    row, rank = 0, 0
    while row < rows and rank < w:
        start = order[rank]
        t = 0
        while row < rows and start + t < w:
            for c in range(start + t, w):
                in_tri[row * w + c] = True
            row += 1
            t += 1
        rank += 1
    value_at = np.full(rows * w, -1, np.int32)
    idx = 0
    for cell in range(n):
        if not in_tri[cell]:
            value_at[cell] = idx
            idx += 1
    for cell in range(n):
        if in_tri[cell]:
            value_at[cell] = idx
            idx += 1
    perm = np.empty(n, np.int32)
    t = 0
    for k in range(w):
        col = order[k]
        r = 0
        while r * w + col < n:
            perm[t] = value_at[r * w + col]
            t += 1
            r += 1
    return perm


@njit(cache=True)
def route_perm(n, w, route):
    """Маршрутная перестановка: запись по строкам, чтение по маршруту."""
    rows = (n + w - 1) // w
    perm = np.empty(n, np.int32)
    t = 0
    if route == 0:                                    # спираль по часовой стрелке
        top, bottom, left, right = 0, rows - 1, 0, w - 1
        while top <= bottom and left <= right:
            for c in range(left, right + 1):
                if top * w + c < n:
                    perm[t] = top * w + c
                    t += 1
            for r in range(top + 1, bottom + 1):
                if r * w + right < n:
                    perm[t] = r * w + right
                    t += 1
            if top < bottom:
                for c in range(right - 1, left - 1, -1):
                    if bottom * w + c < n:
                        perm[t] = bottom * w + c
                        t += 1
            if left < right:
                for r in range(bottom - 1, top, -1):
                    if r * w + left < n:
                        perm[t] = r * w + left
                        t += 1
            top, bottom, left, right = top + 1, bottom - 1, left + 1, right - 1
    elif route == 1:                                  # змейка по столбцам
        for c in range(w):
            for i in range(rows):
                r = i if c % 2 == 0 else rows - 1 - i
                if r * w + c < n:
                    perm[t] = r * w + c
                    t += 1
    elif route == 2:                                  # диагонали
        for s in range(rows + w - 1):
            for r in range(rows):
                c = s - r
                if 0 <= c < w and r * w + c < n:
                    perm[t] = r * w + c
                    t += 1
    else:                                             # змейка по строкам
        for r in range(rows):
            for i in range(w):
                c = i if r % 2 == 0 else w - 1 - i
                if r * w + c < n:
                    perm[t] = r * w + c
                    t += 1
    return perm


@njit(cache=True)
def rail_perm(n, rails, offset):
    period = 2 * (rails - 1)
    perm = np.empty(n, np.int32)
    t = 0
    for rail in range(rails):
        for i in range(n):
            phase = (i + offset) % period
            r = phase if phase < rails else period - phase
            if r == rail:
                perm[t] = i
                t += 1
    return perm


@njit(cache=True)
def myszkowski_perm(n, labels):
    w = labels.shape[0]
    rows = (n + w - 1) // w
    perm = np.empty(n, np.int32)
    t = 0
    for value in range(w):
        count = 0
        for j in range(w):
            if labels[j] == value:
                count += 1
        if count == 0:
            continue
        if count == 1:
            for j in range(w):
                if labels[j] == value:
                    r = 0
                    while r * w + j < n:
                        perm[t] = r * w + j
                        t += 1
                        r += 1
        else:
            for r in range(rows):
                for j in range(w):
                    if labels[j] == value and r * w + j < n:
                        perm[t] = r * w + j
                        t += 1
    return perm


@njit(cache=True)
def _transposition_perm(op, p, key, n):
    if op == OP_GRID:
        return grid_perm(n, p[0], p[1], p[2], key)
    if op == OP_BLOCK:
        return block_perm(n, key)
    if op == OP_REVERSE:
        return reverse_perm(n, max(1, p[0]))
    if op == OP_SWAP:
        return swap_perm(n, key)
    if op == OP_COLUMNAR:
        return columnar_perm(n, key)
    if op == OP_DISRUPTED:
        return disrupted_perm(n, key)
    if op == OP_ROUTE:
        return route_perm(n, p[0], key[0])
    if op == OP_RAIL:
        return rail_perm(n, p[0], key[0])
    return myszkowski_perm(n, key)


@njit(cache=True)
def _permute(x, perm, decrypt):
    out = np.empty(x.shape[0], np.int32)
    if decrypt:
        for t in range(x.shape[0]):
            out[perm[t]] = x[t]
    else:
        for t in range(x.shape[0]):
            out[t] = x[perm[t]]
    return out


# ------------------------------------------------------------------ атомы режима B

@njit(cache=True)
def _add(x, key, m, variant, source, lag_a, lag_b, decrypt):
    """ADD: c = p ⊕ k по модулю m; ⊕: 0 «+», 1 «k − p», 2 «−». Источник k: 0 — повтор ключевого
    слова, 1 — автоключ по открытому тексту, 2 — автоключ по шифртексту, 3 — поток цепного
    сложения из затравки, 4 — счётчик a·i + b."""
    n = x.shape[0]
    out = np.empty(n, np.int32)
    length = key.shape[0]
    stream = chain_addition(key, n, m, lag_a, lag_b) if source == 3 else np.zeros(1, np.int32)
    for i in range(n):
        if source == 0:
            k = key[i % length]
        elif source == 1:
            k = key[i] if i < length else (out[i - length] if decrypt else x[i - length])
        elif source == 2:
            k = key[i] if i < length else (x[i - length] if decrypt else out[i - length])
        elif source == 3:
            k = stream[i]
        else:
            k = (key[0] * i + key[1]) % m
        v = x[i]
        if v < 0 or v >= m or k < 0 or k >= m:
            out[i] = -1
            continue
        if decrypt:
            if variant == 0:
                out[i] = (v - k) % m
            elif variant == 1:
                out[i] = (k - v) % m
            else:
                out[i] = (v + k) % m
        else:
            if variant == 0:
                out[i] = (v + k) % m
            elif variant == 1:
                out[i] = (k - v) % m
            else:
                out[i] = (v - k) % m
    return out


@njit(cache=True)
def _split_enc(x, pos, m, side):
    """SPLIT: символ → (строка, столбец) в квадрате side×side, координаты с 0."""
    out = np.empty(2 * x.shape[0], np.int32)
    for i in range(x.shape[0]):
        s = x[i]
        if 0 <= s < m and 0 <= pos[s] < side * side:
            out[2 * i] = pos[s] // side
            out[2 * i + 1] = pos[s] % side
        else:
            out[2 * i] = -1
            out[2 * i + 1] = -1
    return out


@njit(cache=True)
def _split_dec(d, pos, m, side):
    sym_at = np.full(side * side, -1, np.int32)
    for s in range(m):
        if 0 <= pos[s] < side * side:
            sym_at[pos[s]] = s
    n = d.shape[0] // 2
    out = np.empty(n, np.int32)
    for i in range(n):
        r, c = d[2 * i], d[2 * i + 1]
        out[i] = sym_at[r * side + c] if 0 <= r < side and 0 <= c < side else -1
    return out


@njit(cache=True)
def _merge(x, sym_at, side, period, decrypt):
    """MERGE: координаты → символы по сетке side×side. period = 0 — пары подряд; иначе, как
    в бифиде, блок из period символов: строки — первая половина координат блока, столбцы — вторая."""
    cells = side * side
    if not decrypt:
        n = x.shape[0] // 2
        out = np.empty(n, np.int32)
        if period <= 0:
            for i in range(n):
                r, c = x[2 * i], x[2 * i + 1]
                out[i] = sym_at[r * side + c] if 0 <= r < side and 0 <= c < side else -1
            return out
        for start in range(0, n, period):
            q = min(period, n - start)
            base = 2 * start
            for j in range(q):
                r, c = x[base + j], x[base + q + j]
                out[start + j] = sym_at[r * side + c] if 0 <= r < side and 0 <= c < side else -1
        return out
    cell_of = np.full(cells, -1, np.int32)
    for cell in range(cells):
        if 0 <= sym_at[cell] < cells:
            cell_of[sym_at[cell]] = cell
    n = x.shape[0]
    out = np.empty(2 * n, np.int32)
    for start in range(0, n, period if period > 0 else n + 1):
        q = min(period, n - start) if period > 0 else n
        for j in range(q):
            s = x[start + j]
            cell = cell_of[s] if 0 <= s < cells else -1
            r = cell // side if cell >= 0 else -1
            c = cell % side if cell >= 0 else -1
            if period > 0:
                out[2 * start + j] = r
                out[2 * start + q + j] = c
            else:
                out[2 * (start + j)] = r
                out[2 * (start + j) + 1] = c
    return out


@njit(cache=True)
def grid_perm(n, w, write_mode, read_mode, order):
    """GRID: запись в таблицу ширины w (0 строки, 1 змейка, 2 строки с треугольными областями),
    чтение (0 столбцы по ключу, 1 змейка по столбцам, 2 диагонали, 3 спираль)."""
    rows = (n + w - 1) // w
    fill = np.full(rows * w, -1, np.int32)        # клетка → номер символа открытого текста
    if write_mode == 2:
        tri = disrupted_perm(n, order)             # там же заполнение по областям
        value_at = np.empty(n, np.int32)
        # disrupted_perm читает столбцы по ключу; восстановим номер символа в каждой клетке
        t = 0
        for k in range(w):
            col = order[k]
            r = 0
            while r * w + col < n:
                value_at[r * w + col] = tri[t]
                t += 1
                r += 1
        for cell in range(n):
            fill[cell] = value_at[cell]
    else:
        idx = 0
        for r in range(rows):
            count = min(w, n - r * w)
            for j in range(count):
                c = (count - 1 - j) if (write_mode == 1 and r % 2 == 1) else j
                fill[r * w + c] = idx
                idx += 1
    perm = np.empty(n, np.int32)
    t = 0
    if read_mode == 0:
        for k in range(w):
            col = order[k]
            r = 0
            while r * w + col < n:
                perm[t] = fill[r * w + col]
                t += 1
                r += 1
    else:
        route = 1 if read_mode == 1 else (2 if read_mode == 2 else 0)
        cells = route_perm(n, w, route)
        for i in range(n):
            perm[i] = fill[cells[i]]
    return perm


@njit(cache=True)
def block_perm(n, order):
    b = order.shape[0]
    perm = np.empty(n, np.int32)
    t = 0
    for start in range(0, n, b):
        q = min(b, n - start)
        for k in range(b):
            if order[k] < q:
                perm[t] = start + order[k]
                t += 1
    return perm


@njit(cache=True)
def reverse_perm(n, length):
    perm = np.empty(n, np.int32)
    t = 0
    for start in range(0, n, length):
        q = min(length, n - start)
        for j in range(q):
            perm[t] = start + q - 1 - j
            t += 1
    return perm


@njit(cache=True)
def swap_perm(n, bits):
    perm = np.arange(n).astype(np.int32)
    k = bits.shape[0]
    for j in range(n // 2):
        if bits[j % k] % 2 == 1:
            perm[2 * j] = 2 * j + 1
            perm[2 * j + 1] = 2 * j
    return perm


@njit(cache=True)
def _nulls(x, every, m, decrypt):
    """NULLS: после каждых every символов — пустышка (её значение берётся из соседнего символа)."""
    every = max(2, every)
    if not decrypt:
        n = x.shape[0]
        out = np.empty(n + n // every, np.int32)
        t = 0
        for i in range(n):
            out[t] = x[i]
            t += 1
            if (i + 1) % every == 0:
                prev = x[i] if 0 <= x[i] < m else 0
                out[t] = (prev + (i + 1) // every) % m
                t += 1
        return out
    n_out = x.shape[0]
    n = n_out - n_out // (every + 1)
    out = np.empty(n, np.int32)
    t = 0
    for i in range(n_out):
        if i % (every + 1) != every and t < n:
            out[t] = x[i]
            t += 1
    return out


# ------------------------------------------------------------------ одна операция

@njit(cache=True)
def stage_encrypt(op, p, key, x, m_in, m_out):
    if op == OP_SUBST:
        return _subst_enc(x, key, m_in)
    if op == OP_VIG:
        return _vig(x, key, m_in, p[0], False)
    if op == OP_AUTOKEY:
        return _autokey_enc(x, key, m_in)
    if op == OP_HOMO:
        return _homo_enc(x, key, m_in)
    if op == OP_POLY:
        return _poly_enc(x, key, m_in, p[2])
    if op == OP_CB:
        return _cb_enc(x, key[:p[1]], key[p[1]:], m_in)
    if op == OP_FRAC:
        return _frac(x, key, p[0], p[1], p[3], p[4], p[5], m_in, False)
    if op == OP_GAMMA:
        return _gamma(x, key, m_in, p[1], p[2], False)
    if op == OP_INDICATOR:
        return _indicator_enc(x, key[:p[0]], key[p[0]:p[0] + p[1]], m_in, p[2], p[3])
    if op == OP_ADD:
        return _add(x, key, m_in, p[0], p[1], p[3], p[4], False)
    if op == OP_SPLIT:
        return _split_enc(x, key, m_in, p[1])
    if op == OP_MERGE:
        return _merge(x, key, p[2], p[0], False)
    if op == OP_NULLS:
        return _nulls(x, key[0], m_in, False)
    return _permute(x, _transposition_perm(op, p, key, x.shape[0]), False)


@njit(cache=True)
def stage_decrypt(op, p, key, y, m_in, m_out):
    if op == OP_SUBST:
        return _subst_dec(y, key, m_in)
    if op == OP_VIG:
        return _vig(y, key, m_in, p[0], True)
    if op == OP_AUTOKEY:
        return _autokey_dec(y, key, m_in)
    if op == OP_HOMO:
        return _homo_dec(y, key, m_in)
    if op == OP_POLY:
        return _poly_dec(y, key, m_in, p[1], p[2])
    if op == OP_CB:
        return _cb_dec(y, key[:p[1]], key[p[1]:], m_in)
    if op == OP_FRAC:
        return _frac(y, key, p[0], p[1], p[3], p[4], p[5], m_in, True)
    if op == OP_GAMMA:
        return _gamma(y, key, m_in, p[1], p[2], True)
    if op == OP_INDICATOR:
        return _indicator_dec(y, key[:p[0]], p[1], m_in, p[2], p[3])
    if op == OP_ADD:
        return _add(y, key, m_in, p[0], p[1], p[3], p[4], True)
    if op == OP_SPLIT:
        return _split_dec(y, key, m_in, p[1])
    if op == OP_MERGE:
        return _merge(y, key, p[2], p[0], True)
    if op == OP_NULLS:
        return _nulls(y, key[0], m_in, True)
    return _permute(y, _transposition_perm(op, p, key, y.shape[0]), True)


# ------------------------------------------------------------------ вся цепочка

@njit(cache=True)
def pipeline_encrypt(x, ops, params, keys, offsets, sizes):
    data = x.astype(np.int32)
    for i in range(ops.shape[0]):
        data = stage_encrypt(ops[i], params[i], keys[offsets[i]:offsets[i + 1]], data,
                             sizes[i], sizes[i + 1])
    return data


@njit(cache=True)
def pipeline_decrypt(y, ops, params, keys, offsets, sizes):
    data = y.astype(np.int32)
    for i in range(ops.shape[0] - 1, -1, -1):
        data = stage_decrypt(ops[i], params[i], keys[offsets[i]:offsets[i + 1]], data,
                             sizes[i], sizes[i + 1])
    return data


# ------------------------------------------------------------------ ключи для атак

@njit(cache=True)
def _swap(key, a, b):
    tmp = key[a]
    key[a] = key[b]
    key[b] = tmp


@njit(cache=True)
def stage_neighbor(op, p, key, m_in):
    """Мелкое изменение ключа на месте (для отжига)."""
    n = key.shape[0]
    if n == 0:
        return
    if op in (OP_SUBST, OP_HOMO, OP_FRAC, OP_COLUMNAR, OP_DISRUPTED, OP_MERGE, OP_GRID, OP_BLOCK):
        if n > 1:
            a = np.random.randint(n)
            b = np.random.randint(n - 1)
            if b >= a:
                b += 1
            _swap(key, a, b)
    elif op == OP_SPLIT:
        if np.random.random() < 0.5 and n > 1:
            a = np.random.randint(n)
            b = np.random.randint(n - 1)
            if b >= a:
                b += 1
            _swap(key, a, b)
        else:
            _move_cell(key, 0, n, p[1] * p[1], -1)
    elif op == OP_ADD:
        if p[1] == 4:
            key[np.random.randint(2)] = np.random.randint(m_in)
        else:
            key[np.random.randint(n)] = np.random.randint(m_in)
    elif op == OP_SWAP:
        i = np.random.randint(n)
        key[i] = 1 - key[i] % 2
    elif op == OP_NULLS:
        key[0] = 3 + np.random.randint(7)
    elif op in (OP_VIG, OP_AUTOKEY):
        key[np.random.randint(n)] = np.random.randint(m_in)
    elif op == OP_GAMMA:
        key[np.random.randint(n)] = np.random.randint(10)
    elif op == OP_INDICATOR:
        key[np.random.randint(p[0])] = np.random.randint(m_in)
    elif op == OP_POLY:
        _move_cell(key, 0, n, p[1] * p[2], -1)
    elif op == OP_CB:
        b = p[1]
        if np.random.random() < 0.15:                 # сдвинуть одну пустую клетку верхней строки
            j = np.random.randint(b)
            q = np.random.randint(10)
            is_blank = False
            for t in range(b):
                if key[t] == q:
                    is_blank = True
            if not is_blank:
                old = key[j]
                for s in range(b, n):
                    if key[s] == q:
                        key[s] = old
                key[j] = q
        else:
            _move_cell(key, b, n, 10 + 10 * b, b)
    elif op == OP_ROUTE:
        key[0] = np.random.randint(ROUTES)
    elif op == OP_RAIL:
        key[0] = np.random.randint(2 * (p[0] - 1))
    elif op == OP_MYSZ:
        key[np.random.randint(n)] = np.random.randint(n)


@njit(cache=True)
def stage_move(op, p, key, m_in):
    """Ход отжига: обычно мелкое изменение (stage_neighbor), а у перестановок
    иногда крупный ход — перенос столбца на другое место или сдвиг всех номеров
    по кругу. Без них отжиг застревает на ключе, который даёт текст, сдвинутый
    на одну букву."""
    n = key.shape[0]
    if (op == OP_COLUMNAR or op == OP_DISRUPTED or op == OP_GRID or op == OP_BLOCK) and n > 2:
        r = np.random.random()
        if r < 0.2:                                   # перенести один номер на другое место
            a = np.random.randint(n)
            b = np.random.randint(n)
            v = key[a]
            if a < b:
                for t in range(a, b):
                    key[t] = key[t + 1]
            else:
                for t in range(a, b, -1):
                    key[t] = key[t - 1]
            key[b] = v
            return
        if r < 0.3:                                   # прибавить ко всем номерам одно число по кругу
            c = 1 + np.random.randint(n - 1)
            for t in range(n):
                key[t] = (key[t] + c) % n
            return
        if r < 0.35:                                  # сдвинуть весь ключ по кругу
            c = 1 + np.random.randint(n - 1)
            rolled = np.roll(key, c)
            key[:] = rolled
            return
    elif op == OP_MYSZ and n > 2 and np.random.random() < 0.1:
        c = 1 + np.random.randint(n - 1)
        for t in range(n):
            key[t] = (key[t] + c) % n
        return
    stage_neighbor(op, p, key, m_in)


@njit(cache=True)
def _move_cell(key, first, n, capacity, blanks_count):
    """Символ переезжает в случайную клетку (меняясь местами, если она занята)."""
    s = first + np.random.randint(n - first)
    while True:
        cell = np.random.randint(capacity)
        if blanks_count < 0 or cell >= 10:
            break
        blank = False
        for t in range(blanks_count):
            if key[t] == cell:
                blank = True
        if not blank:
            break
    for t in range(first, n):
        if key[t] == cell:
            key[t] = key[s]
            break
    key[s] = cell


@njit(cache=True)
def stage_random_key(op, p, key, m_in):
    """Случайный ключ нужной структуры (для начала отжига)."""
    n = key.shape[0]
    if n == 0:
        return
    if op in (OP_SUBST, OP_HOMO, OP_FRAC, OP_COLUMNAR, OP_DISRUPTED, OP_MERGE, OP_GRID, OP_BLOCK):
        np.random.shuffle(key)            # перестановка остаётся перестановкой (HOMO — с теми же числами кодов)
    elif op == OP_SPLIT:
        cells = np.random.permutation(p[1] * p[1])
        for i in range(n):
            key[i] = cells[i]
    elif op == OP_ADD:
        for i in range(n):
            key[i] = np.random.randint(m_in)
    elif op == OP_SWAP:
        for i in range(n):
            key[i] = np.random.randint(2)
    elif op == OP_NULLS:
        key[0] = 3 + np.random.randint(7)
    elif op in (OP_VIG, OP_AUTOKEY):
        for i in range(n):
            key[i] = np.random.randint(m_in)
    elif op == OP_GAMMA:
        for i in range(n):
            key[i] = np.random.randint(10)
    elif op == OP_INDICATOR:
        for i in range(p[0]):
            key[i] = np.random.randint(m_in)
    elif op == OP_POLY:
        cells = np.random.permutation(p[1] * p[2])
        for i in range(n):
            key[i] = cells[i]
    elif op == OP_CB:
        b = p[1]
        digits = np.random.permutation(10)
        for j in range(b):
            key[j] = digits[j]
        free = np.empty(10 - b + 10 * b, np.int32)
        k = 0
        for j in range(b, 10):
            free[k] = digits[j]
            k += 1
        for c in range(10, 10 + 10 * b):
            free[k] = c
            k += 1
        np.random.shuffle(free)
        for i in range(b, n):
            key[i] = free[i - b]
    elif op == OP_ROUTE:
        key[0] = np.random.randint(ROUTES)
    elif op == OP_RAIL:
        key[0] = np.random.randint(2 * (p[0] - 1))
    elif op == OP_MYSZ:
        for i in range(n):
            key[i] = np.random.randint(n)


@njit(cache=True)
def seed_numba(seed):
    """Зерно генератора случайных чисел внутри numba (у неё свой генератор)."""
    np.random.seed(seed)
