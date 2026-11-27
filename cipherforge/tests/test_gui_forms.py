"""Формы настроек и вкладки этапа 2: ввод, проверка, сохранение, профили, корпуса."""

import json
import time

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QLineEdit, QSpinBox  # noqa: E402

from app.config.loader import Settings  # noqa: E402
from app.gui.main_window import MainWindow  # noqa: E402
from app.gui.settings_form import SettingsForm, SettingsHub  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def hub(qapp, tmp_path):
    return SettingsHub(Settings.load(user_dir=tmp_path))


def saved(tmp_path) -> dict:
    return json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["values"]


@pytest.mark.parametrize("tab", ["start", "methods", "attacks", "scoring", "genetics", "corpora", "results"])
def test_every_setting_of_the_tab_has_an_editor(hub, tab):
    form = SettingsForm(hub, tab)
    assert set(form.editors) == set(hub.settings.schema.keys_for(tab))


def test_spinbox_change_is_validated_and_saved(hub, tmp_path):
    form = SettingsForm(hub, "genetics")
    box = form.editors["ga.population"].widget
    assert isinstance(box, QSpinBox)
    box.setValue(48)
    box.editingFinished.emit()
    assert hub.settings["ga.population"] == 48 and saved(tmp_path)["ga.population"] == 48
    box.setValue(50)                      # не делится на 4
    box.editingFinished.emit()
    assert hub.settings["ga.population"] == 48
    assert form.editors["ga.population"].error


def test_list_and_optional_fields(hub):
    form = SettingsForm(hub, "attacks")
    line = form.editors["ladder.l3.text_lengths"].widget
    assert isinstance(line, QLineEdit) and line.text() == "100, 200, 400, 800, 1600"
    line.setText("150; 300 600")
    line.editingFinished.emit()
    assert hub.settings["ladder.l3.text_lengths"] == [150, 300, 600]
    line.setText("300, 100")              # не по возрастанию
    line.editingFinished.emit()
    assert hub.settings["ladder.l3.text_lengths"] == [150, 300, 600]
    methods = SettingsForm(hub, "methods")
    grid = methods.editors["grids.override.ru.polybius"].widget
    grid.setText("4×8")
    grid.editingFinished.emit()
    assert hub.settings["grids.override.ru.polybius"] == [4, 8]
    grid.setText("")
    grid.editingFinished.emit()
    assert hub.settings["grids.override.ru.polybius"] is None


def test_choice_and_multichoice(hub):
    form = SettingsForm(hub, "start")
    combo = form.editors["run.mode"].widget
    assert isinstance(combo, QComboBox)
    combo.setCurrentIndex(combo.findData("B"))
    combo.activated.emit(combo.currentIndex())
    assert hub.settings["run.mode"] == "B"
    checks = form.editors["run.languages"]._checks
    checks["en"].setChecked(False)
    checks["he"].setChecked(False)
    assert hub.settings["run.languages"] == ["ru"]
    checks["ru"].setChecked(False)        # ни одного языка нельзя
    assert hub.settings["run.languages"] == ["ru"]


def test_advanced_rows_are_hidden_until_toggled(hub):
    form = SettingsForm(hub, "genetics")
    label, widget, _layout = form.rows["ga.selection"]
    assert label.isHidden() and widget.isHidden()
    assert not form.rows["ga.population"][0].isHidden()
    hub.set("ui.show_advanced", True)
    assert not label.isHidden() and not widget.isHidden()
    corpora = SettingsForm(hub, "corpora")
    hub.set("ui.show_advanced", False)
    assert not corpora.empty_hint.isHidden()   # на «Корпусах» все настройки расширенные


def test_profile_and_reset_update_all_forms(qapp, tmp_path):
    window = MainWindow(Settings.load(user_dir=tmp_path))
    genetics = window.pages[4].form
    window.hub.apply_profile("fast")
    assert genetics.editors["ga.population"].widget.value() == 40
    window.hub.reset_all()
    assert genetics.editors["ga.population"].widget.value() == 100
    window.close()


def test_corpora_tab_shows_statistics(qapp, tmp_path):
    window = MainWindow(Settings.load(user_dir=tmp_path))
    window.show()
    window.tabs.setCurrentIndex(5)          # статистика строится при первом показе вкладки
    corpora = window.pages[5]
    deadline = time.time() + 60
    while time.time() < deadline and corpora.table.item(2, 5) is None:
        qapp.processEvents()
        time.sleep(0.05)
    assert corpora.table.item(0, 1).text() == "встроенный стартовый корпус"
    assert int(corpora.table.item(1, 2).text().replace(" ", "")) > 2_000_000
    window.close()


def test_bool_checkbox_saves(hub, tmp_path):
    form = SettingsForm(hub, "corpora")
    box = form.editors["text.ru_keep_yo"].widget
    assert isinstance(box, QCheckBox)
    box.setChecked(True)
    assert hub.settings["text.ru_keep_yo"] is True and saved(tmp_path)["text.ru_keep_yo"] is True


def test_try_tab_roundtrip_and_manual_key(qapp, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    window = MainWindow(Settings.load(user_dir=tmp_path))
    tab = window.pages[8]
    for index in range(tab.cipher.count() - 1):          # все эталоны
        tab.cipher.setCurrentIndex(index)
        tab.plain.setPlainText("Встреча завтра у моста в полдень")
        tab.encrypt()
        tab.plain.setPlainText("")
        tab.decrypt()
        assert tab.plain.toPlainText() == "ВСТРЕЧАЗАВТРАУМОСТАВПОЛДЕНЬ", tab.cipher.currentText()
    tab.chain.setText("A1(7)")
    tab.rebuild()
    tab.keys.item(0, 1).setText("ключевое слово: КРИПТОС")
    tab.plain.setPlainText("абв")
    tab.encrypt()
    assert tab.cipher_text.toPlainText() == "КРИ"            # смешанный алфавит начинается с ключа
    tab.keys.item(0, 1).setText("что-то не то")
    tab.encrypt()
    assert warnings and "ключевое слово" in warnings[-1]
    tab.chain.setText("A8(5)")                               # гамма на буквах — не годится
    tab.rebuild()
    assert "не годится" in tab.summary.text()
    window.close()
