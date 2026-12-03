"""Вкладка «Прогон» (SPEC.md, раздел 19, п. 7): ход поиска, графики, журнал."""

from __future__ import annotations

import os

from PyQt6.QtGui import QDesktopServices
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import (QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
                             QPushButton, QSplitter, QVBoxLayout, QWidget)

from app.gui.tab_base import InfoTab, note_label

LEVEL_NAMES = {1: "уровень 1", 2: "уровень 2", 3: "уровень 3 (финалисты)"}


def clock(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours} ч {minutes:02d} мин" if hours else f"{minutes} мин {secs:02d} с"


def num(value, digits: int = 3) -> str:
    return "—" if value is None else f"{value:.{digits}f}".replace(".", ",")


class Charts(QWidget):
    """Два графика: фронт (стойкость по вертикали, минуты по горизонтали)
    и лучшая стойкость по поколениям. matplotlib загружается при первом показе."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.canvas = None
        self.placeholder = note_label("Графики появятся после первого поколения.")
        self.layout_.addWidget(self.placeholder)

    def ensure(self) -> bool:
        if self.canvas is not None:
            return True
        try:
            from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
            from matplotlib.figure import Figure
        except ImportError:
            self.placeholder.setText("Для графиков нужна библиотека matplotlib.")
            return False
        self.figure = Figure(figsize=(8, 3), tight_layout=True)
        self.front_axes = self.figure.add_subplot(1, 2, 1)
        self.history_axes = self.figure.add_subplot(1, 2, 2)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.placeholder.hide()
        self.layout_.addWidget(self.canvas)
        return True

    def update_data(self, front: list[dict], history: list[tuple]) -> None:
        if not self.ensure():
            return
        ax = self.front_axes
        ax.clear()
        others = [p for p in front if not p["front"]]
        best = sorted((p for p in front if p["front"]), key=lambda p: p["minutes"])
        if others:
            ax.scatter([p["minutes"] for p in others], [p["strength"] for p in others], s=12, color="#9aa7b8",
                       label="кандидаты")
        if best:
            ax.plot([p["minutes"] for p in best], [p["strength"] for p in best], "o-", color="#c0392b",
                    markersize=4, label="фронт Парето")
        ax.set_xlabel("минут на 200 букв")
        ax.set_ylabel("стойкость")
        ax.set_title("Фронт: стойкость и трудоёмкость", fontsize=9)
        if others or best:
            ax.legend(fontsize=7, loc="lower right")
        ax.grid(alpha=0.3)
        hx = self.history_axes
        hx.clear()
        points = [(g, s) for g, s in history if s is not None]
        if points:
            hx.plot([g for g, _ in points], [s for _, s in points], "-", color="#2c7fb8")
        hx.set_xlabel("поколение")
        hx.set_ylabel("лучшая стойкость")
        hx.set_title("Лучшая стойкость по поколениям", fontsize=9)
        hx.grid(alpha=0.3)
        self.canvas.draw_idle()


class RunTab(InfoTab):
    key = "run"

    def build(self) -> None:
        self.runs = self.hub.runs
        box = QGroupBox("Ход прогона")
        layout = QVBoxLayout(box)
        top = QHBoxLayout()
        self.phase = QLabel("Прогона нет. Начать можно на вкладке «Старт».")
        self.phase.setWordWrap(True)
        top.addWidget(self.phase, 1)
        self.pause_button = QPushButton("Пауза")
        self.pause_button.clicked.connect(self.runs.pause)
        self.resume_button = QPushButton("Продолжить")
        self.resume_button.clicked.connect(self.runs.resume)
        self.stop_button = QPushButton("Остановить")
        self.stop_button.setToolTip("Остановить прогон с сохранением прогресса (потом можно продолжить).")
        self.stop_button.clicked.connect(self.runs.stop)
        self.folder_button = QPushButton("Открыть папку прогона")
        self.folder_button.clicked.connect(self.open_folder)
        for button in (self.pause_button, self.resume_button, self.stop_button, self.folder_button):
            top.addWidget(button)
        layout.addLayout(top)
        grid = QGridLayout()
        self.values = {}
        fields = [("generation", "Поколение"), ("restart", "Перезапуск"), ("runs", "Прогонов"),
                  ("attacks", "Атак"), ("speed", "Скорость"), ("elapsed", "Прошло"),
                  ("eta", "Осталось (оценка)"), ("best", "Лучшая стойкость"), ("hv", "Гиперобъём"),
                  ("feasible", "Допустимых в популяции")]
        for i, (key, title) in enumerate(fields):
            label = QLabel("—")
            self.values[key] = label
            grid.addWidget(QLabel(title + ":"), i // 5, (i % 5) * 2)
            grid.addWidget(label, i // 5, (i % 5) * 2 + 1)
        layout.addLayout(grid)
        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        layout.addWidget(self.progress)
        splitter = QSplitter()
        self.charts = Charts()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(3000)
        self.log.setPlaceholderText("Журнал прогона")
        splitter.addWidget(self.charts)
        splitter.addWidget(self.log)
        splitter.setSizes([700, 400])
        layout.addWidget(splitter, 1)
        self.layout_.addWidget(box, 3)
        self.runs.message.connect(self.on_message)
        self.runs.state_changed.connect(self.on_state)
        self.on_state(self.runs.state)

    def on_state(self, state: str) -> None:
        active = state != "idle"
        self.pause_button.setEnabled(state == "running")
        self.resume_button.setEnabled(state == "paused")
        self.stop_button.setEnabled(state in ("running", "paused"))
        self.folder_button.setEnabled(bool(self.runs.run_dir))
        if state == "paused":
            self.phase.setText("Пауза. Расчёт стоит; «Продолжить» — продолжить с того же места.")
        elif state == "stopping":
            self.phase.setText("Останавливаю: дожидаюсь начатых атак и сохраняю прогресс…")
        elif not active and not self.runs.run_dir:
            self.phase.setText("Прогона нет. Начать можно на вкладке «Старт».")

    def on_message(self, kind: str, payload) -> None:
        if kind == "log":
            self.log.appendPlainText(payload)
        elif kind == "status":
            self.phase.setText(payload)
            self.log.appendPlainText(payload)
        elif kind == "started":
            self.log.clear()
            what = "Продолжение прогона" if payload["resume"] else "Новый прогон"
            self.log.appendPlainText(f"{what}: {payload['run_dir']}")
            self.folder_button.setEnabled(True)
        elif kind == "calibration_progress":
            self.phase.setText(f"Калибровка оценщика: {payload['text']} ({payload['done']} из {payload['total']})")
            self.progress.setRange(0, payload["total"])
            self.progress.setValue(payload["done"])
        elif kind == "calibration":
            verdict = "пройдена" if payload["passed"] else "НЕ пройдена"
            worst = min(payload["rows"], key=lambda r: r["accuracy"]) if payload["rows"] else None
            line = f"Калибровка оценщика {verdict} за {payload['seconds']:.0f} с."
            if worst:
                line += f" Самый трудный слабый шифр: {worst['title']} ({worst['lang']}), точность " \
                        f"{num(worst['accuracy'], 2)}."
            self.log.appendPlainText(line)
        elif kind == "speed":
            self.log.appendPlainText(
                f"Скорость: атака уровня 1 — {payload['seconds_per_attack'] * 1000:.0f} мс, процессов "
                f"{payload['workers']}; ожидаемое время прогона — {clock(payload['estimated_hours'] * 3600)}.")
            if payload["estimated_hours"] > self.settings["run.warn_hours"]:
                self.log.appendPlainText("Внимание: прогон займёт больше "
                                         f"{self.settings['run.warn_hours']:g} ч.")
        elif kind == "progress":
            self.show_progress(payload)
        elif kind == "generation":
            self.values["best"].setText(num(payload["best_strength"]))
            self.values["hv"].setText(num(payload["hypervolume"], 1))
            self.values["feasible"].setText(f"{payload['feasible']} из {payload['population']}")
            self.charts.update_data(payload["front"], payload["best_history"])
        elif kind == "calibration_failed":
            self.phase.setText("Калибровка оценщика не прошла — прогон не запущен. Отчёт: calibration.json "
                               "в папке прогона.")
        elif kind == "finished":
            self.phase.setText(f"Прогон закончен. Финалистов: {payload['finalists']}. Результаты — на вкладке "
                               "«Результаты».")
            self.progress.setValue(self.progress.maximum())
        elif kind == "stopped":
            self.phase.setText("Прогон остановлен, прогресс сохранён. Продолжить: «Старт» → "
                               "«Открыть сохранённый прогон».")
        elif kind == "error":
            self.phase.setText("Ошибка прогона (подробности в журнале).")
            self.log.appendPlainText(str(payload))

    def show_progress(self, p: dict) -> None:
        phase = "уровень 3: финалисты, эталоны и лучшие для языков" if p["phase"] == "level3" else \
            f"поиск, {LEVEL_NAMES.get(p['level'], '')}"
        self.phase.setText(f"Поколение {p['generation']} из {p['generations']} — {phase}")
        self.values["generation"].setText(f"{p['generation']} / {p['generations']}")
        self.values["restart"].setText(f"{p['restart']} / {p['restarts']}")
        self.values["runs"].setText(f"{p['runs']:,}".replace(",", " "))
        self.values["attacks"].setText(f"{p['attacks']:,}".replace(",", " "))
        self.values["speed"].setText(f"{p['speed']:.1f} атак/с".replace(".", ","))
        self.values["elapsed"].setText(clock(p["elapsed"]))
        self.values["eta"].setText(clock(p["eta"]) + (" + уровень 3" if p["eta"] is not None else ""))
        self.progress.setRange(0, max(1, p["total"]))
        self.progress.setValue(p["done"])
        self.progress.setFormat(f"{LEVEL_NAMES.get(p['level'], '')}: %v из %m")

    def open_folder(self) -> None:
        if self.runs.run_dir and os.path.isdir(self.runs.run_dir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.runs.run_dir))
