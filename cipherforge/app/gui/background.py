"""Расчёты в отдельном процессе (SPEC.md, раздел 19): окно не зависает.

Задача запускается в новом процессе способом spawn (одинаково на Windows,
macOS и Linux) и сообщает о ходе работы через очередь; окно опрашивает
очередь по таймеру каждые 200 мс. Задача — функция верхнего уровня модуля
(её можно передать в другой процесс) с последним аргументом progress.
"""

from __future__ import annotations

import multiprocessing
import queue
import traceback

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

POLL_MS = 200


def process_entry(job, args: tuple, channel) -> None:
    """Начало работы процесса-исполнителя: запуск задачи и отправка результата."""
    def progress(done: int, total: int, text: str) -> None:
        channel.put(("progress", int(done), int(total), str(text)))

    try:
        channel.put(("done", job(*args, progress=progress)))
    except BaseException:                       # любая ошибка задачи — в окно, а не в пустоту
        channel.put(("error", traceback.format_exc()))


class ProcessTask(QObject):
    """Одна задача в отдельном процессе. Сигналы приходят в потоке окна."""

    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, job, args: tuple = (), parent: QObject | None = None):
        super().__init__(parent)
        context = multiprocessing.get_context("spawn")
        self.channel = context.Queue()
        self.process = context.Process(target=process_entry, args=(job, tuple(args), self.channel),
                                       daemon=True)
        self.timer = QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self.poll)
        self.active = False

    def start(self) -> None:
        self.active = True
        self.process.start()
        self.timer.start()

    def poll(self) -> None:
        alive = self.process.is_alive()
        while self.active:
            try:
                message = self.channel.get(timeout=0.5) if not alive else self.channel.get_nowait()
            except queue.Empty:
                break
            if message[0] == "progress":
                self.progress.emit(*message[1:])
            elif message[0] == "done":
                self._stop()
                self.finished.emit(message[1])
            else:
                self._stop()
                self.failed.emit(message[1])
        if self.active and not alive:
            self._stop()
            self.failed.emit(f"Процесс расчёта неожиданно завершился (код {self.process.exitcode}).")

    def _stop(self) -> None:
        self.active = False
        self.timer.stop()
        self.process.join(timeout=2)

    def cancel(self) -> None:
        """Остановить расчёт (результат не нужен)."""
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(timeout=2)
        self.active = False
        self.timer.stop()
