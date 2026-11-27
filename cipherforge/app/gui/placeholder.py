"""Заглушка вкладки: что на ней появится и на каком этапе."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from app.config.loader import Settings
from app.i18n import lookup, t


class PlaceholderTab(QWidget):
    """Базовый класс вкладок, которые ещё не сделаны. key — имя вкладки в ru.json."""

    key = ""

    def __init__(self, settings: Settings, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)

        title = QLabel(t("tabs", self.key))
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.4)
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)

        about = QLabel(t("placeholder", "title") + "\n" + t("tab_info", self.key, "text"))
        about.setWordWrap(True)
        about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(about)

        basic = len(settings.schema.keys_for(self.key, show_advanced=False))
        total = len(settings.schema.keys_for(self.key))
        if total:
            layout.addWidget(QLabel(t("placeholder", "settings_count",
                                      basic=basic, advanced=total - basic)))

        stage = lookup("tab_info", self.key, "stage", default="?")
        note = QLabel(t("placeholder", "stage", stage=stage))
        note.setWordWrap(True)
        note.setEnabled(False)   # приглушённый цвет
        layout.addWidget(note)
        layout.addStretch(1)
