"""Вкладка «Старт» (SPEC.md, раздел 19, п. 1): профиль, режим, языки, бюджет."""

from __future__ import annotations

from PyQt6.QtWidgets import (QComboBox, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
                             QMessageBox, QPushButton, QVBoxLayout)

from app.config import derived
from app.config.loader import SettingsError
from app.gui.attack_views import CalibrationPanel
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
