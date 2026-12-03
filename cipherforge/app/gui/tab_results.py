"""Вкладка «Результаты» (SPEC.md, раздел 19, п. 8).

Таблица финалистов, эталонов и лучших шифров для каждого языка с сортировкой.
Сверху — выбор, что показать: все выбранные языки (стойкость по самому
слабому из них) или только один язык — тогда таблица упорядочена по
стойкости на этом языке и сверху написано, что для него лучше всего.
Кнопки: «Описание», «Экспорт .txt/.pdf», «Испытать шифр», «Открыть папку».
"""

from __future__ import annotations

import json
import os

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QFont
from PyQt6.QtWidgets import (QComboBox, QDialog, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                             QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
                             QVBoxLayout)

from app.core.alphabets import LANGUAGE_NAMES
from app.core.display import stage_title
from app.core.genome import OPS, Genome
from app.gui.run_control import saved_runs
from app.gui.tab_base import InfoTab, note_label

KIND_TITLES = {"finalist": "финалист", "benchmark": "эталон", "language_best": "лучший для языка"}
REPORT_LANGS = (("ru", "русском"), ("en", "английском"), ("he", "иврите"))


def chain_text(genome: str) -> str:
    g = Genome.parse(genome)
    return " → ".join(stage_title(OPS[s.op], s.params) for s in g.stages)


def fmt(value, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}".replace(".", ",")


class SortItem(QTableWidgetItem):
    """Ячейка, которая сортируется по числу, а показывает текст."""

    def __init__(self, text: str, key=None):
        super().__init__(text)
        self.key = key if key is not None else text
        self.setFlags(self.flags() & ~Qt.ItemFlag.ItemIsEditable)

    def __lt__(self, other):
        try:
            return self.key < other.key
        except TypeError:
            return str(self.key) < str(other.key)


def break_text(candidate: dict, lang: str | None) -> tuple[str, float]:
    """«взлом с 400 букв» / «не взломан до 1600» / «не проверялся»; ключ сортировки."""
    level3 = candidate.get("level3", {})
    if lang is None:
        values = [v["min_break_length"] for v in level3.values() if v["min_break_length"]]
        if not level3:
            return "не проверялся", -1
        if values:
            return f"с {min(values)} букв", min(values)
        top = max((v["max_length"] or 0) for v in level3.values())
        return f"не взломан до {top}", 1e9
    info = level3.get(lang)
    if not info:
        return "не проверялся", -1
    if info["min_break_length"]:
        return f"с {info['min_break_length']} букв", info["min_break_length"]
    return f"не взломан до {info['max_length']}", 1e9


class ResultsTab(InfoTab):
    key = "results"

    def build(self) -> None:
        self.runs = self.hub.runs
        self.summary: dict | None = None
        self.run_dir = ""
        self.rows: list[dict] = []
        box = QGroupBox("Найденные шифры")
        layout = QVBoxLayout(box)
        top = QHBoxLayout()
        self.run_label = QLabel("Прогон не выбран.")
        top.addWidget(self.run_label, 1)
        open_button = QPushButton("Открыть прогон…")
        open_button.clicked.connect(self.choose_run)
        self.folder_button = QPushButton("Открыть папку")
        self.folder_button.clicked.connect(self.open_folder)
        top.addWidget(open_button)
        top.addWidget(self.folder_button)
        layout.addLayout(top)
        view_row = QHBoxLayout()
        view_row.addWidget(QLabel("Показать:"))
        self.view = QComboBox()
        self.view.setToolTip("Все выбранные языки — стойкость по самому слабому языку. Один язык — "
                             "какие шифры лучше всего именно для него.")
        self.view.currentIndexChanged.connect(lambda _i: self.refresh())
        view_row.addWidget(self.view)
        view_row.addStretch(1)
        layout.addLayout(view_row)
        self.best = note_label("")
        layout.addWidget(self.best)
        self.table = QTableWidget(0, 0)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(lambda _i: self.show_description())
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        actions.addWidget(QLabel("Описание на"))
        self.report_lang = QComboBox()
        for code, title in REPORT_LANGS:
            self.report_lang.addItem(title, code)
        self.report_lang.setCurrentIndex(max(0, self.report_lang.findData(self.settings["report.language"])))
        actions.addWidget(self.report_lang)
        describe = QPushButton("Описание")
        describe.clicked.connect(self.show_description)
        export = QPushButton("Экспорт .txt/.pdf")
        export.clicked.connect(self.export)
        try_button = QPushButton("Испытать шифр")
        try_button.setToolTip("Открыть шифр на вкладке «Испытать шифр».")
        try_button.clicked.connect(self.try_cipher)
        for widget in (describe, export, try_button):
            actions.addWidget(widget)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.layout_.addWidget(box, 3)
        self.show_empty()

    # --- загрузка
    def show_empty(self) -> None:
        self.view.blockSignals(True)
        self.view.clear()
        self.view.addItem("Все выбранные языки (по самому слабому)", None)
        self.view.blockSignals(False)
        self.best.setText("Здесь появятся шифры после прогона. Можно открыть и прежний прогон.")
        self.folder_button.setEnabled(False)

    def load_run(self, run_dir: str) -> bool:
        path = os.path.join(run_dir, "pareto.json")
        try:
            with open(path, encoding="utf-8") as f:
                self.summary = json.load(f)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Результаты", f"Не удалось прочитать {path}:\n{exc}")
            return False
        self.run_dir = run_dir
        s = self.summary
        hours = s.get("seconds", 0) / 3600
        self.run_label.setText(f"Прогон {s['run_id']}: режим {s['mode']}, языки {', '.join(s['languages'])}, "
                               f"поколений {s['generations']}, атак {s['attacks']}, время {fmt(hours, 1)} ч")
        self.view.blockSignals(True)
        self.view.clear()
        self.view.addItem("Все выбранные языки (по самому слабому)", None)
        for lang in s["languages"]:
            self.view.addItem(f"Только {LANGUAGE_NAMES[lang]}: что лучше для него", lang)
        self.view.blockSignals(False)
        self.folder_button.setEnabled(True)
        self.refresh()
        return True

    def choose_run(self) -> None:
        runs = [r for r in saved_runs() if r["finished"]]
        if not runs:
            folder = QFileDialog.getExistingDirectory(self, "Папка прогона")
            if folder:
                self.load_run(folder)
            return
        from PyQt6.QtWidgets import QInputDialog
        names = [r["name"] + f" ({', '.join(r['languages'])})" for r in runs]
        name, ok = QInputDialog.getItem(self, "Открыть прогон", "Законченные прогоны:", names, 0, False)
        if ok:
            self.load_run(runs[names.index(name)]["run_dir"])

    # --- таблица
    def refresh(self) -> None:
        if not self.summary:
            return
        lang = self.view.currentData()
        candidates = self.summary["candidates"]
        if lang is None:
            rows = [c for c in candidates if c["kind"] != "language_best"]
            rows += [c for c in candidates if c["kind"] == "language_best"]
            key = lambda c: c["strength"]
        else:
            rows = list(candidates)
            key = lambda c: c["strength_by_lang_eff"].get(lang, c["strength_by_lang"].get(lang, 0.0))
        seen, unique = set(), []
        for c in sorted(rows, key=lambda c: (-key(c), c["minutes"] or 1e9)):
            if c["genome"] not in seen:
                seen.add(c["genome"])
                unique.append(c)
        self.rows = unique
        langs = self.summary["languages"]
        headers = ["Имя", "Вид", "Стойкость"] + [LANGUAGE_NAMES[l][:3].capitalize() + "." for l in langs] + \
            ["Минут на 200 букв", "Ошибка портит", "Ключ, симв.", "Ключ, бит", "Взлом", "Провалены атаки",
             "Цепочка"]
        self.table.setSortingEnabled(False)
        self.table.clear()
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setRowCount(len(unique))
        for r, c in enumerate(unique):
            kind = KIND_TITLES.get(c["kind"], c["kind"])
            if c["kind"] == "language_best":
                kind += f" ({LANGUAGE_NAMES[c['best_for']]})"
            name = SortItem(c["name"])
            name.setData(Qt.ItemDataRole.UserRole, r)
            cells = [name, SortItem(kind), SortItem(fmt(key(c), 3), key(c))]
            cells += [SortItem(fmt(c["strength_by_lang"].get(l), 3), c["strength_by_lang"].get(l, 0.0))
                      for l in langs]
            text, sort_key = break_text(c, lang)
            failed = c["attacks_failed"] if lang is None else c.get("level3", {}).get(lang, {}).get("failed", [])
            spread = c.get("error_spread")
            cells += [SortItem(fmt(c["minutes"], 0), c["minutes"] or 1e9),
                      SortItem(f"{spread * 100:.0f}%" if spread is not None else "—", spread or 0),
                      SortItem(str(c["key_chars"] or "—"), c["key_chars"] or 0),
                      SortItem(fmt(c["key_bits"], 0), c["key_bits"] or 0),
                      SortItem(text, sort_key),
                      SortItem(", ".join(failed) if failed else "нет", len(failed)),
                      SortItem(chain_text(c["genome"]))]
            for col, item in enumerate(cells):
                self.table.setItem(r, col, item)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(len(headers) - 1, QHeaderView.ResizeMode.Stretch)
        self.table.setSortingEnabled(True)
        if unique:
            self.table.selectRow(0)
        self.show_best(lang)

    def show_best(self, lang: str | None) -> None:
        pool = [c for c in self.rows if c["kind"] != "benchmark"]
        if not pool:
            self.best.setText("Допустимых шифров не найдено: попробуйте больше поколений или мягче ограничения.")
            return
        c = pool[0]
        where = "для всех выбранных языков" if lang is None else f"для языка «{LANGUAGE_NAMES[lang]}»"
        strength = c["strength"] if lang is None else c["strength_by_lang_eff"].get(lang, 0.0)
        text, _ = break_text(c, lang)
        bench = [b for b in self.rows if b["kind"] == "benchmark"]
        best_bench = max(bench, key=lambda b: b["strength"] if lang is None
                         else b["strength_by_lang_eff"].get(lang, 0.0)) if bench else None
        line = (f"Лучше всего {where}: «{c['name']}» — стойкость {fmt(strength, 3)}, около "
                f"{fmt(c['minutes'], 0)} мин на 200 букв, взлом: {text}. Цепочка: {chain_text(c['genome'])}.")
        if best_bench:
            b_strength = best_bench["strength"] if lang is None else best_bench["strength_by_lang_eff"].get(lang, 0)
            line += f" Лучший эталон — «{best_bench['name']}», стойкость {fmt(b_strength, 3)}."
        line += " Это результат автоматических атак программы, а не доказательство стойкости."
        self.best.setText(line)

    def selected(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or not self.rows:
            QMessageBox.information(self, "Результаты", "Выберите шифр в таблице.")
            return None
        item = self.table.item(row, 0)
        return self.rows[item.data(Qt.ItemDataRole.UserRole)]

    # --- действия
    def show_description(self) -> None:
        candidate = self.selected()
        if candidate is None:
            return
        from app.report.describe import description_text
        lang = self.report_lang.currentData()
        try:
            text = description_text(candidate, self.summary, self.settings, lang)
        except Exception as exc:          # описание не должно ронять окно
            QMessageBox.warning(self, "Описание", f"Не удалось составить описание: {exc}")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Описание: {candidate['name']}")
        layout = QVBoxLayout(dialog)
        view = QPlainTextEdit(text)
        view.setReadOnly(True)
        font = QFont("Courier New")
        font.setStyleHint(QFont.StyleHint.Monospace)
        view.setFont(font)
        if lang == "he":
            view.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        layout.addWidget(view)
        dialog.resize(760, 640)
        dialog.exec()

    def export(self) -> None:
        candidate = self.selected()
        if candidate is None:
            return
        from app.report.describe import export_candidate
        lang = self.report_lang.currentData()
        folder = os.path.join(self.run_dir, "reports")
        try:
            files = export_candidate(candidate, self.summary, self.settings, lang, folder)
        except Exception as exc:
            QMessageBox.warning(self, "Экспорт", f"Не удалось сохранить описание: {exc}")
            return
        QMessageBox.information(self, "Экспорт", "Сохранено:\n" + "\n".join(files))
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def try_cipher(self) -> None:
        candidate = self.selected()
        if candidate is not None:
            self.runs.try_cipher.emit(candidate["genome"])

    def open_folder(self) -> None:
        if self.run_dir and os.path.isdir(self.run_dir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.run_dir))
