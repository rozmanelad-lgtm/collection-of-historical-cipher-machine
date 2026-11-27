"""Точка входа программы. Обычно её запускает start.py командой python -m app.main."""

from __future__ import annotations

import argparse
import faulthandler
import logging
import sys
import traceback
from pathlib import Path

if __package__ in (None, ""):   # запуск файлом: python app/main.py
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import APP_NAME, __version__, paths, resources  # noqa: E402

log = logging.getLogger("cipherforge")
_crash_log = None   # файл для faulthandler должен оставаться открытым


def setup_logging() -> None:
    """Журнал в logs/app.log и в консоль; аварийные падения — в logs/crash.log."""
    global _crash_log
    paths.ensure_runtime_dirs()
    handlers: list[logging.Handler] = [logging.FileHandler(paths.LOGS_DIR / "app.log", encoding="utf-8")]
    if sys.stderr is not None:   # у pythonw.exe (Windows-версия без консоли) stderr нет
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers)
    if _crash_log is None:
        _crash_log = open(paths.LOGS_DIR / "crash.log", "a", encoding="utf-8")
        faulthandler.enable(_crash_log)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="cipherforge", description=f"{APP_NAME} {__version__}")
    parser.add_argument("--quit-after", type=int, metavar="МС",
                        help="закрыть окно через столько миллисекунд (для автоматических проверок)")
    return parser.parse_args(argv)


def set_windows_app_id() -> None:
    """Своя группа на панели задач Windows (иначе окно сгруппируется как «Python»)."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CipherForge.App")
        except (AttributeError, OSError):
            pass


def install_excepthook() -> None:
    """Ошибка в обработчике окна не роняет программу: пишется в журнал и показывается."""
    def hook(exc_type, exc, tb):
        log.error("Необработанная ошибка:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
        try:
            from PyQt6.QtWidgets import QApplication, QMessageBox
            if QApplication.instance() is not None:
                QMessageBox.critical(None, APP_NAME, f"Непредвиденная ошибка:\n{exc}\n\n"
                                                     f"Подробности в logs/app.log")
        except Exception:   # окно ошибки не должно порождать новую ошибку
            pass
    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    setup_logging()
    paths.configure_numba_cache()
    log.info("Запуск %s %s, Python %s", APP_NAME, __version__, sys.version.split()[0])
    try:
        from PyQt6.QtCore import QTimer
        from PyQt6.QtGui import QIcon, QPixmap
        from PyQt6.QtWidgets import QApplication
    except ImportError as exc:
        log.error("Не удалось загрузить PyQt6: %s", exc)
        return 3

    from app.config.loader import Settings
    from app.gui.main_window import MainWindow, apply_font_size

    settings = Settings.load()
    set_windows_app_id()
    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    icon = QPixmap()
    icon.loadFromData(resources.resource_bytes("gui/icon.png"))
    app.setWindowIcon(QIcon(icon))
    app.setProperty("defaultPointSize", app.font().pointSize())
    install_excepthook()

    window = MainWindow(settings)
    if settings["ui.font_size"]:
        apply_font_size(settings["ui.font_size"])
    window.show()
    if args.quit_after:
        QTimer.singleShot(args.quit_after, app.quit)
    code = app.exec()
    log.info("Окно закрыто, код %s", code)
    return code


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()      # нужно для .exe (PyInstaller) с процессами-исполнителями
    sys.exit(main())
