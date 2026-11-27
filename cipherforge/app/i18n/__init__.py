"""Строки интерфейса (app/i18n/ru.json)."""

from __future__ import annotations

import json
import logging
from functools import lru_cache

from app import paths

log = logging.getLogger(__name__)


@lru_cache(maxsize=None)
def strings(lang: str = "ru") -> dict:
    with open(paths.I18N_DIR / f"{lang}.json", encoding="utf-8") as f:
        return json.load(f)


def t(*parts: str, **fmt) -> str:
    """Строка по пути, например t("tabs", "start") или t("settings", "ga.population", "label").

    Части пути передаются отдельно, потому что ключи настроек сами содержат точки.
    Если строки нет, возвращается заметная заглушка, а не исключение.
    """
    node = strings()
    for part in parts:
        if not isinstance(node, dict) or part not in node:
            log.warning("Нет строки интерфейса: %s", "/".join(parts))
            return "⟨" + "/".join(parts) + "⟩"
        node = node[part]
    if not isinstance(node, str):
        return "⟨" + "/".join(parts) + "⟩"
    return node.format(**fmt) if fmt else node


def lookup(*parts: str, default=None):
    """Значение любого типа по пути (например, номер этапа), или default."""
    node = strings()
    for part in parts:
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def setting_label(key: str) -> str:
    return t("settings", key, "label")


def setting_tip(key: str) -> str:
    return t("settings", key, "tip")
