"""Вкладка «Испытать шифр» (SPEC.md, раздел 19, п. 9).

Выбор шифра (эталон, своя цепочка или найденный шифр), ключ (ввести или
«Новый ключ» — через модуль secrets), текст; «Зашифровать» и «Расшифровать»
с промежуточными результатами по этапам. «Проверить атаками» — все включённые
атаки на этот шифр (в отдельном процессе) и проверки C1–C6.
"""

from __future__ import annotations

import secrets

import numpy as np
from PyQt6.QtWidgets import (QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                             QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
                             QTableWidgetItem, QTabWidget, QVBoxLayout)

from app.core.alphabets import LANGUAGE_NAMES
from app.core.display import format_material, format_stream, parse_material, parse_stream, stage_title
from app.core.genome import OPS, Genome, GenomeError, Stage, build_pipeline, make_context
from app.core.normalize import clean, decode
from app.core import atoms
from app.core.ops_classic import classic
from app.evolve.benchmarks import BENCHMARKS
from app.gui.attack_views import AttackPanel
from app.gui.tab_base import InfoTab, note_label
from app.lang import registry

CUSTOM = "__custom__"


def secure_rng() -> np.random.Generator:
    """Генератор для настоящих ключей пользователю (SPEC.md, раздел 3: модуль secrets)."""
    return np.random.Generator(np.random.PCG64(secrets.randbits(128)))


class TryTab(InfoTab):
    key = "try"

    def build(self) -> None:
        self.pipeline = None
        self.materials: list[dict] = []
        box = QGroupBox("Шифр")
        grid = QGridLayout(box)
        self.language = QComboBox()
        for lang in ("en", "ru", "he"):
            self.language.addItem(LANGUAGE_NAMES[lang].capitalize(), lang)
        self.language.setCurrentIndex(1)
        self.cipher = QComboBox()
        for name, (title, genome) in BENCHMARKS.items():
            self.cipher.addItem(f"Эталон: {title}", genome.canonical())
        self.cipher.addItem("Своя цепочка (впишите ниже)", CUSTOM)
        self.chain = QLineEdit()
        self.chain.setToolTip("Цепочка этапов: операция(параметры) через «|», например A6(8)|A9(9).")
        self.add_op = QComboBox()
        for op in classic.CLASSIC_OPS + atoms.ATOM_OPS:
            self.add_op.addItem(f"{op} {OPS[op].names['ru']}", op)
        add_button = QPushButton("Добавить этап")
        add_button.clicked.connect(self.append_stage)
        apply_button = QPushButton("Применить цепочку")
        apply_button.clicked.connect(self.rebuild)
        grid.addWidget(QLabel("Язык:"), 0, 0)
        grid.addWidget(self.language, 0, 1)
        grid.addWidget(QLabel("Шифр:"), 0, 2)
        grid.addWidget(self.cipher, 0, 3, 1, 3)
        grid.addWidget(QLabel("Цепочка:"), 1, 0)
        grid.addWidget(self.chain, 1, 1, 1, 4)
        grid.addWidget(apply_button, 1, 5)
        grid.addWidget(QLabel("Добавить:"), 2, 0)
        grid.addWidget(self.add_op, 2, 1, 1, 4)
        grid.addWidget(add_button, 2, 5)
        self.summary = note_label("")
        grid.addWidget(self.summary, 3, 0, 1, 6)
        self.layout_.addWidget(box)

        keys_box = QGroupBox("Ключ (можно исправить вручную)")
        keys_layout = QVBoxLayout(keys_box)
        self.keys = QTableWidget(0, 2)
        self.keys.setHorizontalHeaderLabels(["Этап", "Что запомнить"])
        self.keys.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.keys.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.keys.verticalHeader().setVisible(False)
        keys_layout.addWidget(self.keys)
        new_key = QPushButton("Новый ключ")
        new_key.setToolTip("Случайный ключ (модуль secrets — годится для настоящих сообщений).")
        new_key.clicked.connect(self.new_key)
        keys_layout.addWidget(new_key)
        self.layout_.addWidget(keys_box)

        text_box = QGroupBox("Текст")
        text_layout = QGridLayout(text_box)
        self.plain = QPlainTextEdit()
        self.plain.setPlaceholderText("Открытый текст")
        self.cipher_text = QPlainTextEdit()
        self.cipher_text.setPlaceholderText("Шифртекст")
        encrypt = QPushButton("Зашифровать ↓")
        encrypt.clicked.connect(self.encrypt)
        decrypt = QPushButton("Расшифровать ↑")
        decrypt.clicked.connect(self.decrypt)
        self.steps = QPlainTextEdit()
        self.steps.setReadOnly(True)
        self.steps.setPlaceholderText("Промежуточные результаты по этапам")
        buttons = QHBoxLayout()
        buttons.addWidget(encrypt)
        buttons.addWidget(decrypt)
        buttons.addStretch(1)
        text_layout.addWidget(self.plain, 0, 0)
        text_layout.addLayout(buttons, 1, 0)
        text_layout.addWidget(self.cipher_text, 2, 0)
        self.side = QTabWidget()
        self.side.addTab(self.steps, "По этапам")
        self.attacks = AttackPanel(self.settings, self.current_chain)
        self.side.addTab(self.attacks, "Проверить атаками")
        text_layout.addWidget(self.side, 0, 1, 3, 1)
        text_layout.setColumnStretch(0, 1)
        text_layout.setColumnStretch(1, 1)
        self.layout_.addWidget(text_box, 1)

        self.cipher.currentIndexChanged.connect(self.preset_chosen)
        self.language.currentIndexChanged.connect(lambda _i: self.rebuild())
        self.preset_chosen()

    # --- выбор шифра
    def preset_chosen(self) -> None:
        value = self.cipher.currentData()
        if value != CUSTOM:
            self.chain.setText(value.split(":", 1)[1])
        self.rebuild()

    def load_genome(self, genome: Genome) -> None:
        """Показать шифр (например, найденный генетическим поиском)."""
        self.cipher.blockSignals(True)
        self.cipher.setCurrentIndex(self.cipher.findData(CUSTOM))
        self.cipher.blockSignals(False)
        self.chain.setText(genome.canonical().split(":", 1)[1])
        self.rebuild()

    def parsed(self) -> Genome:
        """Цепочка из поля; режим B, если в ней есть атомы."""
        body = self.chain.text().strip()
        mode = "B" if any(part.strip().startswith("B") for part in body.split("|")) else "A"
        return Genome.parse(f"{mode}:{body}")

    def current_chain(self) -> tuple[str, str] | None:
        """(цепочка, язык) для проверки атаками или None, если цепочка не годится."""
        if self.pipeline is None:
            return None
        return self.pipeline.genome.canonical(), self.language.currentData()

    def shutdown(self) -> None:
        self.attacks.shutdown()

    def append_stage(self) -> None:
        op = self.add_op.currentData()
        ctx = self.context()
        params = OPS[op].random_params(np.random.default_rng(), ctx)
        text = self.chain.text().strip()
        self.chain.setText((text + "|" if text else "") + Stage(op, params).label())
        self.cipher.setCurrentIndex(self.cipher.findData(CUSTOM))
        self.rebuild()

    def context(self):
        lang = self.language.currentData()
        _, model = registry.prepare(lang, self.settings)
        return make_context(lang, self.settings, model.unigram)

    def rebuild(self) -> None:
        try:
            genome = self.parsed()
            self.pipeline = build_pipeline(genome, self.context())
        except (GenomeError, ValueError, KeyError) as exc:
            self.pipeline = None
            self.summary.setText(f"Цепочка не годится: {exc}")
            self.keys.setRowCount(0)
            return
        p = self.pipeline
        prep, per_letter, growth = p.cost()
        minutes = (prep + per_letter * self.settings["cost.reference_length"]) \
            * self.settings["cost.seconds_per_op"] / 60
        self.summary.setText(
            "Этапы: " + " → ".join(stage_title(spec, stage.params)
                                   for spec, stage in zip(p.specs, p.genome.stages))
            + f"\nКлюч: около {p.keyspace_bits():.0f} бит, запоминать {p.material_chars()} символов; "
              f"вручную около {minutes:.0f} мин на {self.settings['cost.reference_length']} букв "
              f"(без учёта ошибок); шифртекст длиннее в {growth:.2f} раза.")
        self.new_key()

    # --- ключ
    def new_key(self) -> None:
        if self.pipeline is None:
            return
        _, self.materials = self.pipeline.random_key(secure_rng())
        self.keys.setRowCount(len(self.materials))
        for i, (spec, stage, material) in enumerate(zip(self.pipeline.specs, self.pipeline.genome.stages,
                                                        self.materials)):
            title = QTableWidgetItem(stage_title(spec, stage.params))
            title.setFlags(title.flags() & ~title.flags().ItemIsEditable)
            self.keys.setItem(i, 0, title)
            self.keys.setItem(i, 1, QTableWidgetItem(format_material(
                material, self.pipeline.ctx, self.pipeline.kinds[i], int(self.pipeline.sizes[i]))))

    def current_keys(self) -> np.ndarray:
        p = self.pipeline
        materials = []
        for i, template in enumerate(self.materials):
            text = self.keys.item(i, 1).text() if self.keys.item(i, 1) else ""
            try:
                materials.append(parse_material(text, template, p.ctx, p.kinds[i], int(p.sizes[i])))
            except ValueError as exc:
                raise ValueError(f"этап {i + 1}: {exc}") from exc
        return p.key_from_materials(materials)

    # --- зашифровка и расшифровка
    def encrypt(self) -> None:
        p = self.pipeline
        if p is None:
            return
        try:
            keys = self.current_keys()
        except ValueError as exc:
            QMessageBox.warning(self, "Ключ", str(exc))
            return
        plaintext = clean(self.plain.toPlainText(), p.ctx.alphabet)
        if len(plaintext) == 0:
            QMessageBox.information(self, "Текст", "Введите открытый текст на выбранном языке.")
            return
        steps = p.encrypt_steps(plaintext, keys)
        lines = [f"Открытый текст после очистки ({len(plaintext)}): {decode(plaintext, p.ctx.alphabet)}"]
        for i, (spec, stage) in enumerate(zip(p.specs, p.genome.stages)):
            shown = format_stream(steps[i + 1], p.ctx, p.kinds[i + 1], int(p.sizes[i + 1]))
            lines.append(f"\n{i + 1}. {stage_title(spec, stage.params)}\n{shown}")
        self.cipher_text.setPlainText(format_stream(steps[-1], p.ctx, p.kinds[-1], int(p.sizes[-1])))
        self.steps.setPlainText("\n".join(lines))

    def decrypt(self) -> None:
        p = self.pipeline
        if p is None:
            return
        try:
            keys = self.current_keys()
            ciphertext = parse_stream(self.cipher_text.toPlainText(), p.ctx, p.kinds[-1], int(p.sizes[-1]))
        except ValueError as exc:
            QMessageBox.warning(self, "Расшифровка", str(exc))
            return
        plaintext = p.decrypt(ciphertext, keys)
        text = format_stream(plaintext, p.ctx, "L", p.ctx.size)
        self.steps.setPlainText(f"Расшифровано ({len(plaintext)} символов):\n{text}")
        self.plain.setPlainText(text)
