"""Пути программы. Всё считается от папки программы — никаких жёстко прописанных путей."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
CONFIG_DIR = APP_DIR / "config"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
I18N_DIR = APP_DIR / "i18n"
CORPUS_DIR = ROOT / "corpus"
CACHE_DIR = ROOT / "cache"
LOGS_DIR = ROOT / "logs"
RESULTS_DIR = ROOT / "results"
DOCS_DIR = ROOT / "docs"
LANGUAGES = ("en", "ru", "he")


def ensure_runtime_dirs() -> None:
    """Создаёт папки, которые программа заполняет во время работы."""
    for folder in (CACHE_DIR, LOGS_DIR, RESULTS_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    for lang in LANGUAGES:
        (CORPUS_DIR / lang).mkdir(parents=True, exist_ok=True)
