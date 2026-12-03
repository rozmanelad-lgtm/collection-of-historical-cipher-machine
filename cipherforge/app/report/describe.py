"""Итоговое описание шифра (SPEC.md, раздел 20): .txt, .pdf и .json на RU/EN/HE.

Стиль «машинописный»: моноширинный шрифт, строки не длиннее 78 символов,
заголовок между двумя строками дефисов, заголовки разделов отдельной строкой,
у примеров подчёркивание дефисами, блоки примеров с отступом 4 пробела,
подписи выровнены пробелами; без Markdown и эмодзи. Все примеры вычисляются
настоящей реализацией шифра и перед записью проверяются расшифровкой.
В PDF — шрифт Liberation Mono (латиница, кириллица, иврит; покрытие проверяется
через fontTools), иврит — справа налево (python-bidi по строкам).
"""

from __future__ import annotations

import json
import os
import textwrap
import time

import numpy as np

from app import APP_NAME, APP_NAME_EN, __version__, paths, resources
from app.core.alphabets import LANGUAGE_NAMES
from app.core.display import format_stream
from app.core.genome import COORDS, DIGITS, OPS, Genome, GenomeError, build_pipeline, make_context
from app.core.normalize import clean
from app.core import atoms
from app.core.ops_classic import classic
from app.evolve.benchmarks import BENCHMARKS
from app.lang import registry
from app.report.tables import stage_tables
from app.report.texts_en import EN_TEXTS
from app.report.texts_he import HE_TEXTS
from app.report.texts_ru import RU_TEXTS

TEXTS = {"ru": RU_TEXTS, "en": EN_TEXTS, "he": HE_TEXTS}
EXAMPLE_TEXTS = {
    "ru": "Встреча завтра в полдень у старого моста. Принесите карту и не опаздывайте.",
    "en": "Meet me tomorrow at noon by the old bridge. Bring the map and do not be late.",
    "he": "נפגש מחר בצהריים ליד הגשר הישן. הביאו את המפה ואל תאחרו.",
}
EXAMPLE_WORDS = {
    "ru": ["КОТ", "ЛУНА", "ВЕТЕР", "ГРАНИТ", "ПАРОВОЗ", "ЛЕТОПИСЬ", "ЗИМОРОДОК", "ПОДСОЛНУХИ",
           "КАЛЕЙДОСКОП", "КРИПТОГРАФИЯ"],
    "en": ["OAK", "MOON", "RIVER", "GARDEN", "LANTERN", "KEYBOARD", "LIGHTNING", "BLACKSMITH",
           "MOUNTAINEER", "CRYPTOGRAPHY"],
    "he": ["ספר", "מגדל", "מנורה", "שוקולד", "אופניים", "טלוויזיה", "קריפטוגרף", "אוניברסיטה",
           "קריפטוגרפיה"],
}
FIELD_NAMES = {
    "ru": {"keyword": "ключевое слово", "digits": "цифры", "blanks": "пустые клетки", "route": "маршрут",
           "offset": "сдвиг", "main": "основной ключ", "group": "индикатор", "counter": "счётчик a, b",
           "every": "пустышка через каждые"},
    "en": {"keyword": "keyword", "digits": "digits", "blanks": "blank cells", "route": "route",
           "offset": "offset", "main": "main key", "group": "indicator", "counter": "counter a, b",
           "every": "a null every"},
    "he": {"keyword": "מילת מפתח", "digits": "ספרות", "blanks": "תאים ריקים", "route": "מסלול",
           "offset": "היסט", "main": "מפתח ראשי", "group": "מחוון", "counter": "מונה a, b",
           "every": "סימן ריק כל"},
}
BENCHMARK_NAMES = {
    "simple": {"en": "Simple substitution", "he": "החלפה פשוטה"},
    "vigenere": {"en": "Vigenère", "he": "ויז'נר"},
    "double_columnar": {"en": "Double columnar transposition", "he": "חילוף עמודות כפול"},
    "adfgvx": {"en": "ADFGVX-like (Polybius + transposition)", "he": "דמוי ADFGVX (פוליביוס + חילוף)"},
    "vic": {"en": "VIC-like (checkerboard, two transpositions, indicator)",
            "he": "דמוי VIC (לוח מדלג, שני חילופים, מחוון)"},
}
FORBIDDEN_WORDS = ("невзламыва", "абсолютно стойк", "абсолютно надёжн", "unbreakable", "absolutely secure",
                   "uncrackable", "בלתי שביר", "בלתי ניתן לפיצוח")
FONT_FILE = "data/fonts/LiberationMono-Regular.ttf"
MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")
DESCRIBED_OPS = classic.CLASSIC_OPS + atoms.ATOM_OPS   # операции обоих режимов должны быть зарегистрированы


class Doc:
    """Документ как список строк (вид, текст): вид нужен PDF (выравнивание, иврит)."""

    def __init__(self, width: int, indent: int):
        self.width, self.indent = width, indent
        self.lines: list[tuple[str, str]] = []

    def add(self, kind: str, text: str = "") -> None:
        self.lines.append((kind, text))

    def title(self, text: str) -> None:
        wrapped = textwrap.wrap(text, self.width) or [""]
        rule = "-" * max(len(line) for line in wrapped)
        self.add("rule", rule)
        for line in wrapped:
            self.add("title", line)
        self.add("rule", rule)
        self.add("blank")

    def heading(self, text: str) -> None:
        self.add("heading", text)
        self.add("blank")

    def underlined(self, text: str) -> None:
        self.add("heading", text)
        self.add("rule", "-" * len(text))

    def para(self, text: str, hang: int = 0) -> None:
        for line in textwrap.wrap(text, self.width, subsequent_indent=" " * hang,
                                  break_long_words=True, break_on_hyphens=False) or [""]:
            self.add("text", line)

    def labelled(self, label: str, value: str, label_width: int, extra: int = 0) -> None:
        """«    Подпись:   значение…» с переносом значения под начало значения."""
        lead = " " * (self.indent + extra)
        head = f"{lead}{(label + ':') if label else '':<{label_width + 1}} "
        room = max(10, self.width - len(head))
        chunks = textwrap.wrap(value, room, break_long_words=True, break_on_hyphens=False) or [""]
        self.add("block", head + chunks[0])
        for chunk in chunks[1:]:
            self.add("block", " " * len(head) + chunk)

    def grid(self, lines: list[str], extra: int = 4) -> None:
        lead = " " * (self.indent + extra)
        for line in lines:
            text = lead + line
            while len(text) > self.width:          # таблицы шире строки переносятся (редко)
                self.add("grid", text[:self.width])
                text = lead + text[self.width:]
            self.add("grid", text)

    def blank(self) -> None:
        self.add("blank")

    def text(self) -> str:
        return "\n".join(text for _, text in self.lines).rstrip() + "\n"


# ------------------------------------------------------------------ пример

def context_for(lang: str, settings):
    _, model = registry.prepare(lang, settings)
    return make_context(lang, settings, model.unigram)


def example_word(lang: str, length: int, ctx) -> np.ndarray:
    words = EXAMPLE_WORDS[lang]
    exact = [w for w in words if len(clean(w, ctx.alphabet)) == length]
    word = exact[0] if exact else min((w for w in words if len(w) >= length), key=len, default=words[-1])
    codes = clean(word, ctx.alphabet)
    codes = codes[codes < ctx.letters]
    return np.resize(codes, length).astype(np.int32)


def example_key(pipeline, lang: str, seed: int):
    """Ключ примера: случайный материал, но ключевые слова — настоящие слова языка."""
    rng = np.random.default_rng(seed)
    _, materials = pipeline.random_key(rng)
    for i, material in enumerate(materials):
        if "keyword" in material:
            material["keyword"] = example_word(lang, len(material["keyword"]), pipeline.ctx)
        if "main" in material and pipeline.kinds[i] != DIGITS:
            material["main"] = example_word(lang, len(material["main"]), pipeline.ctx) % int(pipeline.sizes[i])
    return pipeline.key_from_materials(materials), materials


def show_material(material: dict, lang: str, ctx, kind: str, size: int, texts: dict) -> str:
    names = FIELD_NAMES[lang]
    parts = []
    for name, value in material.items():
        if name == "keyword":
            text = "".join(ctx.alphabet.symbols[int(c)] for c in value)
        elif name in ("digits", "blanks"):
            text = "".join(str(int(c)) for c in value)
        elif name == "route":
            text = texts["routes"][int(value) % 4]
        elif name in ("main", "group"):
            text = format_stream(value, ctx, kind, size, group=0)
        elif name == "counter":
            text = ", ".join(str(int(c)) for c in value)
        else:
            text = str(value)
        parts.append(f"{names.get(name, name)} {text}")
    return ", ".join(parts)


def grouped(codes, ctx, kind: str, size: int) -> str:
    text = format_stream(codes, ctx, kind, size, group=0)
    return " ".join(text[i:i + 5] for i in range(0, len(text), 5))


def stage_values(spec, stage, pipeline, i: int, texts: dict) -> dict:
    """Числа для подстановки в шаблоны этапа."""
    p = [int(v) for v in pipeline.params[i]]
    m = int(pipeline.sizes[i])
    values = {"n": i + 1, "m": m, "kw": stage.params[0] if stage.params else 0,
              "kind": texts["kind"][pipeline.kinds[i]]}
    op = stage.op
    if op == "A2":
        values.update(period=stage.params[1], variant=texts["variants"][stage.params[0]])
    elif op == "A5":
        values.update(rows=p[1], cols=p[2])
    elif op == "A6":
        values.update(blanks=p[1], top=10 - p[1])
    elif op == "A7":
        nd, side = stage.params[0], p[3]
        t = texts["ops"]["A7"]
        values.update(nd=nd, period=stage.params[1], kw=stage.params[2], side=side,
                      grid=(t["square"] if nd == 2 else t["cube"]).format(side=side),
                      groups=t["pairs"] if nd == 2 else t["triples"], third="" if nd == 2 else t["third"])
    elif op == "A8":
        values.update(seed=stage.params[0], lag_a=p[1], lag_b=p[2])
    elif op in ("A9", "A10", "A11", "A13"):
        values.update(width=stage.params[0])
        if op == "A11":
            values["routes"] = "; ".join(f"{name} — {detail}" for name, detail in
                                         zip(texts["routes"], texts["route_detail"]))
    elif op == "A12":
        values.update(rails=stage.params[0], last=2 * (stage.params[0] - 1) - 1)
    elif op == "A14":
        values.update(main=p[0], group=p[1], lag_a=p[2], lag_b=p[3])
    elif op == "B2":
        values.update(length=stage.params[2], source=texts["sources"][stage.params[1]], lag_a=p[3], lag_b=p[4])
    elif op == "B3":
        values.update(side=p[1])
    elif op == "B4":
        period = stage.params[0]
        values.update(side=p[2], kw=stage.params[1], cells=p[2] * p[2], period=period, double=2 * period,
                      merge=texts["merge_period"].format(period=period) if period else texts["merge_pairs"],
                      period_key=f"; {period}" if period else "")
    elif op == "B5":
        values.update(blanks=p[1], top=10 - p[1])
    elif op == "B6":
        values.update(width=stage.params[0], write=texts["writes"][stage.params[1]],
                      read=texts["reads"][stage.params[2]])
    elif op == "B7":
        values.update(block=stage.params[0])
    elif op == "B8":
        values.update(length=stage.params[0])
    elif op == "B9":
        values.update(width=stage.params[0])
    elif op == "B10":
        values.update(bits=stage.params[0])
    elif op == "B12":
        values.update(seed=stage.params[0], lag_a=p[1], lag_b=p[2])
    return values


def text_variant(stage, field: str) -> str | None:
    """Какой вариант шаблона нужен: у Виженера и ADD — по действию, у ADD ключ — по источнику, …"""
    op = stage.op
    if op in ("A2", "B2") and field in ("enc", "dec"):
        return str(stage.params[0])
    if op == "B2" and field in ("key", "prep"):
        return f"s{stage.params[1]}"
    if op == "B4" and field in ("enc", "dec"):
        return "p1" if stage.params[0] else "p0"
    if op == "B6" and field in ("key", "prep"):
        return "k" if stage.params[2] == 0 or stage.params[1] == 2 else "u"
    return None


def op_text(op: str, field: str, values: dict, texts: dict, variant=None, stage=None) -> str:
    entry = texts["ops"].get(op) or {}
    if stage is not None:
        variant = text_variant(stage, field)
    template = entry.get(f"{field}_{variant}") if variant is not None else None
    template = template or entry.get(field, "")
    return template.format(**values)


def example_block(doc: Doc, number: int, lang: str, genome: Genome, settings, texts: dict, seed: int,
                  doc_lang: str) -> None:
    """Пример на языке lang; подписи — на языке описания doc_lang."""
    ctx = context_for(lang, settings)
    pipeline = build_pipeline(genome, ctx)
    keys, materials = example_key(pipeline, lang, seed)
    raw = EXAMPLE_TEXTS[lang]
    plain = clean(raw, ctx.alphabet).astype(np.int32)
    steps = pipeline.encrypt_steps(plain, keys)
    if not np.array_equal(pipeline.decrypt(steps[-1], keys), plain):
        raise ValueError(f"пример на языке {lang} не расшифровывается")
    lab = texts["labels"]
    doc.underlined(texts["sections"]["example"].format(n=number))
    doc.blank()
    labels = [lab["language"], lab["key"], lab["plain"], lab["clean"], lab["cipher"]] + \
        [lab["after"].format(n=i + 1) for i in range(len(pipeline.specs))]
    w = max(len(x) for x in labels)
    doc.labelled(lab["language"], texts["lang_names"][lang], w)
    for i, (spec, stage) in enumerate(zip(pipeline.specs, genome.stages)):
        key_text = show_material(materials[i], doc_lang, ctx, pipeline.kinds[i], int(pipeline.sizes[i]), texts)
        doc.labelled(lab["key"] if i == 0 else "", f"{i + 1}) {key_text}", w)
    doc.add("block", " " * doc.indent + lab["tables"] + ":")
    for i, (spec, stage) in enumerate(zip(pipeline.specs, genome.stages)):
        seg = keys[pipeline.offsets[i]:pipeline.offsets[i + 1]]
        lines = stage_tables(stage.op, pipeline.params[i], seg, ctx, pipeline.kinds[i], int(pipeline.sizes[i]),
                             steps[i], materials[i], texts, doc.width - doc.indent - 4, int(pipeline.sizes[i + 1]))
        if lines:
            doc.add("block", " " * (doc.indent + 2) + f"{i + 1}) {spec.names[doc_lang]}")
            doc.grid(lines)
    doc.labelled(lab["plain"], raw, w)
    doc.labelled(lab["clean"], format_stream(plain, ctx, "L", ctx.size, group=0), w)
    for i in range(len(pipeline.specs)):
        kind, size = pipeline.kinds[i + 1], int(pipeline.sizes[i + 1])
        value = format_stream(steps[i + 1], ctx, kind, size) if kind in (DIGITS, COORDS) else grouped(steps[i + 1], ctx,
                                                                                           kind, size)
        doc.labelled(lab["after"].format(n=i + 1), value, w)
    final_kind, final_size = pipeline.kinds[-1], int(pipeline.sizes[-1])
    final = format_stream(steps[-1], ctx, final_kind, final_size) if final_kind == DIGITS else \
        grouped(steps[-1], ctx, final_kind, final_size)
    doc.labelled(lab["cipher"], final, w)
    doc.add("block", " " * doc.indent + lab["check"])
    doc.blank()


# ------------------------------------------------------------------ всё описание

def candidate_name(candidate: dict, lang: str) -> str:
    for key, (title, genome) in BENCHMARKS.items():
        if genome.canonical() == candidate["genome"]:
            return title if lang == "ru" else BENCHMARK_NAMES[key][lang]
    return candidate.get("names", {}).get(lang) or candidate["name"]


def build_doc(candidate: dict, summary: dict, settings, lang: str) -> Doc:
    texts = TEXTS[lang]
    width, indent = settings["report.line_width"], settings["report.example_indent"]
    doc = Doc(width, indent)
    genome = Genome.parse(candidate["genome"])
    name = candidate_name(candidate, lang)
    sec = texts["sections"]
    run_langs = summary.get("languages", [lang])
    ctx = context_for(lang if lang in run_langs else run_langs[0], settings)
    pipeline = build_pipeline(genome, ctx)

    doc.title(texts["title"].format(name=name))
    # 2. Введение / Как получен
    if genome.mode == "B":
        doc.heading(sec["how"])
        doc.para(texts["intro_b"].format(name=name, date=summary.get("finished", ""), run=summary.get("run_id", ""),
                                         count=len(genome)))
    else:
        doc.heading(sec["intro"])
        doc.para(texts["intro_a"].format(name=name, count=len(genome)))
        doc.blank()
        doc.para(texts["history_title"])
        for op in dict.fromkeys(stage.op for stage in genome.stages):
            doc.para(f"- {OPS[op].names[lang]}: {texts['ops'][op]['history']}", hang=2)
        families = {OPS[stage.op].family for stage in genome.stages}
        combo = []
        if len(genome) == 1:
            combo.append(texts["combo"]["single"])
        if "transposition" in families and families & {"substitution", "polyalphabetic", "fractionation", "gamma"}:
            combo.append(texts["combo"]["mix"])
        ops = [stage.op for stage in genome.stages]
        if "A7" in ops:
            combo.append(texts["combo"]["fraction"])
        to_digits = [i for i, op in enumerate(ops) if op in ("A4", "A5", "A6")]
        if to_digits and any(OPS[op].family == "transposition" for op in ops[to_digits[0] + 1:]):
            combo.append(texts["combo"]["split"])
        if "gamma" in families:
            combo.append(texts["combo"]["gamma"])
        if "indicator" in families:
            combo.append(texts["combo"]["indicator"])
        if combo:
            doc.blank()
            doc.para(" ".join(combo))
    doc.blank()
    # 3. Устройство
    doc.heading(sec["design"])
    for i, (spec, stage) in enumerate(zip(pipeline.specs, genome.stages)):
        values = stage_values(spec, stage, pipeline, i, texts)
        purpose = op_text(stage.op, "purpose", values, texts, stage=stage)
        doc.para(texts["stage"].format(n=i + 1, name=spec.names[lang]) + " " + purpose[:1].upper() + purpose[1:])
    doc.blank()
    # 4. Ключ
    doc.heading(sec["key"])
    doc.para(texts["key_intro"].format(chars=pipeline.material_chars(), bits=f"{pipeline.keyspace_bits():.0f}"))
    for i, (spec, stage) in enumerate(zip(pipeline.specs, genome.stages)):
        values = stage_values(spec, stage, pipeline, i, texts)
        key_text = op_text(stage.op, "key", values, texts, stage=stage)
        doc.para(texts["key_item"].format(letter=texts["enum"][i % len(texts["enum"])], n=i + 1, text=key_text),
                 hang=4)
    doc.blank()
    # 5. Подготовка
    doc.heading(sec["prep"])
    doc.para(texts["prep_intro"])
    for i, (spec, stage) in enumerate(zip(pipeline.specs, genome.stages)):
        values = stage_values(spec, stage, pipeline, i, texts)
        doc.para("- " + op_text(stage.op, "prep", values, texts, stage=stage), hang=2)
    doc.blank()
    # 6. Особые случаи
    doc.heading(sec["special"])
    special = texts["special"]
    doc.para("- " + (special["space_symbol"] if settings["text.space_as_symbol"] else special["spaces"]), hang=2)
    doc.para("- " + (special["digits_keep"] if settings["text.digits"] == "keep" else special["digits_remove"]),
             hang=2)
    if "ru" in run_langs:
        doc.para("- " + (special["yo_keep"] if settings["text.ru_keep_yo"] else special["yo"]), hang=2)
        if settings["text.ru_hard_to_soft"]:
            doc.para("- " + special["hard"], hang=2)
    if "he" in run_langs:
        doc.para("- " + special["finals"], hang=2)
    if set(run_langs) & {"ru", "en"}:
        doc.para("- " + special["case"], hang=2)
    doc.para("- " + special["filler"], hang=2)
    if any(int(pipeline.sizes[i]) > ctx.size and pipeline.kinds[i] != DIGITS for i in range(1, len(pipeline.sizes))):
        doc.para("- " + special["extra"], hang=2)
    if pipeline.kinds[-1] == DIGITS:
        doc.para("- " + special["digits_groups"], hang=2)
    doc.blank()
    # 7–8. Зашифровка и расшифровка
    doc.heading(sec["enc"])
    doc.para(texts["enc_intro"])
    for i, (spec, stage) in enumerate(zip(pipeline.specs, genome.stages)):
        values = stage_values(spec, stage, pipeline, i, texts)
        doc.para(f"{i + 1}. " + op_text(stage.op, "enc", values, texts, stage=stage), hang=3)
    doc.blank()
    doc.heading(sec["dec"])
    doc.para(texts["dec_intro"])
    for k, i in enumerate(reversed(range(len(pipeline.specs)))):
        spec, stage = pipeline.specs[i], genome.stages[i]
        values = stage_values(spec, stage, pipeline, i, texts)
        doc.para(f"{k + 1}. " + op_text(stage.op, "dec", values, texts, stage=stage), hang=3)
    doc.blank()
    # 9–10. Примеры
    seed = int(genome.digest(), 16) % (2**32)
    others = [l for l in ("ru", "en", "he") if l != lang] if settings["report.examples_other_languages"] else []
    number = 1
    for example_lang in [lang] + others:
        try:
            example_block(doc, number, example_lang, genome, settings, TEXTS[lang], seed + number, lang)
            number += 1
        except (GenomeError, KeyError, ValueError) as exc:
            if example_lang == lang:
                raise
            doc.para(f"({texts['lang_names'][example_lang]}: {exc})")
    # 11. Проверка стойкости
    st = texts["strength"]
    doc.heading(sec["strength"])
    doc.para(st["intro"])
    doc.blank()
    baselines = summary.get("baselines", {})
    base = ", ".join(f"{texts['lang_names'][l]} {baselines.get(l, 0):.2f}".replace(".", ",") for l in run_langs)
    doc.para(st["table"].format(base=base))
    accuracy = candidate.get("accuracy", {})
    names_w = max(len(f"{c} {texts['attacks'][c]}") for c in texts["attacks"])
    header = " " * (doc.indent + names_w + 2) + "".join(f"{texts['lang_short'][l]:>9}" for l in run_langs)
    doc.add("grid", header[:doc.width])
    for code in ("T1", "T2", "T3", "T4", "T5", "T6", "T7"):
        cells = [accuracy.get(f"{code}|{l}") for l in run_langs]
        if all(c is None for c in cells):
            continue
        row = " " * doc.indent + f"{code} {texts['attacks'][code]}".ljust(names_w + 2)
        row += "".join(f"{('—' if c is None else f'{c:.2f}'.replace('.', ',')):>9}" for c in cells)
        doc.add("grid", row[:doc.width])
    doc.blank()
    doc.para(st["break"])
    level3 = candidate.get("level3", {})
    for l in run_langs:
        info = level3.get(l)
        lang_name = texts["lang_names"][l]
        if not info:
            doc.para("- " + st["untested"].format(lang=lang_name), hang=2)
        elif info.get("min_break_length"):
            doc.para("- " + st["break_value"].format(lang=lang_name, length=info["min_break_length"]), hang=2)
        else:
            doc.para("- " + st["unbroken"].format(lang=lang_name, length=info.get("max_length")), hang=2)
    doc.blank()
    doc.para(st["key"].format(bits=f"{candidate.get('key_bits') or pipeline.keyspace_bits():.0f}",
                              chars=candidate.get("key_chars") or pipeline.material_chars()))
    benches = [c for c in summary.get("candidates", []) if c["kind"] == "benchmark"]
    if benches:
        doc.blank()
        doc.para(st["bench"])
        doc.para("- " + st["this"].format(strength=f"{candidate['strength']:.2f}".replace(".", ",")), hang=2)
        for b in benches:
            doc.para("- " + st["bench_line"].format(name=candidate_name(b, lang),
                                                    strength=f"{b['strength']:.2f}".replace(".", ",")), hang=2)
    doc.blank()
    doc.para(st["phrase"])
    doc.blank()
    # 12. Трудоёмкость
    wk = texts["work"]
    doc.heading(sec["work"])
    seconds = settings["cost.seconds_per_op"]
    doc.para(wk["intro"].format(sec=f"{seconds:g}".replace(".", ",")))
    prep, per_letter, _ = pipeline.cost()
    prep = candidate.get("cost_prep", prep)
    per_letter = candidate.get("cost_per_letter", per_letter)
    spread = candidate.get("error_spread") or 0.0
    factor = 1.0 + settings["cost.lambda"] * spread
    for length in settings["report.time_lengths"]:
        minutes = (prep + per_letter * length) * seconds / 60.0 * factor
        doc.para("- " + wk["line"].format(length=length, minutes=f"{minutes:.0f}"), hang=2)
    doc.para(wk["error"].format(percent=f"{spread * 100:.0f}"))
    doc.blank()
    # 13. Последняя строка
    program = APP_NAME if lang == "ru" else APP_NAME_EN
    doc.para(texts["footer"].format(program=program, version=__version__, run=summary.get("run_id", "—"),
                                    date=time.strftime("%Y-%m-%d")))
    return doc


def check_doc(doc: Doc, width: int) -> None:
    text = doc.text().lower()
    for word in FORBIDDEN_WORDS:
        if word in text:
            raise ValueError(f"в описании запрещённое слово «{word}»")
    for _, line in doc.lines:
        if len(line) > width:
            raise ValueError(f"строка длиннее {width} символов: {line[:40]}…")


def description_text(candidate: dict, summary: dict, settings, lang: str) -> str:
    doc = build_doc(candidate, summary, settings, lang)
    check_doc(doc, settings["report.line_width"])
    return doc.text()


# ------------------------------------------------------------------ PDF

def font_path() -> str:
    """Файл шрифта в cache/ (из встроенных файлов программы — так работает и в .exe)."""
    target = paths.CACHE_DIR / "fonts" / os.path.basename(FONT_FILE)
    data = resources.resource_bytes(FONT_FILE)
    if not target.exists() or target.stat().st_size != len(data):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return str(target)


def covered(path: str) -> set[int]:
    from fontTools.ttLib import TTFont as FontFile
    return set(FontFile(path).getBestCmap())


def render_pdf(doc: Doc, path: str, lang: str, title: str) -> None:
    from bidi import get_display
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font = font_path()
    cmap = covered(font)
    if "CipherMono" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("CipherMono", font))
    page_w, page_h = A4
    size, leading, margin_x, margin_y = 9.5, 12.4, 42.0, 50.0
    pdf = canvas.Canvas(path, pagesize=A4)
    pdf.setTitle(title)
    pdf.setAuthor(f"{APP_NAME_EN} {__version__}")
    page = 1

    def footer() -> None:
        pdf.setFont("CipherMono", 8)
        pdf.drawCentredString(page_w / 2, margin_y / 2, f"- {page} -")

    char_w = pdfmetrics.stringWidth("M", "CipherMono", size)
    blocks = {}                                    # иврит: таблица — блоком у правого края
    if lang == "he":
        start = None
        for i, (kind, text) in enumerate(doc.lines + [("end", "")]):
            if kind == "grid" and start is None:
                start = i
            elif kind != "grid" and start is not None:
                widest = max(len(doc.lines[j][1].rstrip()) for j in range(start, i))
                for j in range(start, i):
                    blocks[j] = widest
                start = None
    y = page_h - margin_y
    for index, (kind, text) in enumerate(doc.lines):
        if y < margin_y:
            footer()
            pdf.showPage()
            page += 1
            y = page_h - margin_y
        line = "".join(ch if ord(ch) in cmap or ch == " " else "?" for ch in text)
        hebrew = any("\u0590" <= ch <= "\u05ff" for ch in line)
        if kind == "grid" and hebrew and ": " in line:      # «подпись: значение» внутри таблицы — как текст
            kind = "block"
            blocks.pop(index, None)
        pdf.setFont("CipherMono", size)
        if hebrew and kind != "grid":
            line = get_display(line)
            if lang == "he":                  # python-bidi не отражает скобки — делаем сами
                line = line.translate(MIRROR)
        if index in blocks:
            pdf.drawString(page_w - margin_x - blocks[index] * char_w, y, line)
        elif lang == "he" and kind != "grid":
            pdf.drawRightString(page_w - margin_x, y, line.strip())
        else:
            pdf.drawString(margin_x, y, line)
        y -= leading
    footer()
    pdf.save()


def export_candidate(candidate: dict, summary: dict, settings, lang: str, folder: str) -> list[str]:
    """Описание в .txt, .pdf и .json; возвращает пути файлов."""
    doc = build_doc(candidate, summary, settings, lang)
    check_doc(doc, settings["report.line_width"])
    os.makedirs(folder, exist_ok=True)
    base = os.path.join(folder, f"{candidate.get('file_name') or Genome.parse(candidate['genome']).digest()}_{lang}")
    with open(base + ".txt", "w", encoding="utf-8") as f:
        f.write(doc.text())
    render_pdf(doc, base + ".pdf", lang, TEXTS[lang]["title"].format(name=candidate_name(candidate, lang)))
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump({"language": lang, "language_name": LANGUAGE_NAMES[lang], "run_id": summary.get("run_id"),
                   "program": f"{APP_NAME_EN} {__version__}", "candidate": candidate}, f,
                  ensure_ascii=False, indent=2, default=float)
    return [base + ".txt", base + ".pdf", base + ".json"]
