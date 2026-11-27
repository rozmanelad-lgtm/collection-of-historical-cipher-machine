"""Основа вкладки: заголовок, пояснение и форма настроек этой вкладки."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from app.gui.settings_form import SettingsForm, SettingsHub
from app.i18n import lookup, t


def title_label(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setPointSizeF(font.pointSizeF() * 1.3)
    font.setBold(True)
    label.setFont(font)
    return label


def note_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class InfoTab(QWidget):
    """Вкладка с пояснением и формой настроек. key — имя вкладки в ru.json."""

    key = ""

    def __init__(self, hub: SettingsHub, parent: QWidget | None = None):
        super().__init__(parent)
        self.hub = hub
        self.settings = hub.settings
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(16, 16, 16, 16)
        self.layout_.addWidget(title_label(t("tabs", self.key)))
        self.layout_.addWidget(note_label(t("tab_info", self.key, "text")))
        stage = lookup("tab_info", self.key, "stage")
        if stage:
            note = note_label(t("placeholder", "stage", stage=stage))
            note.setEnabled(False)
            self.layout_.addWidget(note)
        self.build()
        self.form = None
        if hub.settings.schema.keys_for(self.key):
            self.form = SettingsForm(hub, self.key)
            self.layout_.addWidget(self.form, 1)
        else:
            self.layout_.addStretch(1)

    def build(self) -> None:
        """Место для собственных элементов вкладки (над формой настроек)."""
