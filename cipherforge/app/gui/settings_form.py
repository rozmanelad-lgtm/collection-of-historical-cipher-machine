"""Формы настроек, построенные по app/config/schema.json.

Для каждой настройки — подходящее поле ввода, подпись и всплывающая подсказка
(что она значит, разумный диапазон, значение по умолчанию). Ввод проверяется,
ошибка подсвечивается. Изменения сразу сохраняются в settings.json.
Расширенные настройки видны, только если включён флажок «Показывать
расширенные настройки» (он общий для всех вкладок).
"""

from __future__ import annotations

import re

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QPushButton, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

from app.config.loader import Settings, SettingsError
from app.i18n import lookup, setting_label, setting_tip, t

INT_WIDGET_MAX = 2**31 - 1
ERROR_STYLE = "border: 2px solid #d9534f;"


class SettingsHub(QObject):
    """Общая точка для всех вкладок: изменение настроек, сохранение, сигналы."""

    changed = pyqtSignal(str)            # ключ изменённой настройки
    advanced_toggled = pyqtSignal(bool)
    reset = pyqtSignal()                 # все значения сменились (профиль, сброс)
    message = pyqtSignal(str)            # текст для строки состояния

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.runs = None                 # управление прогоном (его ставит главное окно)

    def set(self, key: str, value) -> str | None:
        """Ставит значение. Возвращает текст ошибки или None."""
        try:
            self.settings.set(key, value)
        except SettingsError as exc:
            self.message.emit(str(exc))
            return str(exc)
        self.settings.save()
        self.changed.emit(key)
        if key == "ui.show_advanced":
            self.advanced_toggled.emit(bool(value))
        return None

    def apply_profile(self, name: str) -> None:
        self.settings.apply_profile(name)
        self.settings.save()
        self.reset.emit()

    def reset_all(self) -> None:
        self.settings.reset_to_defaults()
        self.settings.save()
        self.reset.emit()
        self.advanced_toggled.emit(self.settings["ui.show_advanced"])


def format_value(spec: dict, value) -> str:
    """Значение для показа человеку (подсказки, поля-строки)."""
    if value is None:
        return "авто"
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, float):
        return f"{value:g}".replace(".", ",")
    return str(value)


def parse_int_list(text: str) -> list[int]:
    parts = [p for p in re.split(r"[\s,;×xх*]+", text.strip()) if p]
    return [int(p) for p in parts]


class Editor:
    """Поле ввода одной настройки: виджет, чтение и запись значения."""

    def __init__(self, form: "SettingsForm", key: str):
        self.form, self.key = form, key
        self.spec = form.hub.settings.schema.spec(key)
        self.widget = self._make()
        self.load()
        tip = setting_tip(key)
        default = format_value(self.spec, form.hub.settings.default(key))
        level = t("levels", self.spec["level"])
        self.widget.setToolTip(f"{tip}\n\nПо умолчанию: {default}. Настройка: {level.lower()}.")

    # --- создание
    def _make(self) -> QWidget:
        kind = self.spec["type"]
        if kind == "bool":
            box = QCheckBox()
            box.toggled.connect(lambda checked: self.commit(checked))
            return box
        if kind == "int" and self.spec["max"] <= INT_WIDGET_MAX:
            box = QSpinBox()
            box.setRange(self.spec["min"], self.spec["max"])
            box.setSingleStep(self.spec.get("multiple_of", 1))
            box.setGroupSeparatorShown(True)
            box.editingFinished.connect(lambda: self.commit(box.value()))
            return box
        if kind == "float":
            box = QDoubleSpinBox()
            step = self.spec.get("step", 0.1)
            decimals = max(1, len(f"{step:g}".split(".")[1]) if "." in f"{step:g}" else 1)
            box.setDecimals(min(decimals + 1, 4))
            box.setRange(self.spec["min"], self.spec["max"])
            box.setSingleStep(step)
            box.editingFinished.connect(lambda: self.commit(round(box.value(), 6)))
            return box
        if kind == "choice":
            box = QComboBox()
            for value in self.spec["choices"]:
                box.addItem(lookup("choices", self.key, value, default=value), value)
            box.activated.connect(lambda _i: self.commit(box.currentData()))
            return box
        if kind == "multichoice":
            holder = QWidget()
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            self._checks = {}
            for value in self.spec["choices"]:
                check = QCheckBox(lookup("choices", self.key, value, default=value))
                check.toggled.connect(lambda _c: self.commit(
                    [v for v, c in self._checks.items() if c.isChecked()]))
                self._checks[value] = check
                row.addWidget(check)
            row.addStretch(1)
            return holder
        if kind == "source_list":
            button = QPushButton()
            button.clicked.connect(self.edit_sources)
            return button
        line = QLineEdit()                      # int (большие), списки, необязательные, строки
        if kind in ("optional_int", "optional_int_list"):
            line.setPlaceholderText("авто")
        line.editingFinished.connect(lambda: self.commit_text(line.text()))
        return line

    # --- чтение и запись
    def value(self):
        return self.form.hub.settings[self.key]

    def load(self) -> None:
        value, kind, w = self.value(), self.spec["type"], self.widget
        w.blockSignals(True)
        try:
            if kind == "bool":
                w.setChecked(value)
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
                w.setValue(value)
            elif kind == "choice":
                w.setCurrentIndex(max(0, w.findData(value)))
            elif kind == "multichoice":
                for v, check in self._checks.items():
                    check.blockSignals(True)
                    check.setChecked(v in value)
                    check.blockSignals(False)
            elif kind == "source_list":
                w.setText(f"Изменить список… (источников: {len(value)})")
            elif value is None:
                w.setText("")
            elif isinstance(value, list):
                w.setText(", ".join(str(v) for v in value))
            else:
                w.setText(str(value))
        finally:
            w.blockSignals(False)
        self.mark_error(None)

    def commit_text(self, text: str) -> None:
        kind = self.spec["type"]
        try:
            if kind == "int":
                value = int(text.replace(" ", "").replace(" ", ""))
            elif kind == "int_list":
                value = parse_int_list(text)
            elif kind == "optional_int":
                value = int(text) if text.strip() else None
            elif kind == "optional_int_list":
                value = parse_int_list(text) if text.strip() else None
            else:
                value = text
        except ValueError:
            self.mark_error("Не понимаю число. Пример правильного ввода: "
                            + format_value(self.spec, self.form.hub.settings.default(self.key)))
            return
        self.commit(value)

    def commit(self, value) -> None:
        if value == self.value():
            self.mark_error(None)
            return
        error = self.form.hub.set(self.key, value)
        self.mark_error(error)
        if error is None and self.spec["type"] in ("int_list", "optional_int_list", "string"):
            self.load()

    def mark_error(self, error: str | None) -> None:
        self.widget.setStyleSheet(ERROR_STYLE if error else "")
        self.error = error

    def edit_sources(self) -> None:
        dialog = SourcesDialog(self.value(), self.widget)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            error = self.form.hub.set(self.key, dialog.sources())
            if error:
                self.form.hub.message.emit(error)
            self.load()


class SourcesDialog(QDialog):
    """Список источников для кнопки «Скачать корпус» (адрес https, язык, лицензия, название)."""

    COLUMNS = ("title", "lang", "license", "url")
    HEADERS = ("Название", "Язык (en/ru/he)", "Лицензия", "Адрес (https://…)")

    def __init__(self, sources: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle(setting_label("corpus.sources"))
        self.resize(900, 500)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(len(sources), len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for row, source in enumerate(sources):
            for col, name in enumerate(self.COLUMNS):
                self.table.setItem(row, col, QTableWidgetItem(source.get(name, "")))
        layout.addWidget(self.table)
        row = QHBoxLayout()
        add, remove = QPushButton("Добавить строку"), QPushButton("Удалить выбранную")
        add.clicked.connect(lambda: self.table.insertRow(self.table.rowCount()))
        remove.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def sources(self) -> list[dict]:
        result = []
        for row in range(self.table.rowCount()):
            item = {name: (self.table.item(row, col).text().strip() if self.table.item(row, col) else "")
                    for col, name in enumerate(self.COLUMNS)}
            if any(item.values()):
                result.append(item)
        return result


class SettingsForm(QWidget):
    """Все настройки одной вкладки, по группам из schema.json."""

    def __init__(self, hub: SettingsHub, tab: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.hub, self.tab = hub, tab
        self.editors: dict[str, Editor] = {}
        self.rows: dict[str, tuple[QLabel, QWidget, QFormLayout]] = {}
        self.groups: dict[str, QGroupBox] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.advanced = QCheckBox(setting_label("ui.show_advanced"))
        self.advanced.setToolTip(setting_tip("ui.show_advanced"))
        self.advanced.toggled.connect(lambda checked: hub.set("ui.show_advanced", checked))
        if tab != "start":           # на «Старте» этот флажок и так есть в форме
            outer.addWidget(self.advanced)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self.body_layout = QVBoxLayout(body)
        self.empty_hint = QLabel("Все настройки этой вкладки — расширенные: их значения по умолчанию "
                                 "уже рабочие. Чтобы увидеть их, включите флажок "
                                 "«Показывать расширенные настройки».")
        self.empty_hint.setWordWrap(True)
        self.body_layout.addWidget(self.empty_hint)
        schema = hub.settings.schema
        for key in schema.keys_for(tab):
            group = schema.spec(key)["group"]
            if group not in self.groups:
                box = QGroupBox(t("groups", group))
                box.setLayout(QFormLayout())
                self.groups[group] = box
                self.body_layout.addWidget(box)
            layout = self.groups[group].layout()
            editor = Editor(self, key)
            label = QLabel(setting_label(key))
            label.setToolTip(editor.widget.toolTip())
            layout.addRow(label, editor.widget)
            self.editors[key] = editor
            self.rows[key] = (label, editor.widget, layout)
        self.body_layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        hub.advanced_toggled.connect(self.update_visibility)
        hub.reset.connect(self.reload)
        hub.changed.connect(self._external_change)
        self.reload()

    def reload(self) -> None:
        for editor in self.editors.values():
            editor.load()
        self.update_visibility(self.hub.settings["ui.show_advanced"])

    def _external_change(self, key: str) -> None:
        """Настройку изменили в другом месте (другая вкладка, профиль) — показать новое значение."""
        if key in self.editors:
            self.editors[key].load()

    def update_visibility(self, show_advanced: bool) -> None:
        self.advanced.blockSignals(True)
        self.advanced.setChecked(show_advanced)
        self.advanced.blockSignals(False)
        visible_groups = set()
        for key, (label, widget, layout) in self.rows.items():
            visible = show_advanced or self.hub.settings.schema.spec(key)["level"] == "basic"
            layout.setRowVisible(label, visible)
            if visible:
                visible_groups.add(self.hub.settings.schema.spec(key)["group"])
        for group, box in self.groups.items():
            box.setVisible(group in visible_groups)
        self.empty_hint.setVisible(not visible_groups)

    def visible_keys(self) -> list[str]:
        show = self.hub.settings["ui.show_advanced"]
        return [k for k in self.editors if show or self.hub.settings.schema.spec(k)["level"] == "basic"]
