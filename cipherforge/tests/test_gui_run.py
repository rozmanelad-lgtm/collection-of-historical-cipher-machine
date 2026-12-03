"""Вкладки «Прогон» и «Результаты» и запуск прогона из окна (в отдельном процессе)."""

import os
import time

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication, QDialog  # noqa: E402

from app.config.loader import Settings  # noqa: E402
from app.evolve.engine import Engine, new_run_dir  # noqa: E402
from app.gui.main_window import MainWindow  # noqa: E402
from app.gui.tab_results import ResultsTab  # noqa: E402
from app.gui.tab_run import RunTab  # noqa: E402

SMALL = {"run.languages": ["en"], "ga.population": 8, "ga.generations": 2, "ga.seed": 3, "perf.processes": 1,
         "ladder.l1.attacks_per_run": 1, "ladder.l2.extra_attacks": 1, "ladder.l2.sa_iterations": 2000,
         "ladder.l2.sa_restarts": 1, "ladder.l3.max_finalists": 2, "ladder.l3.text_lengths": [150],
         "ladder.l3.repeats": 1, "ladder.l3.sa_iterations": 2000, "ladder.l3.sa_restarts": 1,
         "ladder.l3.per_language_finalists": 1, "attacks.reserve_boost.enabled": False,
         "perf.auto_speed_calibration": False}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def finished_run(tmp_path_factory):
    folder = tmp_path_factory.mktemp("run")
    settings = Settings.load(folder / "config")
    settings.update({**SMALL, "ladder.l1.sa_iterations": 1500, "ladder.l1.sa_restarts": 1,
                     "run.languages": ["en", "ru"]})
    run_dir = new_run_dir(folder / "results", "A")
    Engine(settings, run_dir, str(settings.user_dir), processes=0).run()
    return run_dir


def wait_for(qapp, condition, seconds):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.05)
    return condition()


def test_results_tab_shows_run_and_best_per_language(qapp, tmp_path, finished_run, monkeypatch):
    window = MainWindow(Settings.load(tmp_path / "config"))
    tab = window.page(ResultsTab)
    assert tab.load_run(finished_run)
    assert tab.table.rowCount() >= 5                      # финалисты, эталоны, лучшие для языков
    assert tab.view.count() == 3                          # все языки, английский, русский
    tab.view.setCurrentIndex(2)
    assert "русский" in tab.best.text() and "не доказательство стойкости" in tab.best.text()
    monkeypatch.setattr(QDialog, "exec", lambda self: 0)
    tab.table.selectRow(0)
    tab.show_description()                                # описание строится без ошибок
    window.close()


def test_run_tab_shows_progress_and_charts(qapp, tmp_path):
    window = MainWindow(Settings.load(tmp_path / "config"))
    tab = window.page(RunTab)
    tab.on_message("progress", {"level": 1, "done": 3, "total": 10, "generation": 2, "generations": 5,
                                "restart": 1, "restarts": 1, "runs": 40, "attacks": 120, "speed": 12.5,
                                "elapsed": 75.0, "eta": 300.0, "phase": "search"})
    assert tab.values["generation"].text() == "2 / 5" and "атак/с" in tab.values["speed"].text()
    tab.on_message("generation", {"best_strength": 0.91, "hypervolume": 120.0, "feasible": 7, "population": 8,
                                  "front": [{"strength": 0.9, "minutes": 100.0, "front": True, "name": "X"},
                                            {"strength": 0.5, "minutes": 150.0, "front": False, "name": "Y"}],
                                  "best_history": [(0, 0.5), (1, 0.8), (2, 0.91)]})
    assert tab.values["best"].text() == "0,910" and tab.charts.canvas is not None
    tab.on_message("log", "строка журнала")
    assert "строка журнала" in tab.log.toPlainText()
    window.close()


def test_run_from_window_finishes_and_opens_results(qapp, tmp_path, monkeypatch):
    from app import paths
    monkeypatch.setattr(paths, "RESULTS_DIR", tmp_path / "results")
    settings = Settings.load(tmp_path / "config")
    settings.update(SMALL)
    window = MainWindow(settings)
    runs = window.runs
    kinds = []
    runs.message.connect(lambda kind, payload: kinds.append(kind))
    run_dir = runs.start_new()
    assert runs.state == "running"
    assert wait_for(qapp, lambda: not runs.active(), 600), kinds
    assert "finished" in kinds, kinds
    assert os.path.exists(os.path.join(run_dir, "pareto.json"))
    assert os.path.exists(os.path.join(run_dir, "calibration.json"))
    assert any(name.endswith(".pdf") for name in os.listdir(os.path.join(run_dir, "reports")))
    results = window.page(ResultsTab)
    assert results.run_dir == run_dir and results.table.rowCount() > 0
    window.close()
