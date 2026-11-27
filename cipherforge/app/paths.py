"""Пути программы. Всё считается от папки программы — никаких жёстко прописанных путей.

Файлы бывают двух видов:
  * файлы программы (только чтение): app/config/defaults.json, schema.json,
    готовые профили, app/i18n/ru.json, значок — читаются через app/resources.py;
  * файлы пользователя (запись): settings.json, свои профили, журналы, кеш,
    результаты, корпуса — лежат в ROOT.
"""

import os
import sys
from pathlib import Path

SINGLE_FILE = False                            # True в однофайловой сборке (packaging/build_single_file.py)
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


def configure_numba_cache() -> None:
    """Кеш скомпилированного numba-кода — в cache/numba рядом с программой.

    Важно для .exe: исходный файл там лежит во временной папке. Переменная
    окружения передаётся и процессам-исполнителям."""
    folder = str(CACHE_DIR / "numba")
    os.environ.setdefault("NUMBA_CACHE_DIR", folder)
    numba = sys.modules.get("numba")
    if numba is not None:                 # numba уже загружена (однофайловая версия)
        numba.config.CACHE_DIR = os.environ["NUMBA_CACHE_DIR"]


def ensure_runtime_dirs() -> None:
    """Создаёт папки, которые программа заполняет во время работы."""
    for folder in (CACHE_DIR, LOGS_DIR, RESULTS_DIR, USER_CONFIG_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    for lang in LANGUAGES:
        (CORPUS_DIR / lang).mkdir(parents=True, exist_ok=True)
