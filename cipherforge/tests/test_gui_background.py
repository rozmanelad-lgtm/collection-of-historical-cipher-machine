"""Расчёты в отдельном процессе и панели проверки атаками (вкладки «Старт» и «Испытать шифр»)."""

import time

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from app.config.loader import Settings  # noqa: E402
from app.gui.background import ProcessTask  # noqa: E402
from app.gui.main_window import MainWindow  # noqa: E402


def tiny_job(a, b, progress=None):
    progress(1, 2, "половина")
    return {"sum": a + b}


def failing_job(progress=None):
    raise ValueError("так задумано")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def wait_for(qapp, condition, seconds=180.0):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.02)
    return condition()


def test_process_task_reports_progress_and_result(qapp):
    events, results = [], []
    task = ProcessTask(tiny_job, (2, 3))
    task.progress.connect(lambda *args: events.append(args))
    task.finished.connect(results.append)
    task.start()
    assert wait_for(qapp, lambda: results)
    assert results == [{"sum": 5}] and events == [(1, 2, "половина")]


def test_process_task_reports_errors(qapp):
    errors = []
    task = ProcessTask(failing_job)
    task.failed.connect(errors.append)
    task.start()
    assert wait_for(qapp, lambda: errors)
    assert "так задумано" in errors[0]


def test_calibration_and_speed_tables(qapp, tmp_path, monkeypatch):
    from app import paths
    monkeypatch.setattr(paths, "RESULTS_DIR", tmp_path / "results")    # не трогать настоящую папку
    window = MainWindow(Settings.load(user_dir=tmp_path))
    panel = window.pages[0].calibration
    attack = {"attack": "T2", "lang": "en", "applicable": True, "accuracy": 1.0, "seconds": 0.1,
              "note": "", "extra": {}}
    skipped = {"attack": "T7", "lang": "en", "applicable": False, "accuracy": 0.0, "seconds": 0.0,
               "note": "ключей больше 2^22", "extra": {}}
    report = {"passed": True, "languages": ["en"], "text_length": 300, "min_accuracy": 0.9,
              "control_tolerance": 0.1, "attacks": ["T2", "T7"], "seconds": 3.0,
              "rows": [{"lang": "en", "cipher": "simple", "title": "Простая замена", "best_attack": "T2",
                        "accuracy": 1.0, "passed": True, "attacks": [attack, skipped]}],
              "control": [{"lang": "en", "baseline": 0.065, "accuracy": 0.05, "attack": "T2", "passed": True,
                           "attacks": [dict(attack, accuracy=0.05)]}]}
    panel.show_calibration(report)
    assert (tmp_path / "results" / "calibration_last.json").exists()
    assert panel.table.rowCount() == 2 and panel.table.columnCount() == 6
    assert panel.table.item(0, 3).text() == "—" and "пройдена" in panel.status.text()
    panel.show_speed({"seconds_per_attack": 0.06, "ms_per_10k_iterations": 30.0, "attacks_per_second": 50.0,
                      "workers": 3, "estimated_attacks": 310500, "estimated_hours": 1.7, "languages": ["en"]})
    assert "310 500" in panel.speed.text() and "1,7 ч" in panel.speed.text()
    window.close()


def test_try_tab_attacks_a_weak_cipher_in_another_process(qapp, tmp_path):
    window = MainWindow(Settings.load(user_dir=tmp_path))
    tab = window.pages[8]
    tab.language.setCurrentIndex(0)                      # английский
    tab.chain.setText("A12(3)")                          # зигзаг: ломается сразу
    tab.rebuild()
    panel = tab.attacks
    panel.length.setValue(200)
    panel.start()
    assert panel.task is not None
    assert wait_for(qapp, lambda: panel.task is None, 300)
    assert "взломан" in panel.status.text(), panel.status.text()
    assert panel.table.rowCount() == 6                   # обучающие атаки по умолчанию
    assert "C1" in panel.checks.text()
    window.close()
