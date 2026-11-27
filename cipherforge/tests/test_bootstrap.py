"""Запуск: функции start.py, start.bat/start.sh, requirements.txt, установленные библиотеки."""

import ast
import importlib
import importlib.util
import os
import re
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_start():
    spec = importlib.util.spec_from_file_location("start_script", ROOT / "start.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


start = _load_start()


# ------------------------------------------------------------------ версия Python

@pytest.mark.parametrize("version,bits,system,machine,expected", [
    ((3, 9, 18), 8, "Windows", "AMD64", "3.10 или новее"),
    ((3, 16, 0), 8, "Linux", "x86_64", "ещё не проверена"),
    ((3, 12, 1), 4, "Windows", "x86", "32-битный"),
    ((3, 14, 0), 8, "Darwin", "x86_64", "Intel"),
    ((3, 15, 1), 8, "Darwin", "x86_64", "Intel"),
    ((3, 15, 0, "beta", 4), 8, "Linux", "x86_64", "предварительная"),
    ((3, 14, 0, "candidate", 2), 8, "Windows", "AMD64", "предварительная"),
    ((3, 14, 1, "final", 0), 8, "Windows", "AMD64", None),
    ((3, 10, 0), 8, "Windows", "AMD64", None),
    ((3, 13, 9), 8, "Darwin", "x86_64", None),
    ((3, 14, 2), 8, "Darwin", "arm64", None),
    ((3, 15, 0), 8, "Linux", "x86_64", None),
])
def test_python_problem(version, bits, system, machine, expected):
    problem = start.python_problem(version, bits, system, machine)
    if expected is None:
        assert problem is None
    else:
        assert expected in problem and "python.org" in problem


def test_running_python_is_supported():
    import platform
    import struct
    assert start.python_problem(sys.version_info, struct.calcsize("P"),
                                platform.system(), platform.machine()) is None


def test_start_py_parses_with_old_python_grammar():
    """Даже старый Python должен прочитать start.py и показать сообщение о версии."""
    source = (ROOT / "start.py").read_text(encoding="utf-8")
    ast.parse(source, feature_version=(3, 7))


# ------------------------------------------------------------------ ошибки установки

PIP_OFFLINE = """WARNING: Retrying (Retry(total=4, connect=None, read=None)) after connection broken by
'NewConnectionError('<pip._vendor.urllib3.connection.HTTPSConnection object>: Failed to establish
a new connection: [Errno -3] Temporary failure in name resolution')': /simple/numpy/
ERROR: Could not find a version that satisfies the requirement numpy==2.2.6 (from versions: none)
ERROR: No matching distribution found for numpy==2.2.6"""
PIP_PROXY_BLOCKED = """WARNING: Retrying (Retry(total=0, connect=None, read=None, redirect=None, status=None)) after
connection broken by 'OSError('Tunnel connection failed: 403 Forbidden')': /simple/cffi/
ERROR: Could not find a version that satisfies the requirement cffi==2.1.1 (from versions: none)
ERROR: No matching distribution found for cffi==2.1.1"""
PIP_NO_WHEEL = """ERROR: Could not find a version that satisfies the requirement numba==0.62.1 (from versions: 0.1)
ERROR: No matching distribution found for numba==0.62.1"""
PIP_DISK = "ERROR: Could not install packages due to an OSError: [Errno 28] No space left on device"
PIP_LONG_PATH = ("ERROR: Could not install packages due to an OSError: [WinError 206] "
                 "The filename or extension is too long")


@pytest.mark.parametrize("text,kind", [
    (PIP_OFFLINE, "network"), (PIP_PROXY_BLOCKED, "network"), (PIP_NO_WHEEL, "platform"), (PIP_DISK, "disk"),
    (PIP_LONG_PATH, "long_path"), ("ERROR: что-то странное", "other"),
])
def test_pip_failures_are_recognised(text, kind):
    assert start.classify_pip_failure(text) == kind


def test_network_failure_message_is_clear():
    message = start.pip_failure_message(PIP_OFFLINE)
    assert "интернет" in message and "install.log" in message


def test_import_failure_message_mentions_linux_libraries(monkeypatch):
    monkeypatch.setattr(start.sys, "platform", "linux")
    message = start.import_failure_message(
        {"PyQt6.QtWidgets": "ImportError: libEGL.so.1: cannot open shared object file"})
    assert "libEGL.so.1" in message and "libegl1" in message and "libxcb-cursor0" in message


def test_windows_long_path_check():
    assert start.windows_long_path_problem("C:\\CipherForge", False) is None
    long_root = "C:\\Users\\Пользователь\\Downloads\\" + "x" * 90 + "\\cipherforge"
    assert "C:\\CipherForge" in start.windows_long_path_problem(long_root, False)
    assert start.windows_long_path_problem(long_root, True) is None


# ------------------------------------------------------------------ окружение

def test_venv_python_path():
    assert start.venv_python("V", True).endswith(os.path.join("Scripts", "python.exe"))
    assert start.venv_python("V", False).endswith(os.path.join("bin", "python"))


def test_needs_install_follows_requirements_hash(tmp_path):
    req = tmp_path / "requirements.txt"
    hash_file = tmp_path / ".installed_hash"
    req.write_text("numpy==2.2.6\n", encoding="utf-8")
    assert start.needs_install(str(hash_file), str(req))
    hash_file.write_text(start.file_hash(str(req)) + "\n", encoding="utf-8")
    assert not start.needs_install(str(hash_file), str(req))
    req.write_text("numpy==2.2.6\nnumba==0.62.1\n", encoding="utf-8")
    assert start.needs_install(str(hash_file), str(req))


def test_install_lock_blocks_second_window_and_expires(tmp_path):
    lock = tmp_path / ".install.lock"
    with start.InstallLock(str(lock)):
        with pytest.raises(start.LockBusy):
            with start.InstallLock(str(lock)):
                pass
    assert not lock.exists()
    lock.write_text("старый замок", encoding="utf-8")
    old = time.time() - start.LOCK_STALE_SECONDS - 60
    os.utime(lock, (old, old))
    with start.InstallLock(str(lock)):
        assert lock.exists()


def test_check_imports_reports_failures():
    failed = start.check_imports(sys.executable, ["json", "модуля_нет_xyz"])
    assert list(failed) == ["модуля_нет_xyz"]
    assert "ModuleNotFoundError" in failed["модуля_нет_xyz"]


@pytest.mark.parametrize("module", start.REQUIRED_MODULES)
def test_required_library_imports(module):
    """Все библиотеки из ТЗ установлены и загружаются (шаг 5 запуска)."""
    importlib.import_module(module)


def test_required_modules_cover_spec_libraries():
    spec_libraries = {"numpy", "numba", "deap", "matplotlib", "reportlab", "bidi", "fontTools",
                      "PyQt6.QtWidgets", "pytest"}
    assert spec_libraries <= set(start.REQUIRED_MODULES)


# ------------------------------------------------------------------ файлы запуска

def test_requirements_pin_exact_versions():
    lines = [line.split(";")[0].strip()
             for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    assert lines and all(re.fullmatch(r"[A-Za-z0-9_.\-]+==[0-9][0-9A-Za-z.]*", line) for line in lines)
    pinned = {line.split("==")[0].lower() for line in lines}
    for package in ("numpy", "numba", "deap", "matplotlib", "reportlab", "python-bidi",
                    "fonttools", "pyqt6", "pyqt6-qt6", "pytest"):
        assert package in pinned, package


def test_requirements_txt_includes_every_pin_from_requirements_in():
    def pins(name):
        result = set()
        for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].split(";")[0].strip()
            if "==" in line:
                result.add(line.lower())
        return result
    assert pins("requirements.in") <= pins("requirements.txt")


def test_start_bat():
    raw = (ROOT / "start.bat").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "BOM ломает первую строку в cmd.exe"
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b""), "нужны концы строк CRLF"
    text = raw.decode("utf-8")
    assert text.startswith("@echo off\r\nchcp 65001")
    assert text.index("py -%%V") < text.index("py -3 --version") < text.index("python --version")
    assert "start.py %*" in text and "pause" in text


def test_start_sh():
    path = ROOT / "start.sh"
    raw = path.read_bytes()
    assert raw.startswith(b"#!/bin/sh\n") and b"\r\n" not in raw
    assert "start.py" in raw.decode("utf-8")
    if os.name != "nt":
        assert os.access(path, os.X_OK), "start.sh должен быть исполняемым"
