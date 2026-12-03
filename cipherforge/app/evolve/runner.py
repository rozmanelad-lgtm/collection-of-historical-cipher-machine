"""Прогон в отдельном процессе-управляющем (SPEC.md, разделы 18–19).

Окно программы запускает этот процесс и общается с ним двумя очередями:
команды окна («pause», «resume», «stop») и сообщения окну (ход прогона,
журнал, итоги). Управляющий сам держит пул процессов-исполнителей, поэтому
окно никогда не зависает. Остановка сохраняет прогресс: прогон можно
продолжить кнопкой «Открыть сохранённый прогон».
"""

from __future__ import annotations

import os
import queue
import time
import traceback

import numpy as np

from app import paths
from app.config.loader import Settings
from app.report.describe import export_candidate
from app.evolve.engine import (Engine, StopRun, load_checkpoint, new_run_dir, prepare_run,
                               write_settings_used)


def run_settings(user_dir: str, values: dict) -> Settings:
    settings = Settings.load(user_dir)
    settings.update(values)
    return settings


def run_search(user_dir: str, values: dict, run_dir: str, resume: bool, inbox, outbox) -> None:
    """Точка входа процесса-управляющего."""
    paths.configure_numba_cache()

    def report(kind: str, payload=None) -> None:
        outbox.put((kind, payload))

    holder = {"engine": None, "paused": False, "since": 0.0}

    def control() -> None:
        while True:
            try:
                command = inbox.get(timeout=0.5) if holder["paused"] else inbox.get_nowait()
            except queue.Empty:
                if holder["paused"]:
                    continue
                return
            if command == "stop":
                raise StopRun()
            if command == "pause" and not holder["paused"]:
                holder["paused"], holder["since"] = True, time.monotonic()
                report("paused")
            elif command == "resume" and holder["paused"]:
                holder["paused"] = False
                if holder["engine"] is not None:                # пауза не считается временем работы
                    holder["engine"].started += time.monotonic() - holder["since"]
                report("resumed")

    try:
        if resume:
            saved = load_checkpoint(run_dir)
            settings = run_settings(user_dir, saved["values"])   # настройки прогона не меняются
            state = saved["state"]
            report("started", {"run_dir": run_dir, "resume": True})
        else:
            settings = run_settings(user_dir, values)
            state = None
            os.makedirs(run_dir, exist_ok=True)
            os.makedirs(os.path.join(run_dir, "reports"), exist_ok=True)
            report("started", {"run_dir": run_dir, "resume": False})
            rng = np.random.default_rng()
            if not prepare_run(settings, run_dir, report, rng):
                report("calibration_failed", {"run_dir": run_dir})
                return
        engine = Engine(settings, run_dir, user_dir, report, control, state=state)
        holder["engine"] = engine
        if not resume:
            write_settings_used(run_dir, settings, engine.state["seed"], engine.state["seeds"])
        report("status", "Поиск шифров…")
        summary = engine.run()
        report("status", "Описания финалистов…")
        written = write_reports(run_dir, summary, settings)
        report("finished", {"run_dir": run_dir, "reports": written,
                            "finalists": sum(c["kind"] == "finalist" for c in summary["candidates"])})
    except StopRun:
        report("stopped", {"run_dir": run_dir})
    except Exception:
        report("error", traceback.format_exc())


def write_reports(run_dir: str, summary: dict, settings) -> int:
    """Описания финалистов и лучших для языков на языке из настроек (.txt и .pdf)."""
    count = 0
    for candidate in summary["candidates"]:
        if candidate["kind"] == "benchmark":
            continue
        try:
            export_candidate(candidate, summary, settings, settings["report.language"],
                             os.path.join(run_dir, "reports"))
            count += 1
        except Exception:                      # описание не должно ронять готовый прогон
            with open(os.path.join(run_dir, "log.txt"), "a", encoding="utf-8") as f:
                f.write("Не удалось создать описание " + candidate["genome"] + ":\n" + traceback.format_exc())
    return count


def fresh_run_dir(settings) -> str:
    return new_run_dir(paths.RESULTS_DIR, settings["run.mode"])
