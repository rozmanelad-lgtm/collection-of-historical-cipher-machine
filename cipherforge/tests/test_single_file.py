"""Однофайловая сборка: склеивается, проверяется и запускается."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging"))

import build_single_file  # noqa: E402


from app import __version__  # noqa: E402

DIST = ROOT / "dist"


@pytest.fixture(scope="module")
def single_file(tmp_path_factory):
    folder = tmp_path_factory.mktemp("single")
    return build_single_file.build(folder / build_single_file.file_name(__version__))


def test_single_file_is_self_contained(single_file):
    text = single_file.read_text(encoding="utf-8")
    assert "from app" not in text and "import app" not in text
    assert "SINGLE_FILE = True" in text
    for resource in ("config/defaults.json", "config/schema.json", "config/profiles/fast.json",
                     "i18n/ru.json", "gui/icon.png"):
        assert repr(resource) in text, resource


def test_single_file_works_as_module(single_file, tmp_path):
    spec = importlib.util.spec_from_file_location("cipherforge_single", single_file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module          # как у обычного импорта (нужно dataclasses)
    spec.loader.exec_module(module)
    assert module.ROOT == single_file.parent
    assert module.USER_CONFIG_DIR == single_file.parent / "config"
    settings = module.Settings.load(user_dir=tmp_path)
    settings.apply_profile("fast")
    assert settings["ga.population"] == 40
    assert module.estimate_attacks(settings, ["en", "ru", "he"]) == 18270
    assert module.resource_bytes("gui/icon.png").startswith(b"\x89PNG")
    assert len(module.TAB_CLASSES) == 10


def test_single_file_starts_and_creates_user_folders_next_to_itself(single_file):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", CIPHERFORGE_CHILD="1")   # без установщика
    proc = subprocess.run([sys.executable, str(single_file), "--quit-after", "500"],
                          cwd=single_file.parent, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    for folder in ("config", "logs", "cache", "results", "corpus/ru"):
        assert (single_file.parent / folder).is_dir(), folder
    assert "Окно закрыто" in (single_file.parent / "logs" / "app.log").read_text(encoding="utf-8")


def test_name_collisions_are_caught(tmp_path, monkeypatch):
    """Если два модуля определят одно имя, склейка должна остановиться, а не затереть его."""
    a = build_single_file.Module.__new__(build_single_file.Module)
    b = build_single_file.Module.__new__(build_single_file.Module)
    import ast
    for module, name in ((a, "app.one"), (b, "app.two")):
        module.name, module.tree = name, ast.parse("def helper():\n    return 1\n")
    with pytest.raises(build_single_file.BuildError):
        build_single_file.check_collisions([a, b])


def test_each_build_has_its_own_name():
    """В dist лежит ровно одна сборка, и её имя — с текущим номером версии."""
    builds = sorted(path.name for path in DIST.glob("cipherforge*.py"))
    assert builds == [build_single_file.file_name(__version__)]
    assert f"(CipherForge) {__version__}" in (DIST / builds[0]).read_text(encoding="utf-8")[:300]


def test_single_file_contains_installer_and_library_list(single_file):
    text = single_file.read_text(encoding="utf-8")
    module = {}
    header = text[:text.index("if __name__ == \"__main__\" and not getattr(sys, \"frozen\"")]
    exec(compile(header, "header", "exec"), module)       # только шапка: установщик не запускается
    assert module["_START_SOURCE"] == (ROOT / "start.py").read_text(encoding="utf-8")
    assert module["_REQUIREMENTS"] == (ROOT / "requirements.txt").read_text(encoding="utf-8")
    needed = module["_NEEDED_MODULES"]
    assert needed[0] == "PyQt6.QtWidgets" and {"numba", "numpy", "deap"} <= set(needed)
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    for name in needed:                                      # каждую проверяемую библиотеку ставит установщик
        assert name.split(".")[0].lower() in requirements, name


def test_first_start_without_internet_explains_and_does_not_vanish(single_file, tmp_path):
    """Двойной щелчок без интернета: окружение создаётся, установка не удаётся — понятное
    сообщение и код 1, а не молча закрытое окно."""
    copy = tmp_path / single_file.name
    copy.write_text(single_file.read_text(encoding="utf-8"), encoding="utf-8")
    env = dict(os.environ, PIP_INDEX_URL="https://pypi.nonexistent.invalid/simple",
               PIP_RETRIES="0", PIP_TIMEOUT="3", QT_QPA_PLATFORM="offscreen")
    env.pop("CIPHERFORGE_CHILD", None)
    proc = subprocess.run([sys.executable, str(copy)], cwd=tmp_path, env=env, capture_output=True,
                          text=True, timeout=600, stdin=subprocess.DEVNULL)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "Запустить программу не получилось" in proc.stdout
    assert "Ставлю библиотеки" in proc.stdout and "install.log" in proc.stdout
    assert (tmp_path / ".venv").is_dir()
    assert (tmp_path / "cache" / "requirements.txt").read_text(encoding="utf-8") == \
        (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert (tmp_path / "logs" / "install.log").is_file()
