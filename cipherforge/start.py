#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Запуск «ШифроКузни» (CipherForge).

Что делает этот файл, по порядку:
  1. Проверяет Python: нужна обычная (не тестовая) версия от 3.10 до 3.15, 64-битная.
  2. Создаёт виртуальное окружение .venv в папке программы (один раз).
  3. Ставит библиотеки из requirements.txt в .venv. Только если их ещё нет
     или requirements.txt изменился: его хеш сравнивается с .venv/.installed_hash.
     Журнал установки виден в этом окне и сохраняется в logs/install.log.
  4. Проверяет, что все библиотеки импортируются.
  5. Запускает программу (app/main.py) интерпретатором из .venv.

Ничего не ставится глобально, права администратора не нужны.
После первой установки интернет не нужен.

Однофайловая версия (dist/cipherforge-<версия>.py) содержит этот же файл
внутри и выполняет его при запуске двойным щелчком: своя папка .venv рядом
с файлом, список библиотек — встроенный, запускается сам этот файл.

В файле только стандартная библиотека и простой синтаксис: даже старый
Python должен дойти до понятного сообщения о версии.
"""

import hashlib
import json
import os
import platform
import struct
import subprocess
import sys
import time

MIN_PYTHON = (3, 10)
MAX_PYTHON = (3, 15)            # для более новых библиотеки ещё не проверены
INTEL_MAC_MAX_PYTHON = (3, 13)  # на Mac с Intel numba собрана только до 3.13

ROOT = os.path.dirname(os.path.abspath(__file__))
VENV_DIR = os.path.join(ROOT, ".venv")
REQUIREMENTS = os.path.join(ROOT, "requirements.txt")
HASH_FILE = os.path.join(VENV_DIR, ".installed_hash")
LOCK_FILE = os.path.join(ROOT, ".install.lock")
LOG_DIR = os.path.join(ROOT, "logs")
INSTALL_LOG = os.path.join(LOG_DIR, "install.log")
LOCK_STALE_SECONDS = 3 * 3600   # замок старше трёх часов считаем брошенным

# Чем запускать программу из .venv: python + APP_COMMAND + аргументы.
# Однофайловая версия подставляет сюда путь к самой себе.
APP_COMMAND = ["-m", "app.main"]
# Метка для запущенной программы: «библиотеки уже проверены, ставить ничего не надо».
CHILD_ENV = "CIPHERFORGE_CHILD"

# Что должно импортироваться после установки.
REQUIRED_MODULES = ["numpy", "numba", "deap", "matplotlib", "reportlab",
                    "bidi", "fontTools", "PyQt6.QtWidgets", "pytest"]

# Самый длинный путь внутри .venv (от папки программы) в Windows, с запасом.
# Нужен, чтобы заранее предупредить о лимите Windows в 260 символов.
LONGEST_VENV_PATH = 150
WINDOWS_MAX_PATH = 259

PYTHON_URL = "https://www.python.org/downloads/"
VC_REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
LINUX_QT_HINT = (
    "В Linux окну Qt нужны системные библиотеки. В Ubuntu/Debian:\n"
    "  sudo apt install libegl1 libgl1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 \\\n"
    "                   libxcb-keysyms1 libxcb-shape0 libfontconfig1 libdbus-1-3\n"
    "В других дистрибутивах пакеты называются похоже."
)

NETWORK_MARKERS = (
    "NewConnectionError", "Failed to establish a new connection",
    "NameResolutionError", "Failed to resolve",
    "Temporary failure in name resolution", "Name or service not known",
    "getaddrinfo failed", "nodename nor servname", "ConnectTimeoutError",
    "ReadTimeoutError", "Connection refused", "Connection reset",
    "ConnectionResetError", "Network is unreachable", "No route to host",
    "ProxyError", "Tunnel connection failed", "connection broken by",
    "SSLError", "CERTIFICATE_VERIFY_FAILED", "timed out",
)
PLATFORM_MARKERS = ("No matching distribution found",
                    "Could not find a version that satisfies")
DISK_MARKERS = ("No space left on device", "[Errno 28]", "There is not enough space")
LONG_PATH_MARKERS = ("WinError 206", "filename or extension is too long",
                     "Windows Long Path support")


class LockBusy(Exception):
    """Установка уже идёт в другом окне."""


def say(text=""):
    print(text, flush=True)


def banner(text):
    say()
    say("=" * 72)
    say(text)
    say("=" * 72)


def version_str(version):
    return "%d.%d" % (version[0], version[1])


# --------------------------------------------------------------- проверки

def python_problem(version, pointer_bytes, system, machine):
    """Почему этот Python не подходит, или None, если подходит."""
    found = version_str(version)
    if tuple(version[:2]) < MIN_PYTHON:
        return ("Нужен Python 3.10 или новее, а запущен %s.\n"
                "Установите свежий Python с %s и запустите программу снова."
                % (found, PYTHON_URL))
    if tuple(version[:2]) > MAX_PYTHON:
        return ("Запущен Python %s. С ним программа ещё не проверена: для него пока нет\n"
                "готовых сборок нужных библиотек. Установите Python 3.13 или 3.14\n"
                "(можно рядом с текущим) с %s и запустите программу снова."
                % (found, PYTHON_URL))
    release = version[3] if len(version) > 3 else "final"
    if release != "final":
        return ("Запущена предварительная (тестовая) версия Python %s (%s). Для неё нет\n"
                "всех готовых библиотек. Установите обычную версию Python 3.13 или 3.14\n"
                "с %s и запустите программу снова." % (found, release, PYTHON_URL))
    if pointer_bytes != 8:
        return ("Этот Python 32-битный, а библиотекам numba и PyQt6 нужен 64-битный.\n"
                "Установите 64-битный Python с %s\n"
                "(в Windows это «Windows installer (64-bit)»)." % PYTHON_URL)
    if (system == "Darwin" and machine == "x86_64"
            and tuple(version[:2]) > INTEL_MAC_MAX_PYTHON):
        return ("На Mac с процессором Intel библиотека numba есть только для Python до 3.13,\n"
                "а запущен %s. Установите Python 3.13 с %s\n"
                "и запустите программу снова." % (found, PYTHON_URL))
    return None


def windows_long_path_problem(root, long_paths_enabled):
    """Предупреждение о слишком длинном пути к папке программы (только Windows)."""
    if long_paths_enabled:
        return None
    if len(root) + 1 + LONGEST_VENV_PATH <= WINDOWS_MAX_PATH:
        return None
    return ("Путь к папке программы слишком длинный (%d символов). Windows не даст\n"
            "установить библиотеки: внутри .venv получатся пути длиннее 260 символов.\n"
            "Перенесите папку программы ближе к корню диска, например в C:\\CipherForge,\n"
            "и запустите программу оттуда." % len(root))


def windows_long_paths_enabled():
    """Включена ли в Windows поддержка длинных путей (LongPathsEnabled)."""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"SYSTEM\CurrentControlSet\Control\FileSystem")
        value, _ = winreg.QueryValueEx(key, "LongPathsEnabled")
        return bool(value)
    except (ImportError, OSError):
        return False


def classify_pip_failure(text):
    """Грубо определяет причину ошибки pip: network, disk, long_path, platform, other."""
    if any(marker in text for marker in NETWORK_MARKERS):
        return "network"
    if any(marker in text for marker in DISK_MARKERS):
        return "disk"
    if any(marker in text for marker in LONG_PATH_MARKERS):
        return "long_path"
    if any(marker in text for marker in PLATFORM_MARKERS):
        return "platform"
    return "other"


def pip_failure_message(text):
    kind = classify_pip_failure(text)
    log_hint = "Подробности в журнале: %s" % INSTALL_LOG
    if kind == "network":
        return ("Не удалось скачать библиотеки: похоже, нет подключения к интернету\n"
                "(или его блокирует прокси, антивирус или брандмауэр).\n"
                "Подключитесь к интернету и запустите программу снова.\n"
                "Интернет нужен только для этой первой установки.\n" + log_hint)
    if kind == "disk":
        return ("Не хватает места на диске. Для библиотек нужно около 1 ГБ свободного места.\n"
                "Освободите место и запустите программу снова.\n" + log_hint)
    if kind == "long_path":
        return windows_long_path_problem(ROOT, False) or (
            "Windows не смогла создать слишком длинные пути внутри .venv.\n"
            "Перенесите папку программы ближе к корню диска (например, C:\\CipherForge).\n"
            + log_hint)
    if kind == "platform":
        return ("Для этого компьютера не нашлось готовых сборок библиотек.\n"
                "Нужны: 64-битный Python 3.10–3.15 и Windows 10+, macOS 13+ "
                "или Linux x86_64 с glibc 2.34+.\n"
                "Сейчас: Python %s, %s %s.\n%s"
                % (version_str(sys.version_info), platform.system(),
                   platform.machine(), log_hint))
    return ("Установка библиотек не удалась.\n" + log_hint + "\n"
            "Если ошибка повторяется, удалите папку .venv и запустите программу снова.")


def import_failure_message(failed):
    lines = ["Библиотеки установлены, но не все загружаются:"]
    for name in sorted(failed):
        lines.append("  %s — %s" % (name, failed[name]))
    lines.append("")
    if any(name.startswith("PyQt6") for name in failed):
        if sys.platform.startswith("linux"):
            lines.append(LINUX_QT_HINT)
        elif os.name == "nt":
            lines.append("Если сказано «DLL load failed», установите Microsoft Visual C++ "
                         "Redistributable (x64):\n  " + VC_REDIST_URL)
    lines.append("Журнал установки: %s" % INSTALL_LOG)
    lines.append("Если не помогает, удалите папку .venv и запустите программу снова.")
    return "\n".join(lines)


def app_failure_message(code):
    lines = ["Программа завершилась с ошибкой (код %s)." % code,
             "Журнал программы: %s" % os.path.join(LOG_DIR, "app.log")]
    if sys.platform.startswith("linux"):
        lines.append("Если выше есть сообщения про «xcb» или «platform plugin»:")
        lines.append(LINUX_QT_HINT)
    return "\n".join(lines)


# --------------------------------------------------------------- окружение

def venv_python(venv_dir, windows):
    if windows:
        return os.path.join(venv_dir, "Scripts", "python.exe")
    return os.path.join(venv_dir, "bin", "python")


def file_hash(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def needs_install(hash_file, requirements):
    try:
        with open(hash_file, "r", encoding="utf-8") as f:
            saved = f.read().strip()
    except OSError:
        return True
    return saved != file_hash(requirements)


def clean_env(extra=None):
    """Окружение для дочерних процессов без чужих PYTHONHOME/PYTHONPATH."""
    env = dict(os.environ)
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


def pip_env():
    # PIP_USER=0 — на случай pip.conf с «user = true»: в .venv это ломает установку.
    return clean_env({"PIP_USER": "0", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                      "PIP_NO_INPUT": "1"})


def venv_version(python):
    """Версия Python в .venv или None, если он не запускается."""
    if not os.path.isfile(python):
        return None
    try:
        proc = subprocess.run(
            [python, "-c", "import sys; print('%d %d' % sys.version_info[:2])"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env(), timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        major, minor = proc.stdout.decode("ascii", "replace").split()
        return int(major), int(minor)
    except ValueError:
        return None


def venv_usable(python):
    version = venv_version(python)
    return version is not None and MIN_PYTHON <= version <= MAX_PYTHON


def append_log(text):
    with open(INSTALL_LOG, "a", encoding="utf-8") as log:
        log.write(text.rstrip("\n") + "\n")


def run_logged(cmd, log):
    """Запускает команду, показывает её вывод в окне и пишет в журнал."""
    log.write("$ " + " ".join(cmd) + "\n")
    log.flush()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            env=pip_env(), cwd=ROOT)
    lines = []
    for raw in iter(proc.stdout.readline, b""):
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        say("  " + line)
        log.write(line + "\n")
        log.flush()
        lines.append(line)
    proc.wait()
    return proc.returncode, "\n".join(lines)


def create_venv(clear):
    cmd = [sys.executable, "-m", "venv"]
    if clear:
        cmd.append("--clear")
    cmd.append(VENV_DIR)
    say("Создаю виртуальное окружение .venv …")
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=clean_env())
    text = proc.stdout.decode("utf-8", "replace")
    append_log("$ " + " ".join(cmd) + "\n" + text)
    if proc.returncode == 0:
        return None
    if "ensurepip" in text:
        return ("Не удалось создать окружение: в этом Python нет модуля ensurepip.\n"
                "В Ubuntu/Debian поставьте пакет python3-venv для вашей версии Python,\n"
                "например:  sudo apt install python%s-venv\n"
                "и запустите программу снова.\n\nСообщение Python:\n%s"
                % (version_str(sys.version_info), text.strip()))
    return "Не удалось создать окружение .venv:\n%s\nЖурнал: %s" % (text.strip(), INSTALL_LOG)


def install(python):
    say("Ставлю библиотеки в папку .venv (только при первом запуске")
    say("или после обновления списка библиотек). Нужен интернет: скачивается")
    say("около 200 МБ, это может занять несколько минут. Журнал: logs/install.log")
    say()
    with open(INSTALL_LOG, "a", encoding="utf-8") as log:
        log.write("\n===== %s | Python %s | %s %s =====\n" % (
            time.strftime("%Y-%m-%d %H:%M:%S"), platform.python_version(),
            platform.system(), platform.machine()))
        say("Обновляю pip …")
        # Ошибка здесь не страшна: подойдёт и встроенный pip.
        run_logged([python, "-m", "pip", "install", "--upgrade", "pip"], log)
        say()
        say("Ставлю библиотеки …")
        code, text = run_logged([python, "-m", "pip", "install", "--only-binary=:all:",
                                 "-r", REQUIREMENTS], log)
    if code != 0:
        return pip_failure_message(text)
    return None


CHECK_CODE = (
    "import importlib, json\n"
    "failed = {}\n"
    "for name in %r:\n"
    "    try:\n"
    "        importlib.import_module(name)\n"
    "    except Exception as exc:\n"
    "        failed[name] = '%%s: %%s' %% (type(exc).__name__, exc)\n"
    "print(json.dumps(failed, ensure_ascii=True))\n"
)


def check_imports(python, modules):
    """Импортирует модули в .venv. Возвращает {модуль: ошибка} для неудачных."""
    try:
        proc = subprocess.run([python, "-c", CHECK_CODE % (list(modules),)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=clean_env(), timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"python": str(exc)}
    out = proc.stdout.decode("utf-8", "replace").strip().splitlines()
    try:
        return json.loads(out[-1])
    except (ValueError, IndexError):
        err = proc.stderr.decode("utf-8", "replace").strip()
        return {"python": err[-2000:] or "код %s" % proc.returncode}


class InstallLock(object):
    """Не даёт двум окнам ставить библиотеки одновременно."""

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - os.path.getmtime(self.path)
                except OSError:
                    continue
                if age < LOCK_STALE_SECONDS:
                    raise LockBusy()
                os.remove(self.path)
                continue
            with os.fdopen(fd, "w") as f:
                f.write("%d %s\n" % (os.getpid(), time.strftime("%Y-%m-%d %H:%M:%S")))
            return self
        raise LockBusy()

    def __exit__(self, *exc):
        try:
            os.remove(self.path)
        except OSError:
            pass
        return False


def prepare_environment(python):
    """Создаёт/чинит .venv, ставит и проверяет библиотеки. Ошибка — текстом, иначе None."""
    if not venv_usable(python):
        clear = os.path.isdir(VENV_DIR)
        if clear:
            say("Папка .venv повреждена или создана другой версией Python — создаю заново.")
        error = create_venv(clear)
        if error:
            return error
        if not venv_usable(python):
            return ("Окружение .venv создано, но не запускается.\n"
                    "Удалите папку .venv и запустите программу снова. Журнал: %s"
                    % INSTALL_LOG)
    if needs_install(HASH_FILE, REQUIREMENTS):
        error = install(python)
        if error:
            return error
    say()
    say("Проверяю, что библиотеки загружаются …")
    failed = check_imports(python, REQUIRED_MODULES)
    if failed:
        return import_failure_message(failed)
    with open(HASH_FILE, "w", encoding="utf-8") as f:
        f.write(file_hash(REQUIREMENTS) + "\n")
    say("Библиотеки установлены и проверены. Дальше интернет не нужен.")
    return None


def launch(python, args):
    say("Открываю окно программы. Это окно не закрывайте: в нём видны сообщения программы.")
    try:
        return subprocess.call([python] + APP_COMMAND + list(args), cwd=ROOT,
                               env=clean_env({"PYTHONUTF8": "1", CHILD_ENV: "1"}))
    except KeyboardInterrupt:
        return 130


def has_console():
    try:
        return sys.stdin is not None and sys.stdout is not None and sys.stdin.isatty()
    except (AttributeError, ValueError, OSError):
        return False


def message_box(text):
    """Окно с сообщением в Windows — когда консоли нет (запуск через pythonw)."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "ШифроКузня", 0x10)
        except (AttributeError, OSError, ImportError):
            pass


def pause_before_exit():
    """При запуске двойным щелчком (без start.bat) окно иначе закроется раньше, чем
    человек прочитает сообщение."""
    if os.name == "nt" and not os.environ.get("CIPHERFORGE_LAUNCHER") and has_console():
        try:
            input("Нажмите Enter, чтобы закрыть окно…")
        except (EOFError, KeyboardInterrupt):
            pass


def fail(message):
    banner("Запустить программу не получилось")
    say(message)
    say()
    if os.name == "nt" and not has_console():
        message_box(message)
    else:
        pause_before_exit()
    return 1


def safe_output():
    """Сообщения по-русски не должны ронять установщик, если вывод идёт не в окно
    консоли, а в файл или канал со старой кодировкой."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    safe_output()
    say("ШифроКузня — запуск (Python %s, %s %s)" % (
        platform.python_version(), platform.system(), platform.machine()))

    problem = python_problem(sys.version_info, struct.calcsize("P"),
                             platform.system(), platform.machine())
    if problem:
        return fail(problem)
    if not os.path.isfile(REQUIREMENTS):
        return fail("Не найден список библиотек: %s" % REQUIREMENTS)
    os.makedirs(LOG_DIR, exist_ok=True)

    python = venv_python(VENV_DIR, os.name == "nt")
    if not venv_usable(python) or needs_install(HASH_FILE, REQUIREMENTS):
        if os.name == "nt":
            problem = windows_long_path_problem(ROOT, windows_long_paths_enabled())
            if problem:
                return fail(problem)
        try:
            with InstallLock(LOCK_FILE):
                error = prepare_environment(python)
        except LockBusy:
            return fail("Установка уже идёт в другом окне. Дождитесь, пока она закончится,\n"
                        "и запустите программу снова. (Если другого окна нет, удалите файл\n"
                        "%s)" % LOCK_FILE)
        except KeyboardInterrupt:
            return fail("Установка прервана. Запустите программу снова — она продолжится.")
        if error:
            return fail(error)
    else:
        failed = check_imports(python, REQUIRED_MODULES)
        if failed:
            return fail(import_failure_message(failed))

    code = launch(python, args)
    if code not in (0, 130):
        banner("Программа завершилась с ошибкой")
        say(app_failure_message(code))
        say()
        pause_before_exit()
    return code


if __name__ == "__main__":
    sys.exit(main())
