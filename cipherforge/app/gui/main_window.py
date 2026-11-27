"""Главное окно: десять вкладок в порядке раздела 19."""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication, QMainWindow, QTabWidget

from app import __version__
from app.config.loader import Settings
from app.gui.settings_form import SettingsHub
from app.gui.tab_attacks import AttacksTab
from app.gui.tab_corpora import CorporaTab
from app.gui.tab_genetics import GeneticsTab
from app.gui.tab_help import HelpTab
from app.gui.tab_methods import MethodsTab
from app.gui.tab_results import ResultsTab
from app.gui.tab_run import RunTab
from app.gui.tab_scoring import ScoringTab
from app.gui.tab_start import StartTab
from app.gui.tab_try import TryTab
from app.i18n import lookup, t

def apply_font_size(size: int) -> None:
    """Размер шрифта интерфейса; 0 — как в системе (запомнен при запуске)."""
    app = QApplication.instance()
    default = app.property("defaultPointSize") or app.font().pointSize()
    font = app.font()
    font.setPointSize(size if size else int(default))
    app.setFont(font)


TAB_CLASSES = (StartTab, MethodsTab, AttacksTab, ScoringTab, GeneticsTab, CorporaTab,
               RunTab, ResultsTab, TryTab, HelpTab)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.hub = SettingsHub(settings)
        self.setWindowTitle(t("app", "window_title", version=__version__))
        self.resize(1150, 780)

        self.tabs = QTabWidget()
        self.pages = []
        for cls in TAB_CLASSES:
            page = cls(self.hub)
            self.pages.append(page)
            self.tabs.addTab(page, t("tabs", cls.key))
        self.setCentralWidget(self.tabs)

        self.hub.message.connect(lambda text: self.statusBar().showMessage(text, 15000))
        self.hub.changed.connect(self._setting_changed)
        profile = settings["run.profile"]
        message = t("app", "ready", profile=lookup("profiles", profile, default=profile))
        if settings.warnings:
            message += " " + t("app", "settings_warnings")
        self.statusBar().showMessage(message)

    def _setting_changed(self, key: str) -> None:
        if key == "ui.font_size":
            apply_font_size(self.settings["ui.font_size"])

    def closeEvent(self, event) -> None:
        for page in self.pages:
            shutdown = getattr(page, "shutdown", None)
            if shutdown:
                shutdown()
        super().closeEvent(event)
