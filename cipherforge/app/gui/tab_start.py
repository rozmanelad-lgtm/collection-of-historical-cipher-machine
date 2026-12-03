"""Вкладка «Старт» (SPEC.md, раздел 19, п. 1): профиль, режим, языки, бюджет."""

from __future__ import annotations

from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QInputDialog,
                             QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from app.config import derived
from app.config.loader import SettingsError
from app.gui.attack_views import CalibrationPanel
from app.gui.run_control import saved_runs
from app.gui.tab_base import InfoTab, note_label


def format_count(n: int) -> str:
    if n >= 1_000_000:
        return f"≈{n / 1_000_000:.1f} млн".replace(".", ",")
    if n >= 10_000:
        return f"≈{n / 1000:.0f} тыс."
    return f"{n:,}".replace(",", " ")


class StartTab(InfoTab):
    key = "start"

    def build(self) -> None:
        box = QGroupBox("Профиль настроек")
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self.profiles = QComboBox()
        self.profiles.setToolTip("Готовый набор значений. «Средне» — значения по умолчанию.")
        apply_button = QPushButton("Применить профиль")
        apply_button.clicked.connect(self.apply_profile)
        save_button = QPushButton("Сохранить как свой…")
        save_button.clicked.connect(self.save_profile)
        reset_button = QPushButton("Сбросить к умолчанию")
        reset_button.setToolTip("Вернуть все настройки к значениям по умолчанию (профиль «Средне»).")
        reset_button.clicked.connect(self.reset_all)
        for widget in (self.profiles, apply_button, save_button, reset_button):
            row.addWidget(widget)
        row.addStretch(1)
        layout.addLayout(row)
        self.estimate = QLabel()
        layout.addWidget(self.estimate)
        layout.addWidget(note_label("Подсказка: наведите мышь на любую настройку — появится пояснение. "
                                    "Основные настройки видны всегда, расширенные — по флажку ниже."))
        self.layout_.addWidget(box)
        self.layout_.addWidget(self.run_box())
        self.calibration = CalibrationPanel(self.settings)
        self.layout_.addWidget(self.calibration)
        self.fill_profiles()
        self.update_estimate()
        self.hub.changed.connect(lambda _key: self.update_estimate())
        self.hub.reset.connect(self.after_reset)

    def fill_profiles(self) -> None:
        current = self.settings["run.profile"]
        self.profiles.clear()
        for profile in self.settings.list_profiles():
            suffix = "" if profile["builtin"] else " (свой)"
            self.profiles.addItem(profile["title"] + suffix, profile["name"])
            self.profiles.setItemData(self.profiles.count() - 1, profile["description"], 3)
        index = self.profiles.findData(current)
        self.profiles.setCurrentIndex(max(index, 0))

    def update_estimate(self) -> None:
        runs = derived.total_runs(self.settings)
        attacks = derived.estimate_attacks(self.settings)
        langs = len(self.settings["run.languages"])
        self.estimate.setText(f"Прогонов всего: {runs:,}".replace(",", " ")
                              + f" · атак за прогон (ориентир, языков: {langs}): {format_count(attacks)}")

    def apply_profile(self) -> None:
        name = self.profiles.currentData()
        try:
            self.hub.apply_profile(name)
        except SettingsError as exc:
            QMessageBox.warning(self, "Профиль", str(exc))
            return
        self.hub.message.emit(f"Применён профиль «{self.profiles.currentText()}».")

    def save_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Свой профиль", "Название профиля:")
        if not ok or not name.strip():
            return
        try:
            self.settings.save_custom_profile(name)
            self.settings.save()
        except SettingsError as exc:
            QMessageBox.warning(self, "Свой профиль", str(exc))
            return
        self.fill_profiles()
        self.hub.message.emit(f"Профиль «{name.strip()}» сохранён.")

    def reset_all(self) -> None:
        answer = QMessageBox.question(self, "Сбросить настройки",
                                      "Вернуть все настройки к значениям по умолчанию?")
        if answer == QMessageBox.StandardButton.Yes:
            self.hub.reset_all()
            self.hub.message.emit("Все настройки возвращены к значениям по умолчанию.")

    def after_reset(self) -> None:
        self.fill_profiles()
        self.update_estimate()

    def shutdown(self) -> None:
        self.calibration.shutdown()

    # --- прогон
    def run_box(self) -> QGroupBox:
        self.runs = self.hub.runs
        box = QGroupBox("Поиск шифров")
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self.start_button = QPushButton("Начать")
        self.start_button.setToolTip("Новый прогон с текущими настройками. Перед ним — обязательная "
                                     "калибровка оценщика.")
        self.start_button.clicked.connect(self.start_run)
        self.pause_button = QPushButton("Пауза")
        self.pause_button.clicked.connect(self.runs.pause)
        self.resume_button = QPushButton("Продолжить")
        self.resume_button.setToolTip("Снять паузу.")
        self.resume_button.clicked.connect(self.runs.resume)
        self.stop_button = QPushButton("Остановить")
        self.stop_button.setToolTip("Остановить с сохранением прогресса; потом прогон можно продолжить.")
        self.stop_button.clicked.connect(self.stop_run)
        self.open_button = QPushButton("Открыть сохранённый прогон…")
        self.open_button.setToolTip("Показать результаты законченного прогона или продолжить остановленный.")
        self.open_button.clicked.connect(self.open_run)
        for button in (self.start_button, self.pause_button, self.resume_button, self.stop_button,
                       self.open_button):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        self.run_status = note_label("")
        layout.addWidget(self.run_status)
        self.runs.state_changed.connect(self.on_run_state)
        self.runs.message.connect(self.on_run_message)
        self.on_run_state(self.runs.state)
        return box

    def on_run_state(self, state: str) -> None:
        idle = state == "idle"
        self.start_button.setEnabled(idle)
        self.open_button.setEnabled(idle)
        self.pause_button.setEnabled(state == "running")
        self.resume_button.setEnabled(state == "paused")
        self.stop_button.setEnabled(state in ("running", "paused"))
        texts = {"running": "Идёт прогон — ход виден на вкладке «Прогон».",
                 "paused": "Пауза.", "stopping": "Останавливаю и сохраняю прогресс…"}
        if state in texts:
            self.run_status.setText(texts[state])

    def on_run_message(self, kind: str, payload) -> None:
        texts = {"finished": "Прогон закончен — результаты на вкладке «Результаты».",
                 "stopped": "Прогон остановлен, прогресс сохранён.",
                 "calibration_failed": "Калибровка оценщика не прошла — прогон не запущен.",
                 "error": "Прогон завершился с ошибкой (подробности на вкладке «Прогон»)."}
        if kind in texts:
            self.run_status.setText(texts[kind])

    def start_run(self) -> None:
        if self.calibration.task is not None:
            QMessageBox.information(self, "Начать", "Дождитесь конца проверки оценщика или скорости.")
            return
        langs = len(self.settings["run.languages"])
        speed = self.calibration.last_speed
        if speed and speed["seconds_per_attack"] > 0:
            from app.attacks.calibration import estimated_seconds, worker_count
            hours = estimated_seconds(self.settings, self.settings["run.languages"],
                                      speed["seconds_per_attack"]) / worker_count(self.settings) / 3600
            timing = f"Ожидаемое время: около {hours:.1f} ч.\n".replace(".", ",", 1)
        else:
            timing = "Ожидаемое время покажет кнопка «Калибровать скорость».\n"
        runs = f"{derived.total_runs(self.settings):,}".replace(",", " ")
        attacks = format_count(derived.estimate_attacks(self.settings))
        answer = QMessageBox.question(
            self, "Начать прогон",
            f"Прогонов: {runs}; атак — {attacks} (языков: {langs}).\n{timing}"
            "Сначала — калибровка оценщика (около минуты), затем поиск. Его можно поставить на паузу "
            "или остановить с сохранением.\n\nНачать?")
        if answer == QMessageBox.StandardButton.Yes:
            self.runs.start_new()

    def stop_run(self) -> None:
        answer = QMessageBox.question(self, "Остановить прогон",
                                      "Остановить прогон? Прогресс сохранится, и его можно будет продолжить.")
        if answer == QMessageBox.StandardButton.Yes:
            self.runs.stop()

    def open_run(self) -> None:
        runs = saved_runs()
        if not runs:
            QMessageBox.information(self, "Сохранённые прогоны", "В папке results пока нет прогонов.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Сохранённые прогоны")
        layout = QVBoxLayout(dialog)
        listing = QListWidget()
        for info in runs:
            status = "закончен" if info["finished"] else ("можно продолжить" if info["resumable"]
                                                           else "не закончен")
            langs = ", ".join(info["languages"])
            item = QListWidgetItem(f"{info['name']}  —  {status}  (режим {info['mode']}; {langs})")
            item.setData(256, info)
            listing.addItem(item)
        listing.setCurrentRow(0)
        layout.addWidget(listing)
        buttons = QDialogButtonBox()
        show = buttons.addButton("Показать результаты", QDialogButtonBox.ButtonRole.AcceptRole)
        resume = buttons.addButton("Продолжить прогон", QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        chosen = {"action": None}

        def update() -> None:
            info = listing.currentItem().data(256) if listing.currentItem() else None
            show.setEnabled(bool(info and info["finished"]))
            resume.setEnabled(bool(info and info["resumable"]))

        listing.currentItemChanged.connect(lambda *_: update())
        show.clicked.connect(lambda: (chosen.update(action="show"), dialog.accept()))
        resume.clicked.connect(lambda: (chosen.update(action="resume"), dialog.accept()))
        buttons.rejected.connect(dialog.reject)
        update()
        dialog.resize(640, 360)
        if dialog.exec() != QDialog.DialogCode.Accepted or listing.currentItem() is None:
            return
        info = listing.currentItem().data(256)
        if chosen["action"] == "show":
            self.runs.show_results.emit(info["run_dir"])
        elif chosen["action"] == "resume":
            self.runs.resume_saved(info["run_dir"])
