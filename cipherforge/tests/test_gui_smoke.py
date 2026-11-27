"""Окно: десять вкладок, запуск и закрытие без ошибок (тест 10 из раздела 22)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

from app.config.loader import Settings  # noqa: E402
from app.gui.main_window import MainWindow  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SPEC_TABS = ["Старт", "Методы", "Атаки и проверки", "Оценка", "Генетика", "Корпуса",
             "Прогон", "Результаты", "Испытать шифр", "Справка"]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, tmp_path):
    win = MainWindow(Settings.load(user_file=tmp_path / "settings.json"))
    win.show()
    qapp.processEvents()
    yield win
    win.close()


def test_ten_tabs_in_spec_order(window):
    assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == SPEC_TABS


def test_every_tab_has_real_text(window):
    for i in range(window.tabs.count()):
        texts = [label.text() for label in window.tabs.widget(i).findChildren(QLabel)]
        assert texts and all("⟨" not in text for text in texts), SPEC_TABS[i]


def test_window_title_has_name_and_version(window):
    from app import __version__
    assert "ШифроКузня" in window.windowTitle() and __version__ in window.windowTitle()


def test_app_starts_and_quits_cleanly():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    proc = subprocess.run([sys.executable, "-m", "app.main", "--quit-after", "500"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert "Traceback" not in proc.stderr
