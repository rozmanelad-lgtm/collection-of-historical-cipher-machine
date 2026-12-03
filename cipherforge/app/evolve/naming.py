"""Имена найденных шифров: произносимое слово из хеша генома и короткий номер
(SPEC.md, раздел 10). У каждого слога есть написание латиницей, кириллицей
и ивритом, так что имя одинаково звучит в описаниях на трёх языках."""

from __future__ import annotations

import hashlib

SYLLABLES = (
    ("ka", "ка", "קה"), ("ro", "ро", "רו"), ("mi", "ми", "מי"), ("ta", "та", "טה"),
    ("lo", "ло", "לו"), ("ne", "не", "נה"), ("sa", "са", "סה"), ("vi", "ви", "וי"),
    ("do", "до", "דו"), ("ri", "ри", "רי"), ("ma", "ма", "מה"), ("ke", "ке", "קה"),
    ("no", "но", "נו"), ("la", "ла", "לה"), ("ti", "ти", "טי"), ("bo", "бо", "בו"),
    ("ze", "зе", "זה"), ("ga", "га", "גה"), ("mo", "мо", "מו"), ("di", "ди", "די"),
    ("ra", "ра", "רה"), ("se", "се", "סה"), ("na", "на", "נה"), ("pi", "пи", "פי"),
)


def cipher_name(genome_text: str, lang: str = "en") -> str:
    """«Karomi-17» / «Карами-17» / «קהרומי-17» — одно и то же имя на трёх языках."""
    digest = hashlib.sha256(genome_text.encode("utf-8")).digest()
    column = {"en": 0, "ru": 1, "he": 2}[lang]
    word = "".join(SYLLABLES[b % len(SYLLABLES)][column] for b in digest[:3])
    number = int.from_bytes(digest[3:5], "big") % 90 + 10
    if lang == "en":
        word = word.capitalize()
    elif lang == "ru":
        word = word[0].upper() + word[1:]
    return f"{word}-{number}"


def plain_name(genome_text: str, lang: str = "en") -> str:
    """Имя латиницей по умолчанию (для имён файлов)."""
    return cipher_name(genome_text, lang)
