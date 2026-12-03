"""Главное окно: десять вкладок в порядке раздела 19."""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox, QTabWidget

from app import __version__
from app.config.loader import Settings
from app.gui.run_control import RunManager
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
        self.runs = RunManager(settings, self)
        self.hub.runs = self.runs
        self.setWindowTitle(t("app", "window_title", version=__version__))
        self.resize(1150, 780)

        self.tabs = QTabWidget()
        self.pages = []
        for cls in TAB_CLASSES:
            page = cls(self.hub)
            self.pages.append(page)
            self.tabs.addTab(page, t("tabs", cls.key))
        self.setCentralWidget(self.tabs)

        self.runs.message.connect(self._run_message)
        self.runs.show_results.connect(self._show_results)
        self.runs.try_cipher.connect(self._try_cipher)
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

    def page(self, cls):
        return next(page for page in self.pages if isinstance(page, cls))

    def _run_message(self, kind: str, payload) -> None:
        if kind == "started":
            self.tabs.setCurrentWidget(self.page(RunTab))
        elif kind == "finished":
            self._show_results(payload["run_dir"])

    def _try_cipher(self, genome: str) -> None:
        from app.core.genome import Genome
        tab = self.page(TryTab)
        tab.load_genome(Genome.parse(genome))
        self.tabs.setCurrentWidget(tab)

    def _show_results(self, run_dir: str) -> None:
        results = self.page(ResultsTab)
        results.load_run(run_dir)
        self.tabs.setCurrentWidget(results)

    def closeEvent(self, event) -> None:
        if self.runs.active():
            answer = QMessageBox.question(self, "Идёт прогон",
                                          "Идёт прогон. Остановить его и закрыть программу? Прогресс "
                                          "сохранится — прогон можно будет продолжить.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.statusBar().showMessage("Сохраняю прогресс прогона…")
            self.runs.shutdown()
        for page in self.pages:
            shutdown = getattr(page, "shutdown", None)
            if shutdown:
                shutdown()
        super().closeEvent(event)
