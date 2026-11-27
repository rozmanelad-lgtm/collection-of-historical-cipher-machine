"""Главное окно: десять вкладок в порядке раздела 19."""

from __future__ import annotations

from PyQt6.QtWidgets import QMainWindow, QTabWidget

from app import __version__
from app.config.loader import Settings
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

TAB_CLASSES = (StartTab, MethodsTab, AttacksTab, ScoringTab, GeneticsTab, CorporaTab,
               RunTab, ResultsTab, TryTab, HelpTab)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle(t("app", "window_title", version=__version__))
        self.resize(1100, 720)

        self.tabs = QTabWidget()
        for cls in TAB_CLASSES:
            self.tabs.addTab(cls(settings), t("tabs", cls.key))
        self.setCentralWidget(self.tabs)

        profile = settings["run.profile"]
        title = lookup("profiles", profile, default=profile)
        message = t("app", "ready", profile=title)
        if settings.warnings:
            message += " " + t("app", "settings_warnings")
        self.statusBar().showMessage(message)
