"""Загрузка, проверка и сохранение настроек.

Файлы программы (только чтение, читаются через app/resources.py):
  app/config/defaults.json    все значения по умолчанию (числа из SPEC.md);
  app/config/schema.json      описание каждой настройки: тип, диапазон, уровень
                              (основная или расширенная), вкладка и группа;
  app/config/profiles/*.json  готовые профили «Быстро», «Средне», «Тщательно».
Файлы пользователя (в paths.USER_CONFIG_DIR, обычно app/config):
  settings.json               то, что пользователь изменил (создаётся само);
  profiles/custom/*.json      профили, сохранённые пользователем.
Подписи и подсказки к настройкам лежат в app/i18n/ru.json.

Внутри программы настройки адресуются плоскими ключами через точку:
settings["ga.population"].
"""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from app import paths, resources
from app.i18n import setting_label, t

log = logging.getLogger(__name__)

BUILTIN_PROFILES = ("fast", "medium", "thorough")
DEFAULT_PROFILE = "medium"
LEVELS = ("basic", "advanced")
TABS = ("start", "methods", "attacks", "scoring", "genetics", "corpora", "run",
        "results", "try", "help")
TYPES = ("bool", "int", "float", "choice", "multichoice", "int_list", "optional_int",
         "optional_int_list", "string", "source_list")
SOURCE_LANGS = ("en", "ru", "he")
_BAD_NAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                     *(f"LPT{i}" for i in range(1, 10))}


class SettingsError(ValueError):
    """Неверное значение настройки. Текст исключения показывается пользователю."""


# ------------------------------------------------------------------ JSON

def read_json(path: Path | str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json_atomic(path: Path | str, data: Any) -> None:
    """Пишет JSON через временный файл и переименование: файл не останется недописанным."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def flatten(tree: dict, prefix: str = "") -> dict:
    """{"ga": {"population": 100}} → {"ga.population": 100}."""
    flat = {}
    for key, value in tree.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(flatten(value, full))
        else:
            flat[full] = value
    return flat


def unflatten(flat: dict) -> dict:
    """{"ga.population": 100} → {"ga": {"population": 100}}."""
    tree: dict = {}
    for key, value in flat.items():
        node = tree
        *head, last = key.split(".")
        for part in head:
            node = node.setdefault(part, {})
        node[last] = value
    return tree


def format_number(value: float) -> str:
    """Число для сообщений по-русски: 1 000 000, 0,5."""
    if isinstance(value, int) or (isinstance(value, float) and value.is_integer()):
        return f"{int(value):,}".replace(",", " ")
    return f"{value:g}".replace(".", ",")


# ------------------------------------------------------------------ схема

def _is_int(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, float) and value.is_integer())


class Schema:
    """Описание всех настроек из schema.json и проверка значений."""

    def __init__(self, entries: dict[str, dict]):
        for key, spec in entries.items():
            self._check_spec(key, spec)
        self.entries = entries

    @classmethod
    def load(cls) -> "Schema":
        return cls(resources.resource_json("config/schema.json"))

    @staticmethod
    def _check_spec(key: str, spec: dict) -> None:
        """Ошибки в самой схеме — ошибки программы, а не пользователя."""
        problems = []
        if spec.get("type") not in TYPES:
            problems.append(f"неизвестный тип {spec.get('type')!r}")
        if spec.get("level") not in LEVELS:
            problems.append(f"неизвестный уровень {spec.get('level')!r}")
        if spec.get("tab") not in TABS:
            problems.append(f"неизвестная вкладка {spec.get('tab')!r}")
        if not isinstance(spec.get("group"), str):
            problems.append("нет группы")
        if "min" in spec and "max" in spec and spec["min"] > spec["max"]:
            problems.append("min больше max")
        if spec.get("type") in ("choice", "multichoice") and not spec.get("choices"):
            problems.append("нет вариантов")
        if problems:
            raise ValueError(f"schema.json, «{key}»: " + "; ".join(problems))

    def __contains__(self, key: str) -> bool:
        return key in self.entries

    def keys(self) -> list[str]:
        return list(self.entries)

    def spec(self, key: str) -> dict:
        return self.entries[key]

    def keys_for(self, tab: str, show_advanced: bool = True) -> list[str]:
        """Ключи вкладки в порядке схемы; без расширенных, если они скрыты."""
        return [key for key, spec in self.entries.items()
                if spec["tab"] == tab and (show_advanced or spec["level"] == "basic")]

    def validate(self, key: str, value: Any) -> Any:
        """Проверяет значение и возвращает его в нормальном виде. Иначе SettingsError."""
        spec = self.entries.get(key)
        if spec is None:
            raise SettingsError(t("validation", "unknown_key", key=key))
        return getattr(self, "_check_" + spec["type"])(setting_label(key), spec, value)

    # --- проверки по типам

    @staticmethod
    def _check_bool(label: str, spec: dict, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        raise SettingsError(t("validation", "bool", label=label))

    @staticmethod
    def _check_int(label: str, spec: dict, value: Any) -> int:
        if not _is_int(value) or not spec["min"] <= value <= spec["max"]:
            raise SettingsError(t("validation", "int", label=label,
                                  min=format_number(spec["min"]), max=format_number(spec["max"])))
        value = int(value)
        step = spec.get("multiple_of")
        if step and value % step:
            raise SettingsError(t("validation", "multiple_of", label=label, step=step))
        return value

    @staticmethod
    def _check_float(label: str, spec: dict, value: Any) -> float:
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or not spec["min"] <= value <= spec["max"]):
            raise SettingsError(t("validation", "float", label=label,
                                  min=format_number(spec["min"]), max=format_number(spec["max"])))
        return float(value)

    @staticmethod
    def _check_choice(label: str, spec: dict, value: Any) -> str:
        if isinstance(value, str) and value in spec["choices"]:
            return value
        raise SettingsError(t("validation", "choice", label=label, value=value))

    @staticmethod
    def _check_multichoice(label: str, spec: dict, value: Any) -> list:
        if (not isinstance(value, list) or len(set(map(str, value))) != len(value)
                or any(item not in spec["choices"] for item in value)):
            raise SettingsError(t("validation", "multichoice", label=label))
        if len(value) < spec.get("min_items", 0):
            raise SettingsError(t("validation", "min_items", label=label, count=spec["min_items"]))
        if "max_items" in spec and len(value) > spec["max_items"]:
            raise SettingsError(t("validation", "max_items", label=label, count=spec["max_items"]))
        return list(value)

    @staticmethod
    def _check_int_list(label: str, spec: dict, value: Any) -> list:
        if (not isinstance(value, list)
                or any(not _is_int(v) or not spec["min"] <= v <= spec["max"] for v in value)):
            raise SettingsError(t("validation", "int_list", label=label,
                                  min=format_number(spec["min"]), max=format_number(spec["max"])))
        if len(value) < spec.get("min_items", 0):
            raise SettingsError(t("validation", "min_items", label=label, count=spec["min_items"]))
        if "max_items" in spec and len(value) > spec["max_items"]:
            raise SettingsError(t("validation", "max_items", label=label, count=spec["max_items"]))
        result = [int(v) for v in value]
        if spec.get("increasing") and any(a >= b for a, b in zip(result, result[1:])):
            raise SettingsError(t("validation", "increasing", label=label))
        if spec.get("range") and (len(result) != 2 or result[0] > result[1]):
            raise SettingsError(t("validation", "range", label=label,
                                  min=format_number(spec["min"]), max=format_number(spec["max"])))
        return result

    @staticmethod
    def _check_optional_int(label: str, spec: dict, value: Any) -> int | None:
        if value is None:
            return None
        if not _is_int(value) or not spec["min"] <= value <= spec["max"]:
            raise SettingsError(t("validation", "optional_int", label=label,
                                  min=format_number(spec["min"]), max=format_number(spec["max"])))
        return int(value)

    @staticmethod
    def _check_optional_int_list(label: str, spec: dict, value: Any) -> list | None:
        if value is None:
            return None
        if (not isinstance(value, list) or len(value) != spec["length"]
                or any(not _is_int(v) or not spec["min"] <= v <= spec["max"] for v in value)):
            raise SettingsError(t("validation", "optional_int_list", label=label,
                                  length=spec["length"], min=format_number(spec["min"]),
                                  max=format_number(spec["max"])))
        return [int(v) for v in value]

    @staticmethod
    def _check_string(label: str, spec: dict, value: Any) -> str:
        low, high = spec.get("min_length", 0), spec.get("max_length", 1000)
        if not isinstance(value, str) or not low <= len(value.strip()) <= high:
            raise SettingsError(t("validation", "string", label=label, min=low, max=high))
        return value.strip()

    @staticmethod
    def _check_source_list(label: str, spec: dict, value: Any) -> list:
        error = SettingsError(t("validation", "source_list", label=label))
        if not isinstance(value, list):
            raise error
        result = []
        for item in value:
            if not isinstance(item, dict):
                raise error
            fields = {name: item.get(name) for name in ("url", "lang", "license", "title")}
            if (not all(isinstance(v, str) and v.strip() for v in fields.values())
                    or not fields["url"].lower().startswith("https://")
                    or fields["lang"] not in SOURCE_LANGS):
                raise error
            result.append({name: v.strip() for name, v in fields.items()})
        return result


# ------------------------------------------------------------------ настройки

class Settings:
    """Текущие значения всех настроек с проверкой при каждом изменении."""

    def __init__(self, schema: Schema, defaults: dict, user_dir: Path):
        self.schema = schema
        self.user_dir = Path(user_dir)
        self.user_file = self.user_dir / "settings.json"
        self._defaults = copy.deepcopy(defaults)
        self._values = copy.deepcopy(defaults)
        self.warnings: list[str] = []

    @classmethod
    def load(cls, user_dir: Path | str | None = None) -> "Settings":
        """Значения по умолчанию + сохранённые изменения пользователя (user_dir/settings.json)."""
        schema = Schema.load()
        defaults = flatten(resources.resource_json("config/defaults.json"))
        cls.check_defaults(schema, defaults)
        settings = cls(schema, defaults, Path(user_dir) if user_dir else paths.USER_CONFIG_DIR)
        settings._read_user_file()
        return settings

    @staticmethod
    def check_defaults(schema: Schema, defaults: dict) -> None:
        """defaults.json и schema.json должны описывать одни и те же настройки."""
        missing = sorted(set(schema.keys()) - set(defaults))
        extra = sorted(set(defaults) - set(schema.keys()))
        if missing or extra:
            raise ValueError(f"defaults.json и schema.json не совпадают: нет значений для "
                             f"{missing}, нет описания для {extra}")
        for key, value in defaults.items():
            schema.validate(key, value)

    def _warn(self, text: str) -> None:
        self.warnings.append(text)
        log.warning(text)

    def _read_user_file(self) -> None:
        if not self.user_file.exists():
            return
        try:
            data = read_json(self.user_file)
            values = data["values"]
            if not isinstance(values, dict):
                raise ValueError("values — не словарь")
        except (OSError, ValueError, KeyError, TypeError):
            # Испорченный файл не удаляем, а откладываем в сторону.
            backup = self.user_file.with_name(
                f"{self.user_file.stem}.broken-{time.strftime('%Y%m%d-%H%M%S')}.json")
            try:
                self.user_file.replace(backup)
            except OSError:
                backup = self.user_file
            self._warn(t("validation", "settings_unreadable", path=self.user_file.name,
                         backup=backup.name))
            return
        for key, value in values.items():
            try:
                self._values[key] = self.schema.validate(key, value)
            except SettingsError as exc:
                self._warn(t("validation", "settings_skipped", key=key,
                             path=self.user_file.name, reason=str(exc)))

    # --- чтение и запись значений

    def __getitem__(self, key: str) -> Any:
        return self._values[key]

    def __contains__(self, key: str) -> bool:
        return key in self._values

    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)

    def default(self, key: str) -> Any:
        return copy.deepcopy(self._defaults[key])

    def keys(self) -> list[str]:
        return list(self._values)

    def set(self, key: str, value: Any) -> Any:
        """Ставит значение после проверки; при ошибке — SettingsError, значение не меняется."""
        self._values[key] = self.schema.validate(key, value)
        return self._values[key]

    def update(self, values: dict) -> None:
        """Ставит несколько значений: либо все сразу, либо при ошибке ни одного."""
        checked = {key: self.schema.validate(key, value) for key, value in values.items()}
        self._values.update(checked)

    def reset_to_defaults(self) -> None:
        self._values = copy.deepcopy(self._defaults)

    def changed(self) -> dict:
        """Настройки, которые отличаются от значений по умолчанию."""
        return {key: copy.deepcopy(value) for key, value in self._values.items()
                if value != self._defaults[key]}

    def as_flat(self) -> dict:
        return copy.deepcopy(self._values)

    def as_nested(self) -> dict:
        return unflatten(self.as_flat())

    def save(self) -> None:
        """Сохраняет в settings.json только изменённые настройки."""
        write_json_atomic(self.user_file, {"version": 1, "values": self.changed()})

    # --- профили

    @property
    def custom_profiles_dir(self) -> Path:
        return self.user_dir / "profiles" / "custom"

    def list_profiles(self) -> list[dict]:
        """Готовые профили и профили пользователя: имя, название, описание."""
        result = []
        for name in BUILTIN_PROFILES:
            data = resources.resource_json(f"config/profiles/{name}.json")
            result.append({"name": name, "title": data.get("title", name),
                           "description": data.get("description", ""), "builtin": True})
        if self.custom_profiles_dir.is_dir():
            for path in sorted(self.custom_profiles_dir.glob("*.json")):
                try:
                    data = read_json(path)
                except (OSError, ValueError):
                    log.warning("Профиль %s не прочитан", path)
                    continue
                result.append({"name": path.stem, "title": data.get("title", path.stem),
                               "description": data.get("description", ""), "builtin": False})
        return result

    def apply_profile(self, name: str) -> None:
        """Готовый профиль меняет только свои ключи; свой профиль задаёт все настройки целиком."""
        builtin = name in BUILTIN_PROFILES
        path = self.custom_profiles_dir / f"{name}.json"
        if not builtin and not path.is_file():
            raise SettingsError(t("validation", "profile_missing", name=name))
        try:
            data = (resources.resource_json(f"config/profiles/{name}.json") if builtin
                    else read_json(path))
            values = data["values"]
            if not isinstance(values, dict):
                raise ValueError
            checked = {key: self.schema.validate(key, value) for key, value in values.items()}
        except SettingsError as exc:
            raise SettingsError(t("validation", "profile_invalid", name=name, reason=exc)) from exc
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise SettingsError(t("validation", "profile_invalid", name=name, reason=exc)) from exc
        if not builtin:
            self.reset_to_defaults()
        self._values.update(checked)
        self._values["run.profile"] = name

    def save_custom_profile(self, name: str, description: str = "") -> Path:
        """Сохраняет все текущие настройки как свой профиль."""
        name = name.strip()
        if (not name or len(name) > 64 or name.startswith(".") or _BAD_NAME_CHARS.search(name)
                or name.upper() in _WINDOWS_RESERVED):
            raise SettingsError(t("validation", "profile_name"))
        if name in BUILTIN_PROFILES:
            raise SettingsError(t("validation", "profile_builtin", name=name))
        values = {k: v for k, v in self.changed().items() if k != "run.profile"}
        path = self.custom_profiles_dir / f"{name}.json"
        write_json_atomic(path, {"title": name, "description": description, "values": values})
        self._values["run.profile"] = name
        return path
