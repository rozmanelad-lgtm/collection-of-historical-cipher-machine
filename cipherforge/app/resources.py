"""Файлы программы (только чтение): значения по умолчанию, схема, профили, строки, значок.

Пути — относительно папки app, например "config/defaults.json". В однофайловой
сборке (packaging/build_single_file.py) этот модуль заменяется встроенными данными,
поэтому весь остальной код читает такие файлы только через эти функции.
"""

import json

from app import paths


def resource_bytes(relative: str) -> bytes:
    return (paths.APP_DIR / relative).read_bytes()


def resource_text(relative: str) -> str:
    return resource_bytes(relative).decode("utf-8")


def resource_json(relative: str):
    return json.loads(resource_text(relative))


def resource_exists(relative: str) -> bool:
    return (paths.APP_DIR / relative).is_file()
