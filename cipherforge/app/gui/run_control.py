"""Управление прогоном из окна: процесс-управляющий, команды и сообщения.

Окно опрашивает очередь сообщений по таймеру каждые 200 мс (SPEC.md,
раздел 19) и раздаёт их вкладкам сигналами. Процесс-управляющий не
«демонический»: ему нужен свой пул процессов-исполнителей.
"""

from __future__ import annotations

import json
import multiprocessing
import os
import queue
import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from app import paths
from app.evolve.engine import CHECKPOINT, new_run_dir
from app.evolve.runner import run_search

RUN_POLL_MS = 200
FINAL_MESSAGES = ("finished", "stopped", "error", "calibration_failed")


def run_info(run_dir: str) -> dict:
    """Что лежит в папке прогона: закончен ли, можно ли продолжить."""
    finished = os.path.exists(os.path.join(run_dir, "pareto.json"))
    resumable = os.path.exists(os.path.join(run_dir, CHECKPOINT)) and not finished
    mode, languages = "", []
    try:
        with open(os.path.join(run_dir, "settings_used.json"), encoding="utf-8") as f:
            used = json.load(f)
        mode, languages = used.get("mode", ""), used.get("languages", [])
    except (OSError, ValueError):
        pass
    return {"run_dir": run_dir, "finished": finished, "resumable": resumable, "mode": mode,
            "languages": languages, "name": os.path.basename(run_dir)}


def saved_runs() -> list[dict]:
    if not paths.RESULTS_DIR.is_dir():
        return []
    runs = [run_info(str(p)) for p in paths.RESULTS_DIR.iterdir() if p.is_dir()
            and (p / "settings_used.json").exists()]
    return sorted(runs, key=lambda r: r["name"], reverse=True)


class RunManager(QObject):
    """Один прогон за раз. Состояния: idle, running, paused, stopping."""

    message = pyqtSignal(str, object)          # вид сообщения, данные
    state_changed = pyqtSignal(str)
    ended = pyqtSignal(str, str)               # чем закончился, папка прогона
    show_results = pyqtSignal(str)             # открыть результаты прогона
    try_cipher = pyqtSignal(str)               # открыть шифр на вкладке «Испытать шифр»

    def __init__(self, settings, parent: QObject | None = None):
        super().__init__(parent)
        self.settings = settings
        self.process = None
        self.inbox = self.outbox = None
        self.run_dir = ""
        self.state = "idle"
        self.timer = QTimer(self)
        self.timer.setInterval(RUN_POLL_MS)
        self.timer.timeout.connect(self.poll)

    def set_state(self, state: str) -> None:
        self.state = state
        self.state_changed.emit(state)

    def active(self) -> bool:
        return self.process is not None

    def start_new(self) -> str:
        run_dir = new_run_dir(paths.RESULTS_DIR, self.settings["run.mode"])
        self.launch(run_dir, resume=False)
        return run_dir

    def resume_saved(self, run_dir: str) -> None:
        self.launch(run_dir, resume=True)

    def launch(self, run_dir: str, resume: bool) -> None:
        if self.active():
            raise RuntimeError("Прогон уже идёт")
        context = multiprocessing.get_context("spawn")
        self.inbox, self.outbox = context.Queue(), context.Queue()
        self.run_dir = run_dir
        self.process = context.Process(target=run_search, daemon=False,
                                       args=(str(self.settings.user_dir), self.settings.as_flat(), run_dir,
                                             resume, self.inbox, self.outbox))
        self.process.start()
        self.timer.start()
        self.set_state("running")

    def command(self, text: str) -> None:
        if self.active():
            self.inbox.put(text)

    def pause(self) -> None:
        self.command("pause")

    def resume(self) -> None:
        self.command("resume")

    def stop(self) -> None:
        if self.active():
            self.command("stop")
            self.set_state("stopping")

    def poll(self) -> None:
        if self.process is None:
            return
        while True:
            try:
                kind, payload = self.outbox.get_nowait()
            except queue.Empty:
                break
            except (EOFError, OSError):
                break
            if kind == "paused":
                self.set_state("paused")
            elif kind == "resumed":
                self.set_state("running")
            self.message.emit(kind, payload)
            if kind in FINAL_MESSAGES:
                self.finish(kind)
                return
        if self.process is not None and not self.process.is_alive():
            time.sleep(0.2)
            try:
                while True:
                    kind, payload = self.outbox.get_nowait()
                    self.message.emit(kind, payload)
                    if kind in FINAL_MESSAGES:
                        self.finish(kind)
                        return
            except (queue.Empty, EOFError, OSError):
                pass
            self.message.emit("error", f"Процесс прогона неожиданно завершился (код {self.process.exitcode}).")
            self.finish("error")

    def finish(self, kind: str) -> None:
        self.timer.stop()
        if self.process is not None:
            self.process.join(timeout=5)
            if self.process.is_alive():
                self.process.terminate()
        self.process = None
        run_dir = self.run_dir
        self.set_state("idle")
        self.ended.emit(kind, run_dir)

    def shutdown(self, wait_seconds: float = 20.0) -> None:
        """Закрытие окна: попросить остановиться (с сохранением), подождать, затем завершить."""
        if self.process is None:
            return
        self.command("stop")
        deadline = time.monotonic() + wait_seconds
        while self.process is not None and self.process.is_alive() and time.monotonic() < deadline:
            self.poll()
            time.sleep(0.1)
        if self.process is not None:
            if self.process.is_alive():
                self.process.terminate()
                self.process.join(timeout=3)
            self.timer.stop()
            self.process = None
