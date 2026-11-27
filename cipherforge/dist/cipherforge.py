#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ШифроКузня (CipherForge) 0.1.0 — вся программа в одном файле.

Запуск:
    pip install PyQt6
    python cipherforge.py

Превратить в .exe (Windows):
    pip install pyinstaller
    pyinstaller --onefile --windowed --name CipherForge --icon cipherforge.ico cipherforge.py

Файлы пользователя (config/settings.json, журналы, результаты, корпуса) программа
создаёт рядом с этим файлом, а у .exe — рядом с .exe. Если туда писать нельзя
(например, Program Files), — в папке CipherForge в домашней папке пользователя.

Файл собран из исходников (папка app) скриптом packaging/build_single_file.py:
правьте исходники и пересобирайте, а не этот файл.
"""

from __future__ import annotations

import sys

if sys.version_info < (3, 10):
    sys.exit("Нужен Python 3.10 или новее, а запущен %d.%d." % sys.version_info[:2])
try:   # проверяем заранее, чтобы ошибка была понятной
    __import__("PyQt6.QtWidgets")
except ImportError as _exc:
    sys.exit(f"Не удалось загрузить PyQt6 ({_exc}).\nУстановите его командой:  pip install PyQt6")


# ============================================================================
# Импорты всех модулей
# ============================================================================

import argparse
import base64
import copy
import faulthandler
import json
import logging
import math
import os
import re
import sys
import tempfile
import time
import traceback
from functools import lru_cache
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QMainWindow, QTabWidget, QVBoxLayout, QWidget


# ============================================================================
# app/__init__.py — ШифроКузня (CipherForge): поиск ручных шифров генетическим алгоритмом.
# ============================================================================

APP_NAME = "ШифроКузня"
APP_NAME_EN = "CipherForge"
__version__ = "0.1.0"


# ============================================================================
# app/config/derived.py — Величины, которые вычисляются из настроек и не хранятся отдельно.
# ============================================================================

ATTACK_CODES = ("T1", "T2", "T3", "T4", "T5", "T6", "T7")


def total_runs(s) -> int:
    """Прогонов всего = популяция × поколения (раздел 17)."""
    return s["ga.population"] * s["ga.generations"]


def l2_candidates(s) -> int:
    """Сколько лучших кандидатов поколения идёт на уровень 2 (не меньше одного)."""
    return max(1, math.ceil(round(s["ga.population"] * s["ladder.l2.top_fraction"], 9)))


def l3_attack_types(s) -> int:
    """Типов атак на уровне 3: все включённые обучающие и резервные плюс усиленные."""
    count = sum(1 for code in ATTACK_CODES if s[f"attacks.{code}.enabled"])
    if s["attacks.reserve_boost.enabled"]:
        count += sum(1 for code in s["attacks.reserve_boost.attacks"]
                     if s[f"attacks.{code}.enabled"])
    return count


def estimate_attacks(s, languages=None) -> int:
    """Ориентировочное число атак за весь прогон (как в таблице раздела 17).

    Уровень 1: каждый прогон × атак на прогон.
    Уровень 2: лучшие в каждом поколении × дополнительных атак.
    Уровень 3: финалисты × типы атак × длины текста × повторы.
    Всё — на каждом выбранном языке и для каждого перезапуска.
    """
    langs = len(s["run.languages"] if languages is None else languages)
    level1 = total_runs(s) * s["ladder.l1.attacks_per_run"]
    level2 = l2_candidates(s) * s["ga.generations"] * s["ladder.l2.extra_attacks"]
    level3 = (s["ladder.l3.max_finalists"] * l3_attack_types(s)
              * len(s["ladder.l3.text_lengths"]) * s["ladder.l3.repeats"])
    return (level1 + level2 + level3) * langs * s["ga.restarts"]


# ============================================================================
# app/paths.py — Пути программы. Всё считается от папки программы — никаких жёстко прописанных путей.
# ============================================================================

SINGLE_FILE = True                            # True в однофайловой сборке (packaging/build_single_file.py)
FROZEN = bool(getattr(sys, "frozen", False))   # программа превращена в .exe (PyInstaller и т. п.)

APP_DIR = Path(__file__).resolve().parent      # папка пакета app (файлы программы)


def _program_root() -> Path:
    if FROZEN:      # рядом с .exe, а не во временной папке, куда .exe себя распаковывает
        return Path(sys.executable).resolve().parent
    return APP_DIR if SINGLE_FILE else APP_DIR.parent


def _writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".cipherforge-write-test"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


ROOT = _program_root()
if (FROZEN or SINGLE_FILE) and not _writable(ROOT):
    ROOT = Path.home() / "CipherForge"         # например, если .exe лежит в Program Files

# Настройки пользователя: в обычном варианте — app/config (как в SPEC.md),
# в однофайловом и в .exe — папка config рядом с программой.
USER_CONFIG_DIR = ROOT / "config" if (FROZEN or SINGLE_FILE) else APP_DIR / "config"
CORPUS_DIR = ROOT / "corpus"
CACHE_DIR = ROOT / "cache"
LOGS_DIR = ROOT / "logs"
RESULTS_DIR = ROOT / "results"
DOCS_DIR = ROOT / "docs"
LANGUAGES = ("en", "ru", "he")


def ensure_runtime_dirs() -> None:
    """Создаёт папки, которые программа заполняет во время работы."""
    for folder in (CACHE_DIR, LOGS_DIR, RESULTS_DIR, USER_CONFIG_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    for lang in LANGUAGES:
        (CORPUS_DIR / lang).mkdir(parents=True, exist_ok=True)


# ============================================================================
# app/resources.py — встроенные файлы программы
# ============================================================================

_TEXT_RESOURCES = {
    'config/defaults.json': r"""{
  "run": {
    "mode": "A",
    "languages": [
      "en",
      "ru",
      "he"
    ],
    "profile": "medium",
    "budget_mode": "runs",
    "attack_budget": 310000,
    "warn_hours": 24.0
  },
  "ui": {
    "font_size": 0,
    "show_advanced": false
  },
  "mode_a": {
    "max_stages": 4,
    "seed_with_benchmarks": true,
    "order": {
      "last_stage_transposition": false,
      "max_consecutive_transpositions": 0
    }
  },
  "mode_b": {
    "max_stages": 6,
    "require_nonlinear_and_transposition": false,
    "simplify_finalists": true,
    "simplify_tolerance": 0.02
  },
  "genome": {
    "allow_digit_ciphertext": true
  },
  "grids": {
    "polybius_max_side": 9,
    "fractionation_max_side": 4,
    "override": {
      "en": {
        "polybius": null,
        "trifid": null,
        "checkerboard_blanks": null
      },
      "ru": {
        "polybius": null,
        "trifid": null,
        "checkerboard_blanks": null
      },
      "he": {
        "polybius": null,
        "trifid": null,
        "checkerboard_blanks": null
      }
    }
  },
  "attacks": {
    "T1": {
      "enabled": true,
      "role": "training",
      "weight": 1.0
    },
    "T2": {
      "enabled": true,
      "role": "training",
      "weight": 1.0
    },
    "T3": {
      "enabled": true,
      "role": "reserve",
      "weight": 1.0
    },
    "T4": {
      "enabled": true,
      "role": "training",
      "weight": 1.0,
      "known_length": 20,
      "position_known": true
    },
    "T5": {
      "enabled": true,
      "role": "training",
      "weight": 1.0,
      "messages": 3
    },
    "T6": {
      "enabled": true,
      "role": "training",
      "weight": 1.0
    },
    "T7": {
      "enabled": true,
      "role": "training",
      "weight": 1.0,
      "max_keyspace_bits": 22
    },
    "reserve_boost": {
      "enabled": true,
      "attacks": [
        "T2",
        "T4"
      ],
      "multiplier": 5.0
    },
    "broken_threshold": 0.8,
    "sa_initial_accept": 0.8
  },
  "checks": {
    "C1": {
      "enabled": true,
      "weight": 0.2
    },
    "C2": {
      "enabled": true,
      "weight": 0.2,
      "max_period": 30,
      "z_threshold": 3.0
    },
    "C3": {
      "enabled": true,
      "weight": 0.15,
      "ngram": 3
    },
    "C4": {
      "enabled": true,
      "weight": 0.3,
      "steps": [
        1,
        2,
        4
      ]
    },
    "C5": {
      "enabled": true,
      "weight": 0.05
    },
    "C6": {
      "enabled": true,
      "weight": 0.1,
      "full_bits": 128
    }
  },
  "ladder": {
    "l1": {
      "attacks_per_run": 3,
      "text_length": 300,
      "min_attack_share": 0.05,
      "sa_iterations": 10000,
      "sa_restarts": 2,
      "known_param_sizes": true
    },
    "l2": {
      "top_fraction": 0.1,
      "extra_attacks": 3,
      "text_lengths": [
        300,
        600
      ],
      "sa_iterations": 30000,
      "sa_restarts": 3,
      "known_param_sizes": true
    },
    "l3": {
      "max_finalists": 20,
      "text_lengths": [
        100,
        200,
        400,
        800,
        1600
      ],
      "repeats": 5,
      "sa_iterations": 100000,
      "sa_restarts": 5,
      "known_param_sizes": true
    }
  },
  "calibration": {
    "text_length": 300,
    "min_accuracy": 0.9,
    "vigenere_period": 5,
    "max_columnar_width": 10
  },
  "fitness": {
    "objectives": "two",
    "single": {
      "alpha": 0.3,
      "beta": 0.2
    },
    "attack_aggregate": "mean",
    "language_aggregate": "min",
    "w_att": 0.8,
    "w_chk": 0.2,
    "kappa": 0.1
  },
  "cost": {
    "seconds_per_op": 4.0,
    "reference_length": 200,
    "error_trials": 20,
    "lambda": 1.0
  },
  "constraints": {
    "max_ops_per_letter": 20.0,
    "max_prep_ops": 400,
    "max_length_growth": 3.0
  },
  "keys": {
    "max_material_chars": 40,
    "min_keyspace_bits": 80,
    "keyspace_mode": "hard",
    "derive_subkeys": false
  },
  "ga": {
    "population": 100,
    "generations": 300,
    "seed": null,
    "restarts": 1,
    "init_min_stages": 1,
    "init_max_stages": 0,
    "crossover_prob": 0.7,
    "crossover_type": "one_point",
    "mutation_prob": 0.3,
    "mutations_per_individual": 1,
    "mutation_weights": {
      "change_param": 0.35,
      "replace_stage": 0.2,
      "insert_stage": 0.15,
      "delete_stage": 0.15,
      "swap_stages": 0.1,
      "keyword_length": 0.05
    },
    "adaptive_mutation": false,
    "adaptive_mutation_max": 0.6,
    "adaptive_after": 10,
    "selection": "nsga2",
    "nsga3_divisions": 12,
    "parent_selection": "tournament_dcd",
    "tournament_size": 3,
    "elite_count": 2,
    "replacement": "mu_plus_lambda",
    "offspring_ratio": 1.0,
    "immigrants_fraction": 0.0,
    "dedupe_population": false,
    "islands": 1,
    "migration_interval": 10,
    "migration_size": 2,
    "stagnation_generations": 30,
    "stagnation_epsilon": 0.0,
    "max_hours": 0.0
  },
  "perf": {
    "processes": 0,
    "checkpoint_every": 5,
    "auto_speed_calibration": true
  },
  "text": {
    "ru_keep_yo": false,
    "ru_hard_to_soft": false,
    "space_as_symbol": false,
    "digits": "remove"
  },
  "corpus": {
    "min_letters": 2000000,
    "recommended_letters": 10000000,
    "heldout_fraction": 0.1,
    "sources": []
  },
  "lm": {
    "attack_ngram": 4,
    "smoothing_k": 0.5
  },
  "report": {
    "language": "ru",
    "examples_other_languages": true,
    "line_width": 78,
    "example_indent": 4,
    "time_lengths": [
      100,
      200,
      500
    ]
  }
}
""",
    'config/profiles/fast.json': r"""{
  "title": "Быстро",
  "description": "Пробный прогон: проверить, что всё работает. На трёх языках около 18 тыс. атак.",
  "values": {
    "ga.population": 40,
    "ga.generations": 60,
    "ladder.l1.attacks_per_run": 2,
    "ladder.l1.sa_iterations": 5000,
    "ladder.l1.sa_restarts": 1,
    "ladder.l2.top_fraction": 0.1,
    "ladder.l2.extra_attacks": 2,
    "ladder.l3.max_finalists": 10,
    "ladder.l3.text_lengths": [
      150,
      300,
      600
    ],
    "ladder.l3.repeats": 3,
    "run.attack_budget": 18000
  }
}
""",
    'config/profiles/medium.json': r"""{
  "title": "Средне",
  "description": "Значения по умолчанию: разумный баланс времени и качества. На трёх языках около 310 тыс. атак.",
  "values": {
    "ga.population": 100,
    "ga.generations": 300,
    "ladder.l1.attacks_per_run": 3,
    "ladder.l1.sa_iterations": 10000,
    "ladder.l1.sa_restarts": 2,
    "ladder.l2.top_fraction": 0.1,
    "ladder.l2.extra_attacks": 3,
    "ladder.l3.max_finalists": 20,
    "ladder.l3.text_lengths": [
      100,
      200,
      400,
      800,
      1600
    ],
    "ladder.l3.repeats": 5,
    "run.attack_budget": 310000
  }
}
""",
    'config/profiles/thorough.json': r"""{
  "title": "Тщательно",
  "description": "Долгий подробный поиск. На трёх языках около 2,3 млн атак.",
  "values": {
    "ga.population": 200,
    "ga.generations": 1000,
    "ladder.l1.attacks_per_run": 3,
    "ladder.l1.sa_iterations": 20000,
    "ladder.l1.sa_restarts": 3,
    "ladder.l2.top_fraction": 0.15,
    "ladder.l2.extra_attacks": 5,
    "ladder.l3.max_finalists": 30,
    "ladder.l3.text_lengths": [
      100,
      200,
      400,
      800,
      1600,
      3200
    ],
    "ladder.l3.repeats": 10,
    "run.attack_budget": 2300000
  }
}
""",
    'config/schema.json': r"""{
  "run.mode": {
    "type": "choice",
    "choices": [
      "A",
      "B"
    ],
    "level": "basic",
    "tab": "start",
    "group": "start.run"
  },
  "run.languages": {
    "type": "multichoice",
    "choices": [
      "en",
      "ru",
      "he"
    ],
    "min_items": 1,
    "level": "basic",
    "tab": "start",
    "group": "start.run"
  },
  "run.profile": {
    "type": "string",
    "min_length": 1,
    "max_length": 64,
    "level": "basic",
    "tab": "start",
    "group": "start.run"
  },
  "run.budget_mode": {
    "type": "choice",
    "choices": [
      "runs",
      "attacks"
    ],
    "level": "basic",
    "tab": "start",
    "group": "start.budget"
  },
  "run.attack_budget": {
    "type": "int",
    "min": 1000,
    "max": 1000000000,
    "level": "basic",
    "tab": "start",
    "group": "start.budget"
  },
  "run.warn_hours": {
    "type": "float",
    "min": 0.5,
    "max": 10000,
    "step": 0.5,
    "level": "advanced",
    "tab": "start",
    "group": "start.budget"
  },
  "ui.font_size": {
    "type": "int",
    "min": 0,
    "max": 32,
    "level": "basic",
    "tab": "start",
    "group": "start.ui"
  },
  "ui.show_advanced": {
    "type": "bool",
    "level": "basic",
    "tab": "start",
    "group": "start.ui"
  },
  "mode_a.max_stages": {
    "type": "int",
    "min": 1,
    "max": 8,
    "level": "basic",
    "tab": "methods",
    "group": "methods.mode_a"
  },
  "mode_a.seed_with_benchmarks": {
    "type": "bool",
    "level": "advanced",
    "tab": "methods",
    "group": "methods.mode_a"
  },
  "mode_a.order.last_stage_transposition": {
    "type": "bool",
    "level": "advanced",
    "tab": "methods",
    "group": "methods.mode_a"
  },
  "mode_a.order.max_consecutive_transpositions": {
    "type": "int",
    "min": 0,
    "max": 8,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.mode_a"
  },
  "mode_b.max_stages": {
    "type": "int",
    "min": 1,
    "max": 12,
    "level": "basic",
    "tab": "methods",
    "group": "methods.mode_b"
  },
  "mode_b.require_nonlinear_and_transposition": {
    "type": "bool",
    "level": "advanced",
    "tab": "methods",
    "group": "methods.mode_b"
  },
  "mode_b.simplify_finalists": {
    "type": "bool",
    "level": "advanced",
    "tab": "methods",
    "group": "methods.mode_b"
  },
  "mode_b.simplify_tolerance": {
    "type": "float",
    "min": 0,
    "max": 0.5,
    "step": 0.005,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.mode_b"
  },
  "genome.allow_digit_ciphertext": {
    "type": "bool",
    "level": "advanced",
    "tab": "methods",
    "group": "methods.genome"
  },
  "grids.polybius_max_side": {
    "type": "int",
    "min": 2,
    "max": 10,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.fractionation_max_side": {
    "type": "int",
    "min": 2,
    "max": 9,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.override.en.polybius": {
    "type": "optional_int_list",
    "length": 2,
    "min": 2,
    "max": 10,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.override.en.trifid": {
    "type": "optional_int_list",
    "length": 3,
    "min": 2,
    "max": 9,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.override.en.checkerboard_blanks": {
    "type": "optional_int",
    "min": 1,
    "max": 5,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.override.ru.polybius": {
    "type": "optional_int_list",
    "length": 2,
    "min": 2,
    "max": 10,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.override.ru.trifid": {
    "type": "optional_int_list",
    "length": 3,
    "min": 2,
    "max": 9,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.override.ru.checkerboard_blanks": {
    "type": "optional_int",
    "min": 1,
    "max": 5,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.override.he.polybius": {
    "type": "optional_int_list",
    "length": 2,
    "min": 2,
    "max": 10,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.override.he.trifid": {
    "type": "optional_int_list",
    "length": 3,
    "min": 2,
    "max": 9,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "grids.override.he.checkerboard_blanks": {
    "type": "optional_int",
    "min": 1,
    "max": 5,
    "level": "advanced",
    "tab": "methods",
    "group": "methods.grids"
  },
  "attacks.T1.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T1.role": {
    "type": "choice",
    "choices": [
      "training",
      "reserve"
    ],
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T1.weight": {
    "type": "float",
    "min": 0,
    "max": 100,
    "step": 0.1,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T2.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T2.role": {
    "type": "choice",
    "choices": [
      "training",
      "reserve"
    ],
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T2.weight": {
    "type": "float",
    "min": 0,
    "max": 100,
    "step": 0.1,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T3.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T3.role": {
    "type": "choice",
    "choices": [
      "training",
      "reserve"
    ],
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T3.weight": {
    "type": "float",
    "min": 0,
    "max": 100,
    "step": 0.1,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T4.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T4.role": {
    "type": "choice",
    "choices": [
      "training",
      "reserve"
    ],
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T4.weight": {
    "type": "float",
    "min": 0,
    "max": 100,
    "step": 0.1,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T5.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T5.role": {
    "type": "choice",
    "choices": [
      "training",
      "reserve"
    ],
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T5.weight": {
    "type": "float",
    "min": 0,
    "max": 100,
    "step": 0.1,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T6.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T6.role": {
    "type": "choice",
    "choices": [
      "training",
      "reserve"
    ],
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T6.weight": {
    "type": "float",
    "min": 0,
    "max": 100,
    "step": 0.1,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T7.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T7.role": {
    "type": "choice",
    "choices": [
      "training",
      "reserve"
    ],
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.T7.weight": {
    "type": "float",
    "min": 0,
    "max": 100,
    "step": 0.1,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.reserve_boost.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.reserve_boost.attacks": {
    "type": "multichoice",
    "choices": [
      "T1",
      "T2",
      "T3",
      "T4",
      "T5",
      "T6",
      "T7"
    ],
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.reserve_boost.multiplier": {
    "type": "float",
    "min": 1,
    "max": 100,
    "step": 0.5,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.list"
  },
  "attacks.broken_threshold": {
    "type": "float",
    "min": 0.1,
    "max": 1.0,
    "step": 0.05,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.common"
  },
  "attacks.sa_initial_accept": {
    "type": "float",
    "min": 0.05,
    "max": 0.99,
    "step": 0.05,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.common"
  },
  "attacks.T4.known_length": {
    "type": "int",
    "min": 1,
    "max": 1000,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.params"
  },
  "attacks.T4.position_known": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.params"
  },
  "attacks.T5.messages": {
    "type": "int",
    "min": 2,
    "max": 50,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.params"
  },
  "attacks.T7.max_keyspace_bits": {
    "type": "int",
    "min": 4,
    "max": 40,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.params"
  },
  "checks.C1.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C1.weight": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C2.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C2.weight": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C3.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C3.weight": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C4.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C4.weight": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C5.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C5.weight": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C6.enabled": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C6.weight": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C2.max_period": {
    "type": "int",
    "min": 2,
    "max": 200,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C2.z_threshold": {
    "type": "float",
    "min": 1,
    "max": 10,
    "step": 0.1,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C3.ngram": {
    "type": "int",
    "min": 2,
    "max": 8,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C4.steps": {
    "type": "int_list",
    "min": 1,
    "max": 50,
    "min_items": 1,
    "max_items": 10,
    "increasing": true,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "checks.C6.full_bits": {
    "type": "int",
    "min": 16,
    "max": 1024,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.checks"
  },
  "ladder.l1.attacks_per_run": {
    "type": "int",
    "min": 1,
    "max": 20,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l1"
  },
  "ladder.l1.text_length": {
    "type": "int",
    "min": 50,
    "max": 10000,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l1"
  },
  "ladder.l1.min_attack_share": {
    "type": "float",
    "min": 0,
    "max": 0.5,
    "step": 0.01,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l1"
  },
  "ladder.l2.top_fraction": {
    "type": "float",
    "min": 0.01,
    "max": 1,
    "step": 0.01,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l2"
  },
  "ladder.l2.extra_attacks": {
    "type": "int",
    "min": 0,
    "max": 50,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l2"
  },
  "ladder.l2.text_lengths": {
    "type": "int_list",
    "min": 50,
    "max": 20000,
    "min_items": 1,
    "max_items": 10,
    "increasing": true,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l2"
  },
  "ladder.l3.max_finalists": {
    "type": "int",
    "min": 1,
    "max": 500,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l3"
  },
  "ladder.l3.text_lengths": {
    "type": "int_list",
    "min": 20,
    "max": 100000,
    "min_items": 1,
    "max_items": 12,
    "increasing": true,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l3"
  },
  "ladder.l3.repeats": {
    "type": "int",
    "min": 1,
    "max": 100,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l3"
  },
  "ladder.l1.sa_iterations": {
    "type": "int",
    "min": 100,
    "max": 100000000,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l1"
  },
  "ladder.l1.sa_restarts": {
    "type": "int",
    "min": 1,
    "max": 1000,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l1"
  },
  "ladder.l1.known_param_sizes": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l1"
  },
  "ladder.l2.sa_iterations": {
    "type": "int",
    "min": 100,
    "max": 100000000,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l2"
  },
  "ladder.l2.sa_restarts": {
    "type": "int",
    "min": 1,
    "max": 1000,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l2"
  },
  "ladder.l2.known_param_sizes": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l2"
  },
  "ladder.l3.sa_iterations": {
    "type": "int",
    "min": 100,
    "max": 100000000,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l3"
  },
  "ladder.l3.sa_restarts": {
    "type": "int",
    "min": 1,
    "max": 1000,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l3"
  },
  "ladder.l3.known_param_sizes": {
    "type": "bool",
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.l3"
  },
  "calibration.text_length": {
    "type": "int",
    "min": 50,
    "max": 5000,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.calibration"
  },
  "calibration.min_accuracy": {
    "type": "float",
    "min": 0.5,
    "max": 1.0,
    "step": 0.01,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.calibration"
  },
  "calibration.vigenere_period": {
    "type": "int",
    "min": 2,
    "max": 30,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.calibration"
  },
  "calibration.max_columnar_width": {
    "type": "int",
    "min": 2,
    "max": 40,
    "level": "advanced",
    "tab": "attacks",
    "group": "attacks.calibration"
  },
  "fitness.objectives": {
    "type": "choice",
    "choices": [
      "two",
      "one",
      "three"
    ],
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.objectives"
  },
  "fitness.single.alpha": {
    "type": "float",
    "min": 0,
    "max": 10,
    "step": 0.05,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.objectives"
  },
  "fitness.single.beta": {
    "type": "float",
    "min": 0,
    "max": 10,
    "step": 0.05,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.objectives"
  },
  "fitness.attack_aggregate": {
    "type": "choice",
    "choices": [
      "mean",
      "max"
    ],
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.strength"
  },
  "fitness.language_aggregate": {
    "type": "choice",
    "choices": [
      "min",
      "mean"
    ],
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.strength"
  },
  "fitness.w_att": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.strength"
  },
  "fitness.w_chk": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.strength"
  },
  "fitness.kappa": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.01,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.strength"
  },
  "cost.seconds_per_op": {
    "type": "float",
    "min": 0.5,
    "max": 60,
    "step": 0.5,
    "level": "basic",
    "tab": "scoring",
    "group": "scoring.cost"
  },
  "cost.reference_length": {
    "type": "int",
    "min": 20,
    "max": 5000,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.cost"
  },
  "cost.error_trials": {
    "type": "int",
    "min": 1,
    "max": 1000,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.cost"
  },
  "cost.lambda": {
    "type": "float",
    "min": 0,
    "max": 10,
    "step": 0.1,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.cost"
  },
  "constraints.max_ops_per_letter": {
    "type": "float",
    "min": 1,
    "max": 200,
    "step": 0.5,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.constraints"
  },
  "constraints.max_prep_ops": {
    "type": "int",
    "min": 0,
    "max": 100000,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.constraints"
  },
  "constraints.max_length_growth": {
    "type": "float",
    "min": 1,
    "max": 10,
    "step": 0.1,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.constraints"
  },
  "keys.max_material_chars": {
    "type": "int",
    "min": 1,
    "max": 500,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.keys"
  },
  "keys.min_keyspace_bits": {
    "type": "int",
    "min": 8,
    "max": 512,
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.keys"
  },
  "keys.keyspace_mode": {
    "type": "choice",
    "choices": [
      "hard",
      "soft"
    ],
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.keys"
  },
  "keys.derive_subkeys": {
    "type": "bool",
    "level": "advanced",
    "tab": "scoring",
    "group": "scoring.keys"
  },
  "ga.population": {
    "type": "int",
    "min": 4,
    "max": 10000,
    "multiple_of": 4,
    "level": "basic",
    "tab": "genetics",
    "group": "genetics.main"
  },
  "ga.generations": {
    "type": "int",
    "min": 1,
    "max": 1000000,
    "level": "basic",
    "tab": "genetics",
    "group": "genetics.main"
  },
  "ga.seed": {
    "type": "optional_int",
    "min": 0,
    "max": 4294967295,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.main"
  },
  "ga.restarts": {
    "type": "int",
    "min": 1,
    "max": 100,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.main"
  },
  "ga.init_min_stages": {
    "type": "int",
    "min": 1,
    "max": 12,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.main"
  },
  "ga.init_max_stages": {
    "type": "int",
    "min": 0,
    "max": 12,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.main"
  },
  "ga.crossover_prob": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.crossover_type": {
    "type": "choice",
    "choices": [
      "one_point",
      "two_point"
    ],
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.mutation_prob": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.mutations_per_individual": {
    "type": "int",
    "min": 1,
    "max": 10,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.mutation_weights.change_param": {
    "type": "float",
    "min": 0,
    "max": 10,
    "step": 0.05,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.mutation_weights.replace_stage": {
    "type": "float",
    "min": 0,
    "max": 10,
    "step": 0.05,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.mutation_weights.insert_stage": {
    "type": "float",
    "min": 0,
    "max": 10,
    "step": 0.05,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.mutation_weights.delete_stage": {
    "type": "float",
    "min": 0,
    "max": 10,
    "step": 0.05,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.mutation_weights.swap_stages": {
    "type": "float",
    "min": 0,
    "max": 10,
    "step": 0.05,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.mutation_weights.keyword_length": {
    "type": "float",
    "min": 0,
    "max": 10,
    "step": 0.05,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.adaptive_mutation": {
    "type": "bool",
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.adaptive_mutation_max": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.05,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.adaptive_after": {
    "type": "int",
    "min": 1,
    "max": 1000,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.operators"
  },
  "ga.selection": {
    "type": "choice",
    "choices": [
      "nsga2",
      "spea2",
      "nsga3"
    ],
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.selection"
  },
  "ga.nsga3_divisions": {
    "type": "int",
    "min": 2,
    "max": 100,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.selection"
  },
  "ga.parent_selection": {
    "type": "choice",
    "choices": [
      "tournament_dcd",
      "tournament",
      "random"
    ],
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.selection"
  },
  "ga.tournament_size": {
    "type": "int",
    "min": 2,
    "max": 20,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.selection"
  },
  "ga.elite_count": {
    "type": "int",
    "min": 0,
    "max": 100,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.selection"
  },
  "ga.replacement": {
    "type": "choice",
    "choices": [
      "mu_plus_lambda",
      "mu_comma_lambda"
    ],
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.selection"
  },
  "ga.offspring_ratio": {
    "type": "float",
    "min": 0.25,
    "max": 10,
    "step": 0.25,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.selection"
  },
  "ga.immigrants_fraction": {
    "type": "float",
    "min": 0,
    "max": 0.5,
    "step": 0.01,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.diversity"
  },
  "ga.dedupe_population": {
    "type": "bool",
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.diversity"
  },
  "ga.islands": {
    "type": "int",
    "min": 1,
    "max": 64,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.diversity"
  },
  "ga.migration_interval": {
    "type": "int",
    "min": 1,
    "max": 1000,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.diversity"
  },
  "ga.migration_size": {
    "type": "int",
    "min": 1,
    "max": 100,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.diversity"
  },
  "ga.stagnation_generations": {
    "type": "int",
    "min": 0,
    "max": 100000,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.stop"
  },
  "ga.stagnation_epsilon": {
    "type": "float",
    "min": 0,
    "max": 1,
    "step": 0.001,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.stop"
  },
  "ga.max_hours": {
    "type": "float",
    "min": 0,
    "max": 10000,
    "step": 0.5,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.stop"
  },
  "perf.processes": {
    "type": "int",
    "min": 0,
    "max": 256,
    "level": "basic",
    "tab": "genetics",
    "group": "genetics.perf"
  },
  "perf.checkpoint_every": {
    "type": "int",
    "min": 1,
    "max": 10000,
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.perf"
  },
  "perf.auto_speed_calibration": {
    "type": "bool",
    "level": "advanced",
    "tab": "genetics",
    "group": "genetics.perf"
  },
  "text.ru_keep_yo": {
    "type": "bool",
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.text"
  },
  "text.ru_hard_to_soft": {
    "type": "bool",
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.text"
  },
  "text.space_as_symbol": {
    "type": "bool",
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.text"
  },
  "text.digits": {
    "type": "choice",
    "choices": [
      "remove",
      "keep"
    ],
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.text"
  },
  "corpus.min_letters": {
    "type": "int",
    "min": 10000,
    "max": 10000000000,
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.corpus"
  },
  "corpus.recommended_letters": {
    "type": "int",
    "min": 10000,
    "max": 10000000000,
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.corpus"
  },
  "corpus.heldout_fraction": {
    "type": "float",
    "min": 0.01,
    "max": 0.5,
    "step": 0.01,
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.corpus"
  },
  "corpus.sources": {
    "type": "source_list",
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.corpus"
  },
  "lm.attack_ngram": {
    "type": "int",
    "min": 2,
    "max": 5,
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.lm"
  },
  "lm.smoothing_k": {
    "type": "float",
    "min": 0.001,
    "max": 10,
    "step": 0.05,
    "level": "advanced",
    "tab": "corpora",
    "group": "corpora.lm"
  },
  "report.language": {
    "type": "choice",
    "choices": [
      "ru",
      "en",
      "he"
    ],
    "level": "basic",
    "tab": "results",
    "group": "results.report"
  },
  "report.examples_other_languages": {
    "type": "bool",
    "level": "advanced",
    "tab": "results",
    "group": "results.report"
  },
  "report.line_width": {
    "type": "int",
    "min": 40,
    "max": 200,
    "level": "advanced",
    "tab": "results",
    "group": "results.report"
  },
  "report.example_indent": {
    "type": "int",
    "min": 0,
    "max": 16,
    "level": "advanced",
    "tab": "results",
    "group": "results.report"
  },
  "report.time_lengths": {
    "type": "int_list",
    "min": 10,
    "max": 100000,
    "min_items": 1,
    "max_items": 10,
    "increasing": true,
    "level": "advanced",
    "tab": "results",
    "group": "results.report"
  }
}
""",
    'i18n/ru.json': r"""{
  "app": {
    "name": "ШифроКузня",
    "name_en": "CipherForge",
    "window_title": "ШифроКузня {version}",
    "ready": "Готово. Настройки: профиль «{profile}».",
    "settings_warnings": "Некоторые сохранённые настройки не прочитаны (подробности в logs/app.log)."
  },
  "tabs": {
    "start": "Старт",
    "methods": "Методы",
    "attacks": "Атаки и проверки",
    "scoring": "Оценка",
    "genetics": "Генетика",
    "corpora": "Корпуса",
    "run": "Прогон",
    "results": "Результаты",
    "try": "Испытать шифр",
    "help": "Справка"
  },
  "tab_info": {
    "start": {
      "stage": 7,
      "text": "Режим (A или B), языки, профиль, число прогонов или бюджет атак, оценка времени. Кнопки «Калибровать скорость», «Проверить оценщик», «Начать», «Пауза», «Продолжить», «Остановить», «Открыть сохранённый прогон»."
    },
    "methods": {
      "stage": 7,
      "text": "Операции режима A и атомы режима B: включение, диапазоны параметров, обязательные и запрещённые элементы, правила порядка, шаблон цепочки."
    },
    "attacks": {
      "stage": 7,
      "text": "Атаки и проверки: включение, веса, параметры, «обучающая» или «резервная», настройки уровней лестницы, порог «взломано», фора атакующему."
    },
    "scoring": {
      "stage": 7,
      "text": "Функция приспособленности («вознаграждение»): цели, веса, сведение по языкам, ограничения, секунд на операцию, опыты с ошибками."
    },
    "genetics": {
      "stage": 7,
      "text": "Популяция, поколения, скрещивание и мутация, отбор, разнообразие, остановка, seed, перезапуски, число процессов."
    },
    "corpora": {
      "stage": 2,
      "text": "Корпуса текстов по языкам: размер, число букв, разбиение, состояние статистики; кнопки «Открыть папку», «Пересобрать статистику», «Скачать»; настройки очистки (Ё, Ъ, пробел, цифры)."
    },
    "run": {
      "stage": 7,
      "text": "Ход прогона: поколение, прогоны и атаки, скорость, оставшееся время, лучшая стойкость, графики фронта Парето и стойкости по поколениям, журнал."
    },
    "results": {
      "stage": 7,
      "text": "Таблица финалистов и эталонов с сортировкой; кнопки «Описание», «Экспорт .txt/.pdf», «Открыть папку»."
    },
    "try": {
      "stage": 7,
      "text": "Выбор шифра, ключ (ввести или «Новый ключ»), текст; «Зашифровать» и «Расшифровать» с промежуточными результатами по этапам."
    },
    "help": {
      "stage": 7,
      "text": "Краткое руководство по программе."
    }
  },
  "placeholder": {
    "title": "Здесь будет:",
    "stage": "Эта вкладка появится на этапе {stage} (план — в SPEC.md, раздел 23).",
    "settings_count": "Настроек на этой вкладке: {basic} основных и {advanced} расширенных (уже есть в app/config/defaults.json)."
  },
  "groups": {
    "start.run": "Прогон",
    "start.budget": "Бюджет",
    "start.ui": "Интерфейс",
    "methods.genome": "Цепочка шифра",
    "methods.mode_a": "Режим A «Классика»",
    "methods.mode_b": "Режим B «Изобретение»",
    "methods.grids": "Размеры сеток",
    "attacks.common": "Общее",
    "attacks.list": "Атаки",
    "attacks.params": "Параметры атак",
    "attacks.checks": "Проверки",
    "attacks.l1": "Уровень 1 — каждый прогон",
    "attacks.l2": "Уровень 2 — лучшие в поколении",
    "attacks.l3": "Уровень 3 — финалисты",
    "attacks.calibration": "Калибровка оценщика",
    "scoring.objectives": "Цели",
    "scoring.strength": "Стойкость",
    "scoring.cost": "Трудоёмкость",
    "scoring.constraints": "Ограничения",
    "scoring.keys": "Ограничения на ключ",
    "genetics.main": "Основное",
    "genetics.operators": "Скрещивание и мутация",
    "genetics.selection": "Отбор",
    "genetics.diversity": "Разнообразие",
    "genetics.stop": "Остановка",
    "genetics.perf": "Производительность",
    "corpora.text": "Очистка текста",
    "corpora.corpus": "Корпуса",
    "corpora.lm": "Языковая модель",
    "results.report": "Описания шифров"
  },
  "levels": {
    "basic": "Основная",
    "advanced": "Расширенная"
  },
  "profiles": {
    "fast": "Быстро",
    "medium": "Средне",
    "thorough": "Тщательно"
  },
  "settings": {
    "run.mode": {
      "label": "Режим",
      "tip": "A «Классика» — шифр собирается из известных методов (замены, дробление, перестановки). B «Изобретение» — из элементарных операций: программа сама придумывает новые методы."
    },
    "run.languages": {
      "label": "Языки",
      "tip": "На каких языках проверять шифр. Один шифр работает для всех выбранных языков, а его стойкость считается по самому слабому из них. По умолчанию все три."
    },
    "run.profile": {
      "label": "Профиль настроек",
      "tip": "Готовый набор значений: «Быстро», «Средне» (по умолчанию) или «Тщательно». Готовый профиль меняет только объём работы (популяцию, поколения, число атак). Свой профиль сохраняет все настройки целиком."
    },
    "run.budget_mode": {
      "label": "Как задать бюджет",
      "tip": "«Число прогонов» — популяция × поколения (вкладка «Генетика»). «Бюджет атак» — общее число атак: прогон остановится, когда они закончатся."
    },
    "run.attack_budget": {
      "label": "Бюджет атак",
      "tip": "Сколько атак всего можно потратить, если выбран «Бюджет атак». Ориентиры для трёх языков: «Быстро» ≈ 18 тыс., «Средне» ≈ 310 тыс., «Тщательно» ≈ 2,3 млн."
    },
    "run.warn_hours": {
      "label": "Предупреждать, если прогон дольше (часов)",
      "tip": "Если оценка времени прогона больше этого числа часов, программа предупредит перед стартом. По умолчанию 24."
    },
    "ui.font_size": {
      "label": "Размер шрифта",
      "tip": "Размер шрифта интерфейса в пунктах. 0 — как в системе (по умолчанию). Разумно 9–16."
    },
    "ui.show_advanced": {
      "label": "Показывать расширенные настройки",
      "tip": "Основные настройки видны всегда. Расширенные нужны для тонкой подстройки; их значения по умолчанию уже рабочие, трогать их не обязательно."
    },
    "mode_a.max_stages": {
      "label": "Максимум этапов (режим A)",
      "tip": "Сколько методов можно соединить в цепочку. Больше этапов — обычно стойче, но дольше шифровать вручную. По умолчанию 4, разумно 2–6."
    },
    "mode_a.seed_with_benchmarks": {
      "label": "Засеять эталонами",
      "tip": "Добавить известные классические шифры (эталоны) в начальную популяцию. Помогает быстрее выйти на хорошие решения. По умолчанию включено."
    },
    "mode_a.order.last_stage_transposition": {
      "label": "Последний этап — перестановка",
      "tip": "Требовать, чтобы цепочка заканчивалась перестановкой. По умолчанию выключено."
    },
    "mode_a.order.max_consecutive_transpositions": {
      "label": "Перестановок подряд, не больше",
      "tip": "Ограничить число перестановок, идущих подряд. 0 — без ограничения (по умолчанию)."
    },
    "mode_b.max_stages": {
      "label": "Максимум атомов (режим B)",
      "tip": "Из скольких элементарных операций может состоять изобретённый шифр. По умолчанию 6, разумно 3–8."
    },
    "mode_b.require_nonlinear_and_transposition": {
      "label": "Обязательно: нелинейная замена и перестановка",
      "tip": "Каждый шифр режима B должен содержать хотя бы одну нелинейную замену (например, TABLE) и одну перестановку. По умолчанию выключено."
    },
    "mode_b.simplify_finalists": {
      "label": "Упрощать финалистов",
      "tip": "У каждого финалиста по очереди пробуется удалить каждый этап. Если стойкость почти не падает, этап удаляется — меньше ручной работы. По умолчанию включено."
    },
    "mode_b.simplify_tolerance": {
      "label": "Допуск при упрощении",
      "tip": "На сколько может упасть стойкость (шкала 0–1), чтобы этап всё равно удалили. По умолчанию 0,02."
    },
    "genome.allow_digit_ciphertext": {
      "label": "Разрешить цифровой шифртекст",
      "tip": "Если включено, шифртекст может состоять из цифр (как у квадрата Полибия). Если выключено — только из букв. По умолчанию включено."
    },
    "grids.polybius_max_side": {
      "label": "Квадрат Полибия: наибольшая сторона",
      "tip": "Наибольшее число строк и столбцов квадрата Полибия (координаты записываются цифрами). По умолчанию 9."
    },
    "grids.fractionation_max_side": {
      "label": "Трёхмерное дробление: наибольшая сторона",
      "tip": "Наибольший размер по каждой оси для трифида и похожих схем. По умолчанию 4."
    },
    "grids.override.en.polybius": {
      "label": "Полибий (английский): свои размеры",
      "tip": "Пусто — программа подберёт сама: минимум лишних клеток, при равенстве форма ближе к квадрату (по умолчанию 3×9). Или задайте строки и столбцы."
    },
    "grids.override.en.trifid": {
      "label": "Трёхмерное дробление (английский): свои размеры",
      "tip": "Пусто — программа подберёт сама (по умолчанию 3×3×3). Или задайте три размера."
    },
    "grids.override.en.checkerboard_blanks": {
      "label": "Таблица с пропусками (английский): пустых клеток",
      "tip": "Сколько пустых клеток в верхней строке; букв с одной цифрой будет 10 минус это число. Пусто — программа подберёт сама (по умолчанию 2)."
    },
    "grids.override.ru.polybius": {
      "label": "Полибий (русский): свои размеры",
      "tip": "Пусто — программа подберёт сама: минимум лишних клеток, при равенстве форма ближе к квадрату (по умолчанию 4×8). Или задайте строки и столбцы."
    },
    "grids.override.ru.trifid": {
      "label": "Трёхмерное дробление (русский): свои размеры",
      "tip": "Пусто — программа подберёт сама (по умолчанию 2×4×4). Или задайте три размера."
    },
    "grids.override.ru.checkerboard_blanks": {
      "label": "Таблица с пропусками (русский): пустых клеток",
      "tip": "Сколько пустых клеток в верхней строке; букв с одной цифрой будет 10 минус это число. Пусто — программа подберёт сама (по умолчанию 3)."
    },
    "grids.override.he.polybius": {
      "label": "Полибий (иврит): свои размеры",
      "tip": "Пусто — программа подберёт сама: минимум лишних клеток, при равенстве форма ближе к квадрату (по умолчанию 4×6). Или задайте строки и столбцы."
    },
    "grids.override.he.trifid": {
      "label": "Трёхмерное дробление (иврит): свои размеры",
      "tip": "Пусто — программа подберёт сама (по умолчанию 2×3×4). Или задайте три размера."
    },
    "grids.override.he.checkerboard_blanks": {
      "label": "Таблица с пропусками (иврит): пустых клеток",
      "tip": "Сколько пустых клеток в верхней строке; букв с одной цифрой будет 10 минус это число. Пусто — программа подберёт сама (по умолчанию 2)."
    },
    "attacks.T1.enabled": {
      "label": "T1 Простая замена: включена",
      "tip": "Отжиг по отображению «символ шифртекста → буква», как будто весь шифр — простая замена. Применима, только если шифртекст той же длины, что и открытый текст. По умолчанию включена."
    },
    "attacks.T1.role": {
      "label": "T1 Простая замена: роль",
      "tip": "Обучающая — по ней идёт эволюция. Резервная — эволюция её не видит; ею проверяют финалистов в конце, чтобы поймать подгонку под обучающие атаки. По умолчанию: обучающая."
    },
    "attacks.T1.weight": {
      "label": "T1 Простая замена: вес",
      "tip": "Как часто эта атака выбирается на уровне 1 относительно других (веса нормируются). По умолчанию 1."
    },
    "attacks.T2.enabled": {
      "label": "T2 Универсальный отжиг: включена",
      "tip": "Отжиг по всему ключу кандидата с оценкой расшифровки по n-граммам. Применима всегда. По умолчанию включена."
    },
    "attacks.T2.role": {
      "label": "T2 Универсальный отжиг: роль",
      "tip": "Обучающая — по ней идёт эволюция. Резервная — эволюция её не видит; ею проверяют финалистов в конце, чтобы поймать подгонку под обучающие атаки. По умолчанию: обучающая."
    },
    "attacks.T2.weight": {
      "label": "T2 Универсальный отжиг: вес",
      "tip": "Как часто эта атака выбирается на уровне 1 относительно других (веса нормируются). По умолчанию 1."
    },
    "attacks.T3.enabled": {
      "label": "T3 Послойная атака: включена",
      "tip": "«Разделяй и властвуй»: сначала подбирается ключ внешних перестановок, потом остальное. Только для цепочек с перестановками. По умолчанию включена."
    },
    "attacks.T3.role": {
      "label": "T3 Послойная атака: роль",
      "tip": "Обучающая — по ней идёт эволюция. Резервная — эволюция её не видит; ею проверяют финалистов в конце, чтобы поймать подгонку под обучающие атаки. По умолчанию: резервная."
    },
    "attacks.T3.weight": {
      "label": "T3 Послойная атака: вес",
      "tip": "Как часто эта атака выбирается на уровне 1 относительно других (веса нормируются). По умолчанию 1."
    },
    "attacks.T4.enabled": {
      "label": "T4 Известный кусок текста: включена",
      "tip": "Атакующий знает часть открытого текста. Применима всегда. По умолчанию включена."
    },
    "attacks.T4.role": {
      "label": "T4 Известный кусок текста: роль",
      "tip": "Обучающая — по ней идёт эволюция. Резервная — эволюция её не видит; ею проверяют финалистов в конце, чтобы поймать подгонку под обучающие атаки. По умолчанию: обучающая."
    },
    "attacks.T4.weight": {
      "label": "T4 Известный кусок текста: вес",
      "tip": "Как часто эта атака выбирается на уровне 1 относительно других (веса нормируются). По умолчанию 1."
    },
    "attacks.T5.enabled": {
      "label": "T5 Несколько сообщений: включена",
      "tip": "Несколько сообщений на одном ключе, общая оценка всех расшифровок. Применима всегда. По умолчанию включена."
    },
    "attacks.T5.role": {
      "label": "T5 Несколько сообщений: роль",
      "tip": "Обучающая — по ней идёт эволюция. Резервная — эволюция её не видит; ею проверяют финалистов в конце, чтобы поймать подгонку под обучающие атаки. По умолчанию: обучающая."
    },
    "attacks.T5.weight": {
      "label": "T5 Несколько сообщений: вес",
      "tip": "Как часто эта атака выбирается на уровне 1 относительно других (веса нормируются). По умолчанию 1."
    },
    "attacks.T6.enabled": {
      "label": "T6 Периодическая атака: включена",
      "tip": "Фридман/Касиски → период → решение столбцов → доводка отжигом. Применима, если проверка C2 нашла период. По умолчанию включена."
    },
    "attacks.T6.role": {
      "label": "T6 Периодическая атака: роль",
      "tip": "Обучающая — по ней идёт эволюция. Резервная — эволюция её не видит; ею проверяют финалистов в конце, чтобы поймать подгонку под обучающие атаки. По умолчанию: обучающая."
    },
    "attacks.T6.weight": {
      "label": "T6 Периодическая атака: вес",
      "tip": "Как часто эта атака выбирается на уровне 1 относительно других (веса нормируются). По умолчанию 1."
    },
    "attacks.T7.enabled": {
      "label": "T7 Полный перебор: включена",
      "tip": "Перебор всех ключей, если их мало (см. порог ниже). По умолчанию включена."
    },
    "attacks.T7.role": {
      "label": "T7 Полный перебор: роль",
      "tip": "Обучающая — по ней идёт эволюция. Резервная — эволюция её не видит; ею проверяют финалистов в конце, чтобы поймать подгонку под обучающие атаки. По умолчанию: обучающая."
    },
    "attacks.T7.weight": {
      "label": "T7 Полный перебор: вес",
      "tip": "Как часто эта атака выбирается на уровне 1 относительно других (веса нормируются). По умолчанию 1."
    },
    "attacks.reserve_boost.enabled": {
      "label": "Усиленные резервные атаки",
      "tip": "Добавить в резерв усиленные версии атак: больше итераций и рестартов, другие тексты. По умолчанию включено (для T2 и T4)."
    },
    "attacks.reserve_boost.attacks": {
      "label": "Какие атаки усиливать",
      "tip": "Усиленные версии каких атак добавить в резерв. По умолчанию T2 и T4."
    },
    "attacks.reserve_boost.multiplier": {
      "label": "Во сколько раз усиливать",
      "tip": "Во сколько раз больше итераций и рестартов у усиленной атаки. По умолчанию 5."
    },
    "attacks.broken_threshold": {
      "label": "Порог «взломано»",
      "tip": "Атака считается успешной, если верно восстановлена не меньше чем такая доля букв. По умолчанию 0,8."
    },
    "attacks.sa_initial_accept": {
      "label": "Отжиг: доля принятых ходов в начале",
      "tip": "Начальная температура отжига подбирается так, чтобы в начале принималась такая доля случайных ходов. По умолчанию 0,8."
    },
    "attacks.T4.known_length": {
      "label": "T4: известных букв",
      "tip": "Сколько букв открытого текста знает атакующий в атаке T4. По умолчанию 20."
    },
    "attacks.T4.position_known": {
      "label": "T4: место куска известно",
      "tip": "Если выключить, атакующий не знает, где стоит известный кусок, и перебирает позиции. По умолчанию место известно."
    },
    "attacks.T5.messages": {
      "label": "T5: сообщений на одном ключе",
      "tip": "Сколько сообщений, зашифрованных одним ключом, получает атакующий. По умолчанию 3."
    },
    "attacks.T7.max_keyspace_bits": {
      "label": "T7: перебор, если ключей не больше 2^N",
      "tip": "Полный перебор применяется, если секретное пространство ключа не больше 2^N. По умолчанию 22 (около 4 млн ключей)."
    },
    "checks.C1.enabled": {
      "label": "C1 Индекс совпадений: включена",
      "tip": "Похож ли индекс совпадений шифртекста на случайный. По умолчанию включена."
    },
    "checks.C1.weight": {
      "label": "C1 Индекс совпадений: вес",
      "tip": "Вес проверки в оценке (веса нормируются). По умолчанию 0,2."
    },
    "checks.C2.enabled": {
      "label": "C2 Периодичность: включена",
      "tip": "Нет ли периода: индекс совпадений каждого k-го символа. По умолчанию включена."
    },
    "checks.C2.weight": {
      "label": "C2 Периодичность: вес",
      "tip": "Вес проверки в оценке (веса нормируются). По умолчанию 0,2."
    },
    "checks.C3.enabled": {
      "label": "C3 Повторы n-грамм: включена",
      "tip": "Число повторяющихся n-грамм против ожидаемого для случайного текста (Касиски). По умолчанию включена."
    },
    "checks.C3.weight": {
      "label": "C3 Повторы n-грамм: вес",
      "tip": "Вес проверки в оценке (веса нормируются). По умолчанию 0,15."
    },
    "checks.C4.enabled": {
      "label": "C4 Гладкость ключа: включена",
      "tip": "Дают ли почти верные ключи почти верный текст (самая важная проверка: если да, отжиг взломает шифр). По умолчанию включена."
    },
    "checks.C4.weight": {
      "label": "C4 Гладкость ключа: вес",
      "tip": "Вес проверки в оценке (веса нормируются). По умолчанию 0,3."
    },
    "checks.C5.enabled": {
      "label": "C5 Рассеивание: включена",
      "tip": "Какая доля шифртекста меняется, если изменить одну букву открытого текста. По умолчанию включена."
    },
    "checks.C5.weight": {
      "label": "C5 Рассеивание: вес",
      "tip": "Вес проверки в оценке (веса нормируются). По умолчанию 0,05."
    },
    "checks.C6.enabled": {
      "label": "C6 Размер ключа: включена",
      "tip": "Сколько бит в пространстве ключей. По умолчанию включена."
    },
    "checks.C6.weight": {
      "label": "C6 Размер ключа: вес",
      "tip": "Вес проверки в оценке (веса нормируются). По умолчанию 0,1."
    },
    "checks.C2.max_period": {
      "label": "C2: наибольший период",
      "tip": "Проверяются периоды k = 2…N. По умолчанию 30."
    },
    "checks.C2.z_threshold": {
      "label": "C2: порог z-оценки",
      "tip": "Период считается найденным, если z-оценка индекса совпадений выше порога. По умолчанию 3."
    },
    "checks.C3.ngram": {
      "label": "C3: длина повторов",
      "tip": "Повторы каких n-грамм считать. По умолчанию 3 (триграммы)."
    },
    "checks.C4.steps": {
      "label": "C4: шагов порчи ключа",
      "tip": "На сколько мелких шагов портить верный ключ перед расшифровкой. По умолчанию 1, 2 и 4."
    },
    "checks.C6.full_bits": {
      "label": "C6: бит для полной оценки",
      "tip": "Оценка размера ключа = биты / N (не больше 1). По умолчанию 128."
    },
    "ladder.l1.attacks_per_run": {
      "label": "Атак на прогон (на каждом языке)",
      "tip": "Сколько атак на каждом языке получает каждый кандидат в каждом прогоне. «Быстро» 2, «Средне» и «Тщательно» 3."
    },
    "ladder.l1.text_length": {
      "label": "Длина текста (букв)",
      "tip": "Длина открытого текста для атак уровня 1. По умолчанию 300."
    },
    "ladder.l1.min_attack_share": {
      "label": "Каждая атака — не реже доли прогонов",
      "tip": "В каждом поколении каждый тип атаки используется хотя бы в такой доле прогонов. По умолчанию 0,05 (5%)."
    },
    "ladder.l2.top_fraction": {
      "label": "Доля лучших",
      "tip": "Какая доля лучших кандидатов поколения получает дополнительные атаки. «Быстро» и «Средне» 0,1, «Тщательно» 0,15."
    },
    "ladder.l2.extra_attacks": {
      "label": "Дополнительных атак на язык",
      "tip": "Сколько ещё атак на каждом языке получает лучший кандидат (из типов, которые на нём пробовались реже всего). «Быстро» 2, «Средне» 3, «Тщательно» 5."
    },
    "ladder.l2.text_lengths": {
      "label": "Длины текста",
      "tip": "Длины открытого текста для атак уровня 2. По умолчанию 300 и 600."
    },
    "ladder.l3.max_finalists": {
      "label": "Финалистов, не больше",
      "tip": "Сколько кандидатов из фронта Парето проходят итоговую проверку. «Быстро» 10, «Средне» 20, «Тщательно» 30."
    },
    "ladder.l3.text_lengths": {
      "label": "Длины текста",
      "tip": "На каких длинах текста проверять финалистов. Итог — наименьшая длина, на которой шифр взламывается. «Средне»: 100, 200, 400, 800, 1600."
    },
    "ladder.l3.repeats": {
      "label": "Повторов",
      "tip": "Сколько раз повторять каждую атаку с разными ключами и текстами. «Быстро» 3, «Средне» 5, «Тщательно» 10."
    },
    "ladder.l1.sa_iterations": {
      "label": "Отжиг: итераций",
      "tip": "Сколько шагов делает отжиг на уровне 1. По умолчанию 10000. «Быстро» 5 000, «Тщательно» 20 000."
    },
    "ladder.l1.sa_restarts": {
      "label": "Отжиг: рестартов",
      "tip": "Сколько раз отжиг начинается заново на уровне 1. По умолчанию 2. «Быстро» 1, «Тщательно» 3."
    },
    "ladder.l1.known_param_sizes": {
      "label": "Размеры секретных параметров известны",
      "tip": "Фора атакующему на уровне 1: он знает размеры секретных параметров (например, длину ключевого слова). Если выключить, атака перебирает их в пределах диапазонов. По умолчанию включено."
    },
    "ladder.l2.sa_iterations": {
      "label": "Отжиг: итераций",
      "tip": "Сколько шагов делает отжиг на уровне 2. По умолчанию 30000."
    },
    "ladder.l2.sa_restarts": {
      "label": "Отжиг: рестартов",
      "tip": "Сколько раз отжиг начинается заново на уровне 2. По умолчанию 3."
    },
    "ladder.l2.known_param_sizes": {
      "label": "Размеры секретных параметров известны",
      "tip": "Фора атакующему на уровне 2: он знает размеры секретных параметров (например, длину ключевого слова). Если выключить, атака перебирает их в пределах диапазонов. По умолчанию включено."
    },
    "ladder.l3.sa_iterations": {
      "label": "Отжиг: итераций",
      "tip": "Сколько шагов делает отжиг на уровне 3. По умолчанию 100000."
    },
    "ladder.l3.sa_restarts": {
      "label": "Отжиг: рестартов",
      "tip": "Сколько раз отжиг начинается заново на уровне 3. По умолчанию 5."
    },
    "ladder.l3.known_param_sizes": {
      "label": "Размеры секретных параметров известны",
      "tip": "Фора атакующему на уровне 3: он знает размеры секретных параметров (например, длину ключевого слова). Если выключить, атака перебирает их в пределах диапазонов. По умолчанию включено."
    },
    "calibration.text_length": {
      "label": "Длина текста (букв)",
      "tip": "Перед каждым прогоном атаки должны взломать заведомо слабые шифры на тексте такой длины. По умолчанию 300."
    },
    "calibration.min_accuracy": {
      "label": "Нужная точность",
      "tip": "Калибровка пройдена, если слабые шифры взломаны не хуже этой точности. По умолчанию 0,9."
    },
    "calibration.vigenere_period": {
      "label": "Период Виженера",
      "tip": "Период шифра Виженера в калибровке. По умолчанию 5."
    },
    "calibration.max_columnar_width": {
      "label": "Ширина перестановки, до",
      "tip": "Наибольшая ширина перестановки по столбцам в калибровке. По умолчанию 10."
    },
    "fitness.objectives": {
      "label": "Цели отбора",
      "tip": "Две цели (по умолчанию): стойкость ↑ и трудоёмкость ↓, отбор NSGA-II. Одна цель: стойкость − α·минуты/60 − β·ошибки. Три цели: ещё и длина ключа ↓."
    },
    "fitness.single.alpha": {
      "label": "α (одна цель): вес минут",
      "tip": "Насколько штрафовать трудоёмкость в режиме одной цели. По умолчанию 0,3."
    },
    "fitness.single.beta": {
      "label": "β (одна цель): вес ошибок",
      "tip": "Насколько штрафовать распространение ошибок в режиме одной цели. По умолчанию 0,2."
    },
    "fitness.attack_aggregate": {
      "label": "Сведение результатов атаки",
      "tip": "Как сводить точности одной атаки по всем прогонам кандидата: среднее (по умолчанию) или максимум («консервативно» — учитывается самый удачный взлом)."
    },
    "fitness.language_aggregate": {
      "label": "Сведение по языкам",
      "tip": "Стойкость шифра — минимум по языкам (по умолчанию: шифр стоек настолько, насколько на самом слабом языке) или среднее."
    },
    "fitness.w_att": {
      "label": "Вес атак",
      "tip": "Доля атак в стойкости (вместе с весом проверок нормируется к 1). По умолчанию 0,8."
    },
    "fitness.w_chk": {
      "label": "Вес проверок",
      "tip": "Доля проверок в стойкости. По умолчанию 0,2."
    },
    "fitness.kappa": {
      "label": "Штраф за неполноту (κ)",
      "tip": "Насколько снижать стойкость кандидата, на котором испытаны ещё не все типы атак. По умолчанию 0,1."
    },
    "cost.seconds_per_op": {
      "label": "Секунд на одну операцию",
      "tip": "Сколько секунд человек тратит на одну элементарную операцию: найти символ в таблице, сложить два символа, записать символ. По умолчанию 4, разумно 2–10."
    },
    "cost.reference_length": {
      "label": "Длина эталонного сообщения (букв)",
      "tip": "Трудоёмкость считается в минутах на сообщение такой длины. По умолчанию 200."
    },
    "cost.error_trials": {
      "label": "Опытов с ошибками",
      "tip": "Сколько раз моделировать одну ручную ошибку, чтобы оценить, какую часть текста она портит. По умолчанию 20."
    },
    "cost.lambda": {
      "label": "Вес ошибок в трудоёмкости (λ)",
      "tip": "T = T0 · (1 + λ·E): насколько распространение ошибок увеличивает трудоёмкость. По умолчанию 1."
    },
    "constraints.max_ops_per_letter": {
      "label": "Операций на букву, не больше",
      "tip": "Жёсткое ограничение: элементарных операций на одну букву открытого текста. По умолчанию 20."
    },
    "constraints.max_prep_ops": {
      "label": "Операций подготовки, не больше",
      "tip": "Сколько операций можно потратить на подготовку таблиц к одному сообщению. По умолчанию 400."
    },
    "constraints.max_length_growth": {
      "label": "Рост длины, не больше (раз)",
      "tip": "Во сколько раз шифртекст может быть длиннее открытого текста. По умолчанию 3."
    },
    "keys.max_material_chars": {
      "label": "Длина ключа, не больше (символов)",
      "tip": "Суммарная длина всего, что человек запоминает или записывает: ключевые слова, числа, затравки. По умолчанию 40."
    },
    "keys.min_keyspace_bits": {
      "label": "Пространство ключей, не меньше (бит)",
      "tip": "Сколько бит должно быть в пространстве ключей; 80 бит — это около 10²⁴ ключей. По умолчанию 80."
    },
    "keys.keyspace_mode": {
      "label": "Если ключей меньше",
      "tip": "Жёстко (по умолчанию): такой шифр считается нарушителем. Мягко: только штраф к оценке."
    },
    "keys.derive_subkeys": {
      "label": "Подключи из одной фразы",
      "tip": "Выводить несколько подключей из одной ключевой фразы, как в шифре VIC. По умолчанию выключено."
    },
    "ga.population": {
      "label": "Размер популяции",
      "tip": "Сколько шифров-кандидатов в каждом поколении. Должно делиться на 4 (этого требует отбор NSGA-II). «Быстро» 40, «Средне» 100, «Тщательно» 200."
    },
    "ga.generations": {
      "label": "Поколений",
      "tip": "Сколько шагов эволюции. Прогонов всего = популяция × поколения. «Быстро» 60, «Средне» 300, «Тщательно» 1000."
    },
    "ga.seed": {
      "label": "Seed (зерно случайности)",
      "tip": "Пусто (по умолчанию) — выбирается случайно и записывается в результаты. Одинаковые seed и настройки дают одинаковый прогон."
    },
    "ga.restarts": {
      "label": "Независимых перезапусков",
      "tip": "Сколько раз запустить эволюцию с разными seed; итоговые фронты объединяются. По умолчанию 1."
    },
    "ga.init_min_stages": {
      "label": "Начальная популяция: этапов от",
      "tip": "Наименьшая длина цепочки у случайных шифров первого поколения. По умолчанию 1."
    },
    "ga.init_max_stages": {
      "label": "Начальная популяция: этапов до",
      "tip": "Наибольшая длина цепочки у случайных шифров первого поколения. 0 — максимум для режима (по умолчанию)."
    },
    "ga.crossover_prob": {
      "label": "Вероятность скрещивания",
      "tip": "С какой вероятностью пара родителей скрещивается. По умолчанию 0,7, разумно 0,5–0,9."
    },
    "ga.crossover_type": {
      "label": "Тип скрещивания",
      "tip": "Одноточечное (по умолчанию): цепочки разрезаются в одной точке с совместимыми типами. Двухточечное: обмениваются средние участки. У одинаковых операций обмениваются параметры."
    },
    "ga.mutation_prob": {
      "label": "Вероятность мутации (на особь)",
      "tip": "С какой вероятностью особь мутирует. По умолчанию 0,3, разумно 0,1–0,6."
    },
    "ga.mutations_per_individual": {
      "label": "Мутаций за раз, не больше",
      "tip": "Сколько операторов мутации может примениться к особи за раз (случайно от 1 до этого числа). По умолчанию 1."
    },
    "ga.mutation_weights.change_param": {
      "label": "Вес мутации: изменить параметр",
      "tip": "Как часто выбирается этот оператор мутации (веса нормируются). По умолчанию 0,35."
    },
    "ga.mutation_weights.replace_stage": {
      "label": "Вес мутации: заменить этап",
      "tip": "Как часто выбирается этот оператор мутации (веса нормируются). По умолчанию 0,2."
    },
    "ga.mutation_weights.insert_stage": {
      "label": "Вес мутации: вставить этап",
      "tip": "Как часто выбирается этот оператор мутации (веса нормируются). По умолчанию 0,15."
    },
    "ga.mutation_weights.delete_stage": {
      "label": "Вес мутации: удалить этап",
      "tip": "Как часто выбирается этот оператор мутации (веса нормируются). По умолчанию 0,15."
    },
    "ga.mutation_weights.swap_stages": {
      "label": "Вес мутации: поменять соседние этапы",
      "tip": "Как часто выбирается этот оператор мутации (веса нормируются). По умолчанию 0,1."
    },
    "ga.mutation_weights.keyword_length": {
      "label": "Вес мутации: изменить длину ключевого слова",
      "tip": "Как часто выбирается этот оператор мутации (веса нормируются). По умолчанию 0,05."
    },
    "ga.adaptive_mutation": {
      "label": "Адаптивная мутация",
      "tip": "При застое вероятность мутации постепенно растёт (до предела ниже), а после улучшения возвращается к обычной. По умолчанию выключено."
    },
    "ga.adaptive_mutation_max": {
      "label": "Адаптивная мутация: предел",
      "tip": "До какой вероятности может вырасти мутация при застое. По умолчанию 0,6."
    },
    "ga.adaptive_after": {
      "label": "Адаптивная мутация: после поколений застоя",
      "tip": "Через сколько поколений без улучшения начинать повышать мутацию. По умолчанию 10."
    },
    "ga.selection": {
      "label": "Алгоритм отбора",
      "tip": "NSGA-II (по умолчанию, как в ТЗ), SPEA2 или NSGA-III. В режиме одной цели всегда используется турнир с элитой."
    },
    "ga.nsga3_divisions": {
      "label": "NSGA-III: делений опорных точек",
      "tip": "Сколько делений у сетки опорных точек NSGA-III. По умолчанию 12."
    },
    "ga.parent_selection": {
      "label": "Выбор родителей",
      "tip": "Турнир с учётом скученности (по умолчанию, как в ТЗ), обычный турнир или случайно."
    },
    "ga.tournament_size": {
      "label": "Размер турнира",
      "tip": "Сколько особей участвует в обычном турнире (и в режиме одной цели). По умолчанию 3."
    },
    "ga.elite_count": {
      "label": "Элита (одна цель)",
      "tip": "В режиме одной цели столько лучших особей переходят в следующее поколение без изменений. По умолчанию 2."
    },
    "ga.replacement": {
      "label": "Смена поколения",
      "tip": "(μ+λ) (по умолчанию): следующее поколение выбирается из родителей и потомков вместе. (μ,λ): только из потомков."
    },
    "ga.offspring_ratio": {
      "label": "Потомков на родителя (λ/μ)",
      "tip": "Сколько потомков рождается на одного родителя. По умолчанию 1."
    },
    "ga.immigrants_fraction": {
      "label": "Доля «иммигрантов»",
      "tip": "Какая доля популяции каждое поколение заменяется новыми случайными шифрами (против застоя). По умолчанию 0."
    },
    "ga.dedupe_population": {
      "label": "Убирать дубли из популяции",
      "tip": "Одинаковые шифры в популяции заменяются новыми. Результаты испытаний дублей и так накапливаются в кеше. По умолчанию выключено."
    },
    "ga.islands": {
      "label": "Островов",
      "tip": "Модель островов: популяция делится на независимые группы, которые изредка обмениваются лучшими особями. 1 — выключено (по умолчанию)."
    },
    "ga.migration_interval": {
      "label": "Миграция: каждые N поколений",
      "tip": "Как часто острова обмениваются особями. По умолчанию 10."
    },
    "ga.migration_size": {
      "label": "Миграция: особей",
      "tip": "Сколько лучших особей переселяется за раз. По умолчанию 2."
    },
    "ga.stagnation_generations": {
      "label": "Остановка по застою (поколений)",
      "tip": "Остановить, если гиперобъём фронта не растёт столько поколений подряд. 0 — не останавливать по застою. По умолчанию 30."
    },
    "ga.stagnation_epsilon": {
      "label": "Минимальный рост гиперобъёма",
      "tip": "Рост меньше этого числа не считается улучшением. По умолчанию 0."
    },
    "ga.max_hours": {
      "label": "Остановка по времени (часов)",
      "tip": "Остановить прогон через столько часов. 0 — без ограничения (по умолчанию)."
    },
    "perf.processes": {
      "label": "Процессов",
      "tip": "Сколько ядер процессора занять расчётами. 0 — все, кроме одного (по умолчанию)."
    },
    "perf.checkpoint_every": {
      "label": "Сохранять прогресс каждые N поколений",
      "tip": "Как часто сохранять прогон, чтобы его можно было продолжить. По умолчанию 5."
    },
    "perf.auto_speed_calibration": {
      "label": "Калибровать скорость перед прогоном",
      "tip": "Перед прогоном измерить, сколько атак в секунду делает компьютер, и показать оценку времени. По умолчанию включено."
    },
    "text.ru_keep_yo": {
      "label": "Сохранять Ё",
      "tip": "Выключено (по умолчанию): Ё заменяется на Е, в русском алфавите 32 буквы. Включено: 33 буквы."
    },
    "text.ru_hard_to_soft": {
      "label": "Ъ → Ь",
      "tip": "Заменять твёрдый знак мягким (в алфавите станет на букву меньше). По умолчанию выключено."
    },
    "text.space_as_symbol": {
      "label": "Пробел как символ",
      "tip": "Пробел шифруется отдельным символом (как «+» в образце стиля) и добавляется в алфавит. По умолчанию пробелы удаляются."
    },
    "text.digits": {
      "label": "Цифры",
      "tip": "Удалять (по умолчанию) или оставлять отдельными символами — только для операций, которые это поддерживают."
    },
    "corpus.min_letters": {
      "label": "Минимум букв в корпусе",
      "tip": "Если после очистки букв меньше, программа предупредит. По умолчанию 2 млн."
    },
    "corpus.recommended_letters": {
      "label": "Рекомендуемый размер корпуса (букв)",
      "tip": "Сколько букв желательно иметь на каждый язык. По умолчанию 10 млн."
    },
    "corpus.heldout_fraction": {
      "label": "Отложенная часть",
      "tip": "Какая доля каждого корпуса откладывается для тестовых текстов и никогда не используется для статистики. По умолчанию 0,1 (10%)."
    },
    "corpus.sources": {
      "label": "Источники для скачивания корпусов",
      "tip": "Список источников: адрес (только https), язык, лицензия. Скачивание — только по явному нажатию кнопки."
    },
    "lm.attack_ngram": {
      "label": "Длина n-грамм для атак",
      "tip": "Атаки оценивают расшифровки по n-граммам такой длины. По умолчанию 4. 5 точнее, но таблица для русского займёт около 130 МБ."
    },
    "lm.smoothing_k": {
      "label": "Сглаживание add-k",
      "tip": "Сколько прибавлять к каждому счётчику n-грамм, чтобы у невстреченных была ненулевая вероятность. По умолчанию 0,5."
    },
    "report.language": {
      "label": "Язык описания",
      "tip": "На каком языке писать описание шифра (.txt и .pdf). По умолчанию русский."
    },
    "report.examples_other_languages": {
      "label": "Примеры на других языках",
      "tip": "Добавлять примеры 2 и 3 на двух других языках. Если выключено — только на языке описания. По умолчанию включено."
    },
    "report.line_width": {
      "label": "Ширина строки",
      "tip": "Наибольшая длина строки описания в символах. По умолчанию 78."
    },
    "report.example_indent": {
      "label": "Отступ примеров",
      "tip": "Сколько пробелов отступа у блоков примеров. По умолчанию 4."
    },
    "report.time_lengths": {
      "label": "Длины для оценки времени",
      "tip": "Для каких длин сообщения указывать примерное время шифрования вручную. По умолчанию 100, 200 и 500 букв."
    }
  },
  "choices": {
    "run.mode": {
      "A": "A — Классика",
      "B": "B — Изобретение"
    },
    "run.languages": {
      "en": "Английский",
      "ru": "Русский",
      "he": "Иврит"
    },
    "run.budget_mode": {
      "runs": "Число прогонов",
      "attacks": "Бюджет атак"
    },
    "attacks.T1.role": {
      "training": "Обучающая",
      "reserve": "Резервная"
    },
    "attacks.T2.role": {
      "training": "Обучающая",
      "reserve": "Резервная"
    },
    "attacks.T3.role": {
      "training": "Обучающая",
      "reserve": "Резервная"
    },
    "attacks.T4.role": {
      "training": "Обучающая",
      "reserve": "Резервная"
    },
    "attacks.T5.role": {
      "training": "Обучающая",
      "reserve": "Резервная"
    },
    "attacks.T6.role": {
      "training": "Обучающая",
      "reserve": "Резервная"
    },
    "attacks.T7.role": {
      "training": "Обучающая",
      "reserve": "Резервная"
    },
    "attacks.reserve_boost.attacks": {
      "T1": "T1 Простая замена",
      "T2": "T2 Универсальный отжиг",
      "T3": "T3 Послойная атака",
      "T4": "T4 Известный кусок текста",
      "T5": "T5 Несколько сообщений",
      "T6": "T6 Периодическая атака",
      "T7": "T7 Полный перебор"
    },
    "fitness.objectives": {
      "two": "Две: стойкость и трудоёмкость",
      "one": "Одна: общая оценка",
      "three": "Три: ещё и длина ключа"
    },
    "fitness.attack_aggregate": {
      "mean": "Среднее",
      "max": "Максимум (консервативно)"
    },
    "fitness.language_aggregate": {
      "min": "Минимум",
      "mean": "Среднее"
    },
    "keys.keyspace_mode": {
      "hard": "Жёсткое ограничение",
      "soft": "Мягкий штраф"
    },
    "ga.crossover_type": {
      "one_point": "Одноточечное",
      "two_point": "Двухточечное"
    },
    "ga.selection": {
      "nsga2": "NSGA-II",
      "spea2": "SPEA2",
      "nsga3": "NSGA-III"
    },
    "ga.parent_selection": {
      "tournament_dcd": "Турнир с учётом скученности",
      "tournament": "Обычный турнир",
      "random": "Случайно"
    },
    "ga.replacement": {
      "mu_plus_lambda": "(μ+λ) — родители и потомки",
      "mu_comma_lambda": "(μ,λ) — только потомки"
    },
    "text.digits": {
      "remove": "Удалять",
      "keep": "Оставлять"
    },
    "report.language": {
      "ru": "Русский",
      "en": "English",
      "he": "עברית"
    }
  },
  "validation": {
    "unknown_key": "Неизвестная настройка «{key}»",
    "bool": "«{label}»: нужно «да» или «нет»",
    "int": "«{label}»: нужно целое число от {min} до {max}",
    "multiple_of": "«{label}»: число должно делиться на {step}",
    "float": "«{label}»: нужно число от {min} до {max}",
    "choice": "«{label}»: недопустимый вариант «{value}»",
    "multichoice": "«{label}»: нужен список без повторов из допустимых вариантов",
    "min_items": "«{label}»: выберите хотя бы {count}",
    "max_items": "«{label}»: не больше {count} значений",
    "int_list": "«{label}»: нужен список целых чисел от {min} до {max}",
    "increasing": "«{label}»: числа должны идти по возрастанию",
    "optional_int": "«{label}»: оставьте пустым или введите целое число от {min} до {max}",
    "optional_int_list": "«{label}»: оставьте пустым или введите {length} целых числа от {min} до {max}",
    "string": "«{label}»: нужен текст длиной от {min} до {max} символов",
    "source_list": "«{label}»: каждый источник — адрес https://, язык (en, ru или he), лицензия и название",
    "settings_unreadable": "Файл настроек {path} повреждён и не прочитан. Он сохранён как {backup}; используются значения по умолчанию.",
    "settings_skipped": "Настройка «{key}» из {path} пропущена: {reason}",
    "profile_missing": "Профиль «{name}» не найден",
    "profile_invalid": "Профиль «{name}» содержит ошибки: {reason}",
    "profile_name": "Имя профиля: от 1 до 64 символов, без символов / \\ : * ? \" < > |",
    "profile_builtin": "Имя «{name}» занято готовым профилем"
  }
}
""",
    'report/templates/en/.gitkeep': r"""""",
    'report/templates/he/.gitkeep': r"""""",
    'report/templates/ru/.gitkeep': r"""""",
}

_BINARY_RESOURCES = {
    'gui/icon.png': (
        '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'
        'uGOu4P8HR6LSiZRmHk0AAAAASUVORK5CYII='
    ),
}


def resource_bytes(relative: str) -> bytes:
    if relative in _TEXT_RESOURCES:
        return _TEXT_RESOURCES[relative].encode("utf-8")
    if relative in _BINARY_RESOURCES:
        return base64.b64decode(_BINARY_RESOURCES[relative])
    raise FileNotFoundError(f"Нет встроенного файла программы: {relative}")


def resource_text(relative: str) -> str:
    return resource_bytes(relative).decode("utf-8")


def resource_json(relative: str):
    return json.loads(resource_text(relative))


def resource_exists(relative: str) -> bool:
    return relative in _TEXT_RESOURCES or relative in _BINARY_RESOURCES


# ============================================================================
# app/i18n/__init__.py — Строки интерфейса (app/i18n/ru.json).
# ============================================================================

log = logging.getLogger(__name__)


@lru_cache(maxsize=None)
def strings(lang: str = "ru") -> dict:
    return resource_json(f"i18n/{lang}.json")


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


# ============================================================================
# app/config/loader.py — Загрузка, проверка и сохранение настроек.
# ============================================================================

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
        return cls(resource_json("config/schema.json"))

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
        defaults = flatten(resource_json("config/defaults.json"))
        cls.check_defaults(schema, defaults)
        settings = cls(schema, defaults, Path(user_dir) if user_dir else USER_CONFIG_DIR)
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
            data = resource_json(f"config/profiles/{name}.json")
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
            data = (resource_json(f"config/profiles/{name}.json") if builtin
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


# ============================================================================
# app/gui/placeholder.py — Заглушка вкладки: что на ней появится и на каком этапе.
# ============================================================================

class PlaceholderTab(QWidget):
    """Базовый класс вкладок, которые ещё не сделаны. key — имя вкладки в ru.json."""

    key = ""

    def __init__(self, settings: Settings, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)

        title = QLabel(t("tabs", self.key))
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.4)
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)

        about = QLabel(t("placeholder", "title") + "\n" + t("tab_info", self.key, "text"))
        about.setWordWrap(True)
        about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(about)

        basic = len(settings.schema.keys_for(self.key, show_advanced=False))
        total = len(settings.schema.keys_for(self.key))
        if total:
            layout.addWidget(QLabel(t("placeholder", "settings_count",
                                      basic=basic, advanced=total - basic)))

        stage = lookup("tab_info", self.key, "stage", default="?")
        note = QLabel(t("placeholder", "stage", stage=stage))
        note.setWordWrap(True)
        note.setEnabled(False)   # приглушённый цвет
        layout.addWidget(note)
        layout.addStretch(1)


# ============================================================================
# app/gui/tab_attacks.py — Вкладка «Атаки и проверки» (SPEC.md, раздел 19, п. 3). Пока заглушка.
# ============================================================================

class AttacksTab(PlaceholderTab):
    key = "attacks"


# ============================================================================
# app/gui/tab_corpora.py — Вкладка «Корпуса» (SPEC.md, раздел 19, п. 6). Пока заглушка.
# ============================================================================

class CorporaTab(PlaceholderTab):
    key = "corpora"


# ============================================================================
# app/gui/tab_genetics.py — Вкладка «Генетика» (SPEC.md, раздел 19, п. 5). Пока заглушка.
# ============================================================================

class GeneticsTab(PlaceholderTab):
    key = "genetics"


# ============================================================================
# app/gui/tab_help.py — Вкладка «Справка» (SPEC.md, раздел 19, п. 10). Пока заглушка.
# ============================================================================

class HelpTab(PlaceholderTab):
    key = "help"


# ============================================================================
# app/gui/tab_methods.py — Вкладка «Методы» (SPEC.md, раздел 19, п. 2). Пока заглушка.
# ============================================================================

class MethodsTab(PlaceholderTab):
    key = "methods"


# ============================================================================
# app/gui/tab_results.py — Вкладка «Результаты» (SPEC.md, раздел 19, п. 8). Пока заглушка.
# ============================================================================

class ResultsTab(PlaceholderTab):
    key = "results"


# ============================================================================
# app/gui/tab_run.py — Вкладка «Прогон» (SPEC.md, раздел 19, п. 7). Пока заглушка.
# ============================================================================

class RunTab(PlaceholderTab):
    key = "run"


# ============================================================================
# app/gui/tab_scoring.py — Вкладка «Оценка» (SPEC.md, раздел 19, п. 4). Пока заглушка.
# ============================================================================

class ScoringTab(PlaceholderTab):
    key = "scoring"


# ============================================================================
# app/gui/tab_start.py — Вкладка «Старт» (SPEC.md, раздел 19, п. 1). Пока заглушка.
# ============================================================================

class StartTab(PlaceholderTab):
    key = "start"


# ============================================================================
# app/gui/tab_try.py — Вкладка «Испытать шифр» (SPEC.md, раздел 19, п. 9). Пока заглушка.
# ============================================================================

class TryTab(PlaceholderTab):
    key = "try"


# ============================================================================
# app/gui/main_window.py — Главное окно: десять вкладок в порядке раздела 19.
# ============================================================================

TAB_CLASSES = (StartTab, MethodsTab, AttacksTab, ScoringTab, GeneticsTab, CorporaTab,
               RunTab, ResultsTab, TryTab, HelpTab)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle(t("app", "window_title", version=__version__))
        self.resize(1100, 720)

        self.tabs = QTabWidget()
        for cls in TAB_CLASSES:
            self.tabs.addTab(cls(settings), t("tabs", cls.key))
        self.setCentralWidget(self.tabs)

        profile = settings["run.profile"]
        title = lookup("profiles", profile, default=profile)
        message = t("app", "ready", profile=title)
        if settings.warnings:
            message += " " + t("app", "settings_warnings")
        self.statusBar().showMessage(message)


# ============================================================================
# app/main.py — Точка входа программы. Обычно её запускает start.py командой python -m app.main.
# ============================================================================

log = logging.getLogger("cipherforge")
_crash_log = None   # файл для faulthandler должен оставаться открытым


def setup_logging() -> None:
    """Журнал в logs/app.log и в консоль; аварийные падения — в logs/crash.log."""
    global _crash_log
    ensure_runtime_dirs()
    handlers: list[logging.Handler] = [logging.FileHandler(LOGS_DIR / "app.log", encoding="utf-8")]
    if sys.stderr is not None:   # у pythonw.exe (Windows-версия без консоли) stderr нет
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers)
    if _crash_log is None:
        _crash_log = open(LOGS_DIR / "crash.log", "a", encoding="utf-8")
        faulthandler.enable(_crash_log)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="cipherforge", description=f"{APP_NAME} {__version__}")
    parser.add_argument("--quit-after", type=int, metavar="МС",
                        help="закрыть окно через столько миллисекунд (для автоматических проверок)")
    return parser.parse_args(argv)


def set_windows_app_id() -> None:
    """Своя группа на панели задач Windows (иначе окно сгруппируется как «Python»)."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CipherForge.App")
        except (AttributeError, OSError):
            pass


def install_excepthook() -> None:
    """Ошибка в обработчике окна не роняет программу: пишется в журнал и показывается."""
    def hook(exc_type, exc, tb):
        log.error("Необработанная ошибка:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
        try:
            from PyQt6.QtWidgets import QApplication, QMessageBox
            if QApplication.instance() is not None:
                QMessageBox.critical(None, APP_NAME, f"Непредвиденная ошибка:\n{exc}\n\n"
                                                     f"Подробности в logs/app.log")
        except Exception:   # окно ошибки не должно порождать новую ошибку
            pass
    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    setup_logging()
    log.info("Запуск %s %s, Python %s", APP_NAME, __version__, sys.version.split()[0])
    try:
        from PyQt6.QtCore import QTimer
        from PyQt6.QtGui import QIcon, QPixmap
        from PyQt6.QtWidgets import QApplication
    except ImportError as exc:
        log.error("Не удалось загрузить PyQt6: %s", exc)
        return 3

    pass  # импорт из пакета app не нужен в одном файле
    pass  # импорт из пакета app не нужен в одном файле

    settings = Settings.load()
    set_windows_app_id()
    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    icon = QPixmap()
    icon.loadFromData(resource_bytes("gui/icon.png"))
    app.setWindowIcon(QIcon(icon))
    if settings["ui.font_size"]:
        font = app.font()
        font.setPointSize(settings["ui.font_size"])
        app.setFont(font)
    install_excepthook()

    window = MainWindow(settings)
    window.show()
    if args.quit_after:
        QTimer.singleShot(args.quit_after, app.quit)
    code = app.exec()
    log.info("Окно закрыто, код %s", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
