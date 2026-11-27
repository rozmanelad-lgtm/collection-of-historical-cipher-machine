"""Вкладка «Корпуса» (SPEC.md, раздел 19, п. 6): тексты по языкам и их статистика."""

from __future__ import annotations

import io
import re
import urllib.request
import zipfile
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout,
                             QHeaderView, QLabel, QMessageBox, QProgressDialog, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout)

from app import paths
from app.core.alphabets import LANGUAGE_NAMES
from app.gui.tab_base import InfoTab, note_label
from app.lang import registry

HEBREW_SAMPLE = "בדיקה: שלום עולם! בשנת 2026 הטקסט צריך להיקרא מימין לשמאל."


class StatsWorker(QObject):
    """Строит корпуса и языковые модели в фоне, чтобы окно не зависало."""

    done = pyqtSignal(str, dict)
    failed = pyqtSignal(str, str)
    finished = pyqtSignal()

    def __init__(self, settings, langs):
        super().__init__()
        self.settings, self.langs = settings, langs

    def run(self) -> None:
        for lang in self.langs:
            try:
                corpus, model = registry.prepare(lang, self.settings)
                self.done.emit(lang, {
                    "source": "встроенный стартовый корпус" if corpus.builtin
                    else f"файлов: {len(corpus.sources)}",
                    "letters": corpus.letters, "stats": len(corpus.stats),
                    "heldout": len(corpus.heldout), "baseline": model.baseline,
                    "order": model.order, "size": corpus.alphabet.size})
            except Exception as exc:          # показать ошибку, а не уронить окно
                self.failed.emit(lang, str(exc))
        self.finished.emit()


def safe_name(text: str) -> str:
    return re.sub(r"[^\w.-]+", "_", text, flags=re.UNICODE).strip("_")[:80] or "text"


class DownloadWorker(QObject):
    """Скачивает источники из настройки corpus.sources в corpus/<язык>/."""

    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(int, list)

    def __init__(self, sources: list[dict]):
        super().__init__()
        self.sources = sources
        self.cancelled = False

    def run(self) -> None:
        saved, errors = 0, []
        for i, source in enumerate(self.sources):
            if self.cancelled:
                break
            self.progress.emit(i, len(self.sources), source["title"])
            try:
                saved += self.download(source)
            except Exception as exc:
                errors.append(f"{source['title']}: {exc}")
        self.finished.emit(saved, errors)

    def download(self, source: dict) -> int:
        with urllib.request.urlopen(source["url"], timeout=120) as response:
            data = response.read()
        folder = paths.CORPUS_DIR / source["lang"]
        folder.mkdir(parents=True, exist_ok=True)
        if source["url"].lower().endswith(".zip"):
            count = 0
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for name in archive.namelist():
                    if name.lower().endswith(".txt") and "readme" not in name.lower():
                        target = folder / safe_name(Path(name).stem + ".txt")
                        self.write(target, archive.read(name))
                        count += 1
            return count
        self.write(folder / (safe_name(source["title"]) + ".txt"), data)
        return 1

    @staticmethod
    def write(target: Path, data: bytes) -> None:
        tmp = target.with_name(target.name + ".part")
        tmp.write_bytes(data)
        tmp.replace(target)


class DownloadDialog(QDialog):
    def __init__(self, sources: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Скачать корпус")
        layout = QVBoxLayout(self)
        layout.addWidget(note_label(
            "Тексты скачиваются из списка источников (настройка «Источники для скачивания "
            "корпусов», все тексты — общественное достояние) в папку corpus/<язык>/. "
            "После скачивания для этого языка используются они, а не встроенный стартовый "
            "корпус. Нужен интернет."))
        self.checks = {}
        for lang in ("en", "ru", "he"):
            count = sum(1 for s in sources if s["lang"] == lang)
            check = QCheckBox(f"{LANGUAGE_NAMES[lang].capitalize()} — источников: {count}")
            check.setChecked(count > 0)
            check.setEnabled(count > 0)
            self.checks[lang] = check
            layout.addWidget(check)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def languages(self) -> list[str]:
        return [lang for lang, check in self.checks.items() if check.isChecked()]


class CorporaTab(InfoTab):
    key = "corpora"

    def build(self) -> None:
        self._threads = []
        box = QGroupBox("Корпуса текстов")
        layout = QVBoxLayout(box)
        self.table = QTableWidget(3, 6)
        self.table.setHorizontalHeaderLabels(["Язык", "Источник", "Символов", "Для статистики",
                                              "Отложено", "Базовая линия b"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for row, lang in enumerate(("en", "ru", "he")):
            self.table.setItem(row, 0, QTableWidgetItem(LANGUAGE_NAMES[lang].capitalize()))
            self.table.setItem(row, 1, QTableWidgetItem("…"))
        self.table.setMaximumHeight(130)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        open_button = QPushButton("Открыть папку")
        open_button.setToolTip("Папка corpus: положите туда свои тексты .txt (UTF-8) по языкам.")
        open_button.clicked.connect(self.open_folder)
        rebuild = QPushButton("Пересобрать статистику")
        rebuild.setToolTip("Заново прочитать тексты и построить языковые модели.")
        rebuild.clicked.connect(lambda: self.refresh(force=True))
        download = QPushButton("Скачать корпус…")
        download.setToolTip("Докачать большие корпуса (около 10 млн букв на язык) из открытых источников.")
        download.clicked.connect(self.download)
        for button in (open_button, rebuild, download):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        self.status = note_label("")
        layout.addWidget(self.status)
        self.layout_.addWidget(box)

        hebrew = QGroupBox("Проверка иврита")
        hlayout = QVBoxLayout(hebrew)
        sample = QLabel(HEBREW_SAMPLE)
        font = sample.font()
        font.setPointSizeF(font.pointSizeF() * 1.4)
        sample.setFont(font)
        sample.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        sample.setAlignment(Qt.AlignmentFlag.AlignLeading | Qt.AlignmentFlag.AlignVCenter)
        hlayout.addWidget(sample)
        hlayout.addWidget(note_label("Проверьте: строка выше должна идти справа налево, слово «בדיקה» — "
                                     "справа, число 2026 — читаться как обычно. Если это не так, "
                                     "сообщите — поправим показ иврита."))
        self.layout_.addWidget(hebrew)
        self.hub.changed.connect(self._setting_changed)
        self._started = False

    def showEvent(self, event) -> None:
        """Статистика строится при первом показе вкладки (в фоне)."""
        super().showEvent(event)
        if not self._started:
            self._started = True
            self.refresh()

    def _setting_changed(self, key: str) -> None:
        if self._started and key.startswith(("text.", "lm.", "corpus.heldout")):
            self.refresh()

    def refresh(self, force: bool = False) -> None:
        if force:
            registry.clear()
        self.status.setText("Читаю тексты и строю языковые модели…")
        self.run_in_thread(StatsWorker(self.settings, ["en", "ru", "he"]),
                           on_signals={"done": self.show_stats, "failed": self.show_error},
                           on_finished=lambda: self.status.setText(
                               "Готово. Модели сохранены в папке cache и дальше загружаются быстро."))

    def run_in_thread(self, worker: QObject, on_signals: dict, on_finished) -> QThread:
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        for name, slot in on_signals.items():
            getattr(worker, name).connect(slot)
        worker.finished.connect(on_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(lambda: self._threads.remove((thread, worker))
                                if (thread, worker) in self._threads else None)
        self._threads.append((thread, worker))
        thread.start()
        return thread

    def shutdown(self) -> None:
        """Перед закрытием окна: остановить скачивание и дождаться фоновых потоков."""
        for thread, worker in list(self._threads):
            if hasattr(worker, "cancelled"):
                worker.cancelled = True
            thread.quit()
            thread.wait(10000)

    def show_stats(self, lang: str, info: dict) -> None:
        row = ("en", "ru", "he").index(lang)
        values = [info["source"], f"{info['letters']:,}".replace(",", " "),
                  f"{info['stats']:,}".replace(",", " "), f"{info['heldout']:,}".replace(",", " "),
                  f"{info['baseline']:.4f}".replace(".", ",")]
        for col, value in enumerate(values, start=1):
            self.table.setItem(row, col, QTableWidgetItem(value))
        if info["letters"] < self.settings["corpus.min_letters"]:
            self.hub.message.emit(f"Корпус ({LANGUAGE_NAMES[lang]}) меньше минимума "
                                  f"{self.settings['corpus.min_letters']:,} символов.".replace(",", " "))

    def show_error(self, lang: str, error: str) -> None:
        row = ("en", "ru", "he").index(lang)
        self.table.setItem(row, 1, QTableWidgetItem(f"ошибка: {error}"))

    def open_folder(self) -> None:
        paths.ensure_runtime_dirs()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.CORPUS_DIR)))

    def download(self) -> None:
        sources = self.settings["corpus.sources"]
        dialog = DownloadDialog(sources, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.languages():
            return
        chosen = [s for s in sources if s["lang"] in dialog.languages()]
        progress = QProgressDialog("Скачиваю…", "Отмена", 0, len(chosen), self)
        progress.setWindowTitle("Скачать корпус")
        progress.setMinimumDuration(0)
        worker = DownloadWorker(chosen)
        progress.canceled.connect(lambda: setattr(worker, "cancelled", True))

        def on_progress(i: int, total: int, title: str) -> None:
            progress.setValue(i)
            progress.setLabelText(f"Скачиваю {i + 1} из {total}:\n{title}")

        def on_finished(saved: int, errors: list) -> None:
            progress.setValue(len(chosen))
            text = f"Сохранено файлов: {saved}."
            if errors:
                text += "\n\nНе удалось скачать:\n" + "\n".join(errors[:10])
                QMessageBox.warning(self, "Скачать корпус", text)
            else:
                self.hub.message.emit(text)
            self.refresh(force=True)

        self.run_in_thread(worker, {"progress": on_progress}, on_finished)
