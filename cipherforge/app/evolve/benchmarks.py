"""Эталоны (SPEC.md, раздел 16): известные классические шифры для сравнения.

Оцениваются тем же оценщиком, что и найденные шифры, показываются в отчёте
рядом с финалистами и (по настройке) засевают начальную популяцию.
"""

from __future__ import annotations

from app.core.genome import Genome, Stage

BENCHMARKS: dict[str, tuple[str, Genome]] = {
    "simple": ("Простая замена", Genome((Stage("A1", (8,)),))),
    "vigenere": ("Виженер", Genome((Stage("A2", (0, 7)),))),
    "double_columnar": ("Двойная перестановка по столбцам",
                        Genome((Stage("A9", (8,)), Stage("A9", (10,))))),
    "adfgvx": ("ADFGVX-подобный (Полибий + перестановка)",
               Genome((Stage("A5", (8,)), Stage("A9", (9,))))),
    "vic": ("VIC-подобный (таблица с пропусками, две перестановки, индикатор)",
            Genome((Stage("A6", (8,)), Stage("A9", (9,)), Stage("A10", (11,)), Stage("A14", (5,))))),
}
