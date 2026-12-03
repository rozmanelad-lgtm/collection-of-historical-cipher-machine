"""Панели проверки атаками: калибровка оценщика и скорости (вкладка «Старт»)
и атаки на один шифр (вкладка «Испытать шифр»). Расчёт — в отдельном процессе."""

from __future__ import annotations

import json
import logging
import secrets
import time

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QHeaderView,
                             QProgressBar, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

from app import paths
from app.attacks.jobs import calibration_job, cipher_attack_job, speed_job
from app.core.alphabets import LANGUAGE_NAMES
from app.gui.background import ProcessTask
from app.gui.tab_base import note_label

log = logging.getLogger("cipherforge")

GOOD = QColor(200, 235, 200)
BAD = QColor(245, 205, 200)
ATTACK_TITLES = {"T1": "простая замена", "T2": "универсальный отжиг", "T3": "послойная",
                 "T4": "известный кусок текста", "T5": "несколько сообщений", "T6": "периодическая",
                 "T7": "полный перебор"}


def number(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def duration(hours: float) -> str:
    if hours < 1:
        return f"около {max(1, round(hours * 60))} мин"
    if hours < 48:
        return f"около {number(hours, 1)} ч"
    return f"около {number(hours / 24, 1)} сут"


def cell(text: str, color: QColor | None = None, tip: str = "") -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    if color is not None:
        item.setBackground(color)
    if tip:
        item.setToolTip(tip)
    return item


def attack_cell(result: dict, good) -> QTableWidgetItem:
    """Точность атаки; «—» — неприменима (с причиной в подсказке)."""
    if not result["applicable"]:
        return cell("—", None, f"Неприменима: {result['note']}")
    tip = f"{result['attack']} ({ATTACK_TITLES.get(result['attack'], '')}): точность " \
          f"{number(result['accuracy'])}, {number(result['seconds'])} с"
    return cell(number(result["accuracy"]), GOOD if good(result["accuracy"]) else BAD, tip)


def fresh_seed() -> int:
    return secrets.randbelow(2**31 - 1)


class TaskPanel(QWidget):
    """Общее: запуск задачи в процессе, полоса хода, остановка, строка состояния."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.task: ProcessTask | None = None
        self.started = 0.0
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.stop_button = QPushButton("Остановить")
        self.stop_button.setVisible(False)
        self.stop_button.clicked.connect(self.stop)
        self.status = note_label("")

    def run(self, job, args: tuple, on_done, title: str) -> None:
        if self.task is not None:
            return
        self.task = ProcessTask(job, args, self)
        self.task.progress.connect(self.on_progress)
        self.task.finished.connect(lambda result: self.finish(on_done, result))
        self.task.failed.connect(self.on_failed)
        self.started = time.monotonic()
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.stop_button.setVisible(True)
        self.status.setText(f"{title}: запуск отдельного процесса…")
        self.set_busy(True)
        self.task.start()

    def on_progress(self, done: int, total: int, text: str) -> None:
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self.status.setText(f"{text} ({done} из {total}, {time.monotonic() - self.started:.0f} с)")

    def finish(self, on_done, result) -> None:
        self.task = None
        self.idle()
        on_done(result)

    def on_failed(self, text: str) -> None:
        self.task = None
        self.idle()
        log.error("Ошибка расчёта:\n%s", text)
        self.status.setText("Ошибка расчёта: " + text.strip().splitlines()[-1]
                            + " (подробности в logs/app.log)")

    def stop(self) -> None:
        if self.task is not None:
            self.task.cancel()
            self.task = None
        self.idle()
        self.status.setText("Остановлено.")

    def idle(self) -> None:
        self.progress.setVisible(False)
        self.stop_button.setVisible(False)
        self.set_busy(False)

    def set_busy(self, busy: bool) -> None:
        """Включить или выключить кнопки запуска (у каждой панели свои)."""

    def shutdown(self) -> None:
        if self.task is not None:
            self.task.cancel()
            self.task = None


# ------------------------------------------------------------------ вкладка «Старт»

class CalibrationPanel(TaskPanel):
    """«Проверить оценщик» и «Калибровать скорость» (SPEC.md, разделы 13, 18, 19)."""

    def __init__(self, settings, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        self.report: dict | None = None
        self.last_speed: dict | None = None
        box = QGroupBox("Проверка оценщика и скорости")
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self.check_button = QPushButton("Проверить оценщик")
        self.check_button.setToolTip(
            "Атаки должны взломать заведомо слабые шифры (простая замена, Виженер, перестановка "
            "по столбцам) на тексте 300 букв во всех выбранных языках с точностью не ниже 0,9. "
            "Контроль: на случайном шуме точность должна быть около случайного угадывания. "
            "Занимает около минуты.")
        self.check_button.clicked.connect(self.start_calibration)
        self.speed_button = QPushButton("Калибровать скорость")
        self.speed_button.setToolTip("Замерить скорость атак на этом компьютере и оценить время прогона "
                                     "с текущими настройками.")
        self.speed_button.clicked.connect(self.start_speed)
        for widget in (self.check_button, self.speed_button, self.progress, self.stop_button):
            row.addWidget(widget)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 0)
        self.table.verticalHeader().setVisible(False)
        self.table.setVisible(False)
        self.table.setMinimumHeight(120)
        layout.addWidget(self.table)
        self.speed = note_label("")
        layout.addWidget(self.speed)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)

    def set_busy(self, busy: bool) -> None:
        self.check_button.setEnabled(not busy)
        self.speed_button.setEnabled(not busy)

    def job_args(self) -> tuple:
        return (str(self.settings.user_dir), self.settings.as_flat(), list(self.settings["run.languages"]),
                fresh_seed())

    def start_calibration(self) -> None:
        self.run(calibration_job, self.job_args(), self.show_calibration, "Проверка оценщика")

    def start_speed(self) -> None:
        self.run(speed_job, self.job_args(), self.show_speed, "Калибровка скорости")

    def show_calibration(self, report: dict) -> None:
        self.report = report
        try:
            paths.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
            (paths.RESULTS_DIR / "calibration_last.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            log.warning("Не удалось сохранить отчёт калибровки: %s", exc)
        attacks = report["attacks"]
        headers = ["Язык", "Шифр"] + attacks + ["Лучшая", "Итог"]
        rows = report["rows"] + report["control"]
        self.table.clear()
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setRowCount(len(rows))
        threshold, tolerance = report["min_accuracy"], report["control_tolerance"]
        for r, row in enumerate(report["rows"]):
            self.fill_row(r, row["lang"], row["title"], row["attacks"], attacks,
                          lambda a: a >= threshold,
                          f"{row['best_attack']} {number(row['accuracy'])}" if row["best_attack"] else "—",
                          row["passed"])
        for i, control in enumerate(report["control"]):
            baseline = control["baseline"]
            self.fill_row(len(report["rows"]) + i, control["lang"], "Контроль: случайный шум",
                          control["attacks"], attacks, lambda a, b=baseline: abs(a - b) <= tolerance,
                          f"база {number(baseline, 3)}", control["passed"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.resizeRowsToContents()
        height = (header.sizeHint().height() + 2 * self.table.frameWidth() + 2
                  + sum(self.table.rowHeight(r) for r in range(self.table.rowCount())))
        self.table.setFixedHeight(min(height, 480))          # все строки видны без прокрутки
        self.table.setVisible(True)
        verdict = ("Калибровка пройдена" if report["passed"]
                   else "Калибровка НЕ пройдена — с такими настройками прогон не запустится")
        self.status.setText(
            f"{verdict} за {report['seconds']:.0f} с. Текст {report['text_length']} букв, нужно не меньше "
            f"{number(threshold)}; в контроле точность должна быть около базовой линии (±{number(tolerance)}). "
            "«—» — атака неприменима. Отчёт: results/calibration_last.json")

    def fill_row(self, r: int, lang: str, title: str, results: list, attacks: list, good, best: str,
                 passed: bool) -> None:
        self.table.setItem(r, 0, cell(LANGUAGE_NAMES.get(lang, lang).capitalize()))
        name = cell(title)
        name.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setItem(r, 1, name)
        by_code = {result["attack"]: result for result in results}
        for c, code in enumerate(attacks):
            self.table.setItem(r, 2 + c, attack_cell(by_code[code], good) if code in by_code
                               else cell("", None, "не запускалась"))
        self.table.setItem(r, 2 + len(attacks), cell(best))
        self.table.setItem(r, 3 + len(attacks), cell("да" if passed else "нет", GOOD if passed else BAD))

    def show_speed(self, result: dict) -> None:
        self.last_speed = result
        hours = result["estimated_hours"]
        text = (f"Скорость: отжиг — {result['ms_per_10k_iterations']:.0f} мс на 10 000 шагов (текст 300 букв); "
                f"атака уровня 1 — {result['seconds_per_attack'] * 1000:.0f} мс. Процессов: {result['workers']}, "
                f"это около {result['attacks_per_second']:.0f} атак в секунду. Ожидаемое время прогона "
                f"с текущими настройками: {duration(hours)} "
                f"({format(result['estimated_attacks'], ',').replace(',', ' ')} атак).")
        if hours > self.settings["run.warn_hours"]:
            text += f" Внимание: дольше {number(self.settings['run.warn_hours'], 0)} ч — " \
                    "можно выбрать профиль «Быстро» или уменьшить популяцию и поколения."
        self.speed.setText(text)
        self.status.setText("Скорость измерена.")


# ------------------------------------------------------------------ вкладка «Испытать шифр»

class AttackPanel(TaskPanel):
    """Проверить свой шифр всеми атаками: точность каждой, проверки C1–C6."""

    def __init__(self, settings, chain_provider, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        self.chain_provider = chain_provider          # () → (цепочка, язык) или None
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.level = QComboBox()
        for level, title in ((1, "уровень 1 (быстро)"), (2, "уровень 2"), (3, "уровень 3 (сильнее, дольше)")):
            self.level.addItem(title, level)
        self.level.setToolTip("Бюджет отжига, как на уровнях лестницы оценки (вкладка «Атаки и проверки»).")
        self.length = QSpinBox()
        self.length.setRange(50, 5000)
        self.length.setSingleStep(50)
        self.length.setValue(settings["ladder.l1.text_length"])
        self.length.setSuffix(" букв")
        self.length.setToolTip("Длина открытого текста для атак (отрывки из отложенной части корпуса).")
        self.reserve = QCheckBox("и резервные")
        self.reserve.setToolTip("Добавить резервные атаки (T3 и усиленные T2, T4) — дольше.")
        self.run_button = QPushButton("Проверить атаками")
        self.run_button.setToolTip("Для каждой атаки — новый случайный ключ и новый отрывок текста. "
                                   "Атакующий знает устройство шифра, но не ключ.")
        self.run_button.clicked.connect(self.start)
        for widget in (self.level, self.length, self.reserve, self.run_button):
            row.addWidget(widget)
        row.addStretch(1)
        layout.addLayout(row)
        progress_row = QHBoxLayout()
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.stop_button)
        layout.addLayout(progress_row)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Атака", "Точность", "Взломан?", "Время", "Примечание"])
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        self.checks = note_label("")
        layout.addWidget(self.checks)

    def set_busy(self, busy: bool) -> None:
        self.run_button.setEnabled(not busy)

    def start(self) -> None:
        current = self.chain_provider()
        if current is None:
            self.status.setText("Сначала выберите годную цепочку.")
            return
        chain, lang = current
        args = (str(self.settings.user_dir), self.settings.as_flat(), chain, lang, self.level.currentData(),
                self.length.value(), fresh_seed(), self.reserve.isChecked())
        self.table.setRowCount(0)
        self.checks.setText("")
        self.run(cipher_attack_job, args, self.show_report, "Атаки")

    def show_report(self, report: dict) -> None:
        threshold = report["threshold"]
        results = report["attacks"]
        self.table.setRowCount(len(results))
        for r, result in enumerate(results):
            boost = result["extra"].get("boost")
            name = f"{result['attack']} {ATTACK_TITLES.get(result['attack'], '')}" + (f" ×{boost:g}" if boost else "")
            item = cell(name)
            item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 0, item)
            if result["applicable"]:
                broken = result["accuracy"] >= threshold
                self.table.setItem(r, 1, cell(number(result["accuracy"])))
                self.table.setItem(r, 2, cell("да" if broken else "нет", BAD if broken else GOOD))
                self.table.setItem(r, 3, cell(f"{number(result['seconds'])} с"))
                self.table.setItem(r, 4, cell(""))
            else:
                self.table.setItem(r, 1, cell("—"))
                self.table.setItem(r, 2, cell("неприменима"))
                self.table.setItem(r, 3, cell(""))
                note = cell(result["note"], None, result["note"])
                note.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, 4, note)
        applicable = [r for r in results if r["applicable"]]
        broken = [r for r in applicable if r["accuracy"] >= threshold]
        lang = LANGUAGE_NAMES.get(report["lang"], report["lang"])
        if broken:
            best = max(broken, key=lambda r: r["accuracy"])
            verdict = (f"Шифр взломан на {report['length']} буквах ({lang}): {best['attack']} восстановила "
                       f"{number(best['accuracy'] * 100, 0)}% текста.")
        elif applicable:
            best = max(applicable, key=lambda r: r["accuracy"])
            verdict = (f"На {report['length']} буквах ({lang}) ни одна применимая атака не дошла до порога "
                       f"{number(threshold)}; лучшая — {best['attack']}, точность {number(best['accuracy'])} "
                       f"(случайное угадывание — около {number(report['baseline'])}). Это проверка только "
                       "этими атаками и с этим бюджетом.")
        else:
            verdict = "Ни одна атака не применима к этому шифру."
        self.status.setText(verdict)
        checks = report["checks"]
        parts = [f"{code} {number(checks[code])}" for code in ("C1", "C2", "C3", "C4", "C5", "C6") if code in checks]
        period = int(checks.get("period", 0))
        self.checks.setText("Проверки (1 — неотличимо от случайного): " + ", ".join(parts)
                            + f"; итог {number(report['checks_total'])}"
                            + (f"; найден период {period}" if period else ""))
