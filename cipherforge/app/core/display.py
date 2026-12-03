"""Показ и разбор текстов и ключей для человека.

Буквенный поток показывается буквами языка; дополнительные символы (лишние
клетки сетки при дроблении) — цифрами и греческими буквами. Цифровой поток —
цифрами группами по 5. Недопустимый символ (−1) показывается как «?».
"""

from __future__ import annotations

import re

import numpy as np

from app.core.genome import COORDS, DIGITS, LangContext, OpSpec
from app.core.normalize import clean

EXTRA_GLYPHS = "0123456789αβγδεζηθικλμνξοπρστυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ"
ROUTE_NAMES = ("спираль", "змейка по столбцам", "диагонали", "змейка по строкам")
VARIANT_NAMES = ("Виженер", "Бофор", "вариант Бофора")


def stream_symbols(ctx: LangContext, kind: str, size: int) -> str:
    if kind in (DIGITS, COORDS):
        return "0123456789"
    return ctx.alphabet.symbols + EXTRA_GLYPHS[:max(0, size - ctx.size)]


def format_stream(codes, ctx: LangContext, kind: str, size: int, group: int = 5) -> str:
    symbols = stream_symbols(ctx, kind, size)
    text = "".join(symbols[c] if 0 <= c < len(symbols) else "?" for c in np.asarray(codes))
    if kind in (DIGITS, COORDS) and group:
        text = " ".join(text[i:i + group] for i in range(0, len(text), group))
    return text


def parse_stream(text: str, ctx: LangContext, kind: str, size: int) -> np.ndarray:
    """Шифртекст, введённый человеком, → коды (пробелы и переводы строк пропускаются)."""
    symbols = stream_symbols(ctx, kind, size)
    index = {ch: i for i, ch in enumerate(symbols)}
    text = re.sub(r"\s+", "", text)
    if kind not in (DIGITS, COORDS) and ctx.lang != "he":
        text = text.upper()
    unknown = sorted({ch for ch in text if ch not in index})
    if unknown:
        raise ValueError("Непонятные символы: " + " ".join(unknown[:10]))
    return np.asarray([index[ch] for ch in text], dtype=np.int32)


# ------------------------------------------------------------------ ключевой материал

FIELD_TITLES = {"keyword": "ключевое слово", "digits": "цифры", "blanks": "пустые клетки",
                "route": "маршрут (0–3)", "offset": "сдвиг", "main": "основной ключ",
                "group": "индикатор", "counter": "счётчик a, b", "every": "пустышка через"}


def format_material(material: dict, ctx: LangContext, kind: str, size: int) -> str:
    """«ключевое слово: KRYPTOS; …» — так ключ этапа записывается для человека."""
    parts = []
    for name, value in material.items():
        if name == "keyword":
            text = "".join(ctx.alphabet.symbols[int(c)] for c in value)
        elif name in ("digits", "blanks"):
            text = "".join(str(int(c)) for c in value)
        elif name in ("main", "group"):
            text = format_stream(value, ctx, kind, size, group=0)
        elif name == "counter":
            text = ", ".join(str(int(c)) for c in value)
        else:
            text = str(value)
        parts.append(f"{FIELD_TITLES.get(name, name)}: {text}")
    return "; ".join(parts)


def parse_material(text: str, template: dict, ctx: LangContext, kind: str, size: int) -> dict:
    """Обратный разбор записи «поле: значение; …» по образцу (какие поля нужны)."""
    titles = {title: name for name, title in FIELD_TITLES.items()}
    found = {}
    for part in text.split(";"):
        if ":" not in part:
            continue
        title, _, value = part.partition(":")
        name = titles.get(title.strip(), title.strip())
        found[name] = value.strip()
    material = {}
    for name in template:
        if name not in found or not found[name]:
            raise ValueError(f"не указано поле «{FIELD_TITLES.get(name, name)}»")
        value = found[name]
        if name == "keyword":
            codes = clean(value, ctx.alphabet)
            codes = codes[codes < ctx.letters]
            if len(codes) == 0:
                raise ValueError("в ключевом слове нет букв этого языка")
            material[name] = codes.astype(np.int32)
        elif name in ("digits", "blanks"):
            digits = [int(ch) for ch in value if ch.isdigit()]
            if not digits:
                raise ValueError(f"в поле «{FIELD_TITLES[name]}» нет цифр")
            material[name] = np.asarray(digits, dtype=np.int32)
        elif name in ("main", "group"):
            material[name] = parse_stream(value, ctx, kind, size)
        elif name == "counter":
            numbers = [int(v) for v in re.findall(r"\d+", value)]
            if len(numbers) < 2:
                raise ValueError("для счётчика нужны два числа a, b")
            material[name] = np.asarray(numbers[:2], dtype=np.int32)
        else:
            material[name] = int(re.sub(r"\D", "", value) or "0")
    return material


def stage_title(spec: OpSpec, params: tuple, lang: str = "ru") -> str:
    names = ", ".join(f"{name} {value}" for name, value in zip(spec.param_names, params))
    if spec.id == "A2":
        names = f"{VARIANT_NAMES[params[0]]}, период {params[1]}"
    return f"{spec.id} {spec.names[lang]}" + (f" ({names})" if names else "")
