"""Сборка установщика «ШифроКузни» для Windows — на Linux, без Windows.

Результат: dist/CipherForge-Setup-<версия>.exe — обычный установщик Windows.
Внутри: официальный Python для Windows (пакет python с nuget.org), все
библиотеки из requirements.txt (готовые сборки win_amd64), программа и
запускатель CipherForge.exe. На компьютере пользователя не нужны ни Python,
ни интернет, ни права администратора.

Что нужно на машине сборки (Ubuntu/Debian):
    sudo apt install nsis gcc-mingw-w64-x86-64 binutils-mingw-w64-x86-64
    pip install uv
Запуск из папки программы (интерпретатором из .venv: нужен Pillow для значка):
    .venv/bin/python packaging/windows/build_windows.py
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from email.parser import Parser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BUILD = ROOT / "build" / "windows"
DIST = ROOT / "dist"
DOWNLOADS = BUILD / "downloads"

PYTHON_VERSION = "3.13.17"   # официальный пакет python с nuget.org (автор — Python Software Foundation)
NUGET_PACKAGE = "https://api.nuget.org/v3-flatcontainer/python/{v}/python.{v}.nupkg"
NUGET_REGISTRATION = "https://api.nuget.org/v3/registration5-semver1/python/{v}.json"
MINGW = "x86_64-w64-mingw32-"

# Части PyQt6, которые нужны программе. Остальной Qt (QML, 3D, мультимедиа, браузер,
# Bluetooth и т. п.) удаляется — установщик становится в несколько раз меньше.
QT_MODULES = ("QtCore", "QtGui", "QtWidgets", "QtSvg", "QtSvgWidgets", "QtPrintSupport")
QT_PLUGIN_DIRS = ("platforms", "styles", "imageformats", "iconengines")
QT_PLUGIN_SKIP = ("qpdf.dll",)   # картинки из PDF не нужны, а тянут Qt6Pdf.dll
QT_TRANSLATIONS = ("qtbase_ru.qm", "qtbase_en.qm", "qtbase_he.qm")
# Системные библиотеки Windows: их в сборку не кладут, они есть в любой Windows 10/11.
SYSTEM_DLL = re.compile(
    r"^(api-ms-win-.*|ext-ms-.*|kernel32|kernelbase|user32|gdi32|gdiplus|advapi32|shell32|ole32|"
    r"oleaut32|comdlg32|comctl32|ws2_32|winmm|version|imm32|dwmapi|uxtheme|setupapi|netapi32|"
    r"userenv|wtsapi32|crypt32|bcrypt|ncrypt|secur32|iphlpapi|dnsapi|shlwapi|mpr|winspool\.drv|"
    r"d3d9|d3d11|d3d12|dxgi|dcomp|opengl32|glu32|dwrite|d2d1|authz|rpcrt4|msvcrt|ntdll|psapi|"
    r"dbghelp|powrprof|wintrust|cfgmgr32|hid|shcore|propsys|windowscodecs|msimg32|usp10|"
    r"normaliz|urlmon|wininet|winhttp|oleacc|combase|ucrtbase|mswsock|credui|dbgeng|"
    r"winmmbase|avrt|mfplat|ksuser|cabinet|wldap32|sspicli|icuuc|icuin|icu|uiautomationcore)\.dll$"
    r"|^winspool\.drv$",
    re.IGNORECASE)
# Необязательные режимы многопоточности numba (OpenMP и TBB): без этих библиотек
# numba сама переключается на встроенный режим workqueue.
OPTIONAL_DLL = {"vcomp140.dll", "tbb12.dll"}


def log(text: str = "") -> None:
    print(text, flush=True)


def run(cmd: list, **kwargs) -> subprocess.CompletedProcess:
    cmd = [str(part) for part in cmd]
    log("  $ " + " ".join(cmd))
    return subprocess.run(cmd, check=kwargs.pop("check", True), **kwargs)


def need_tools(installer: bool) -> None:
    tools = ["uv", MINGW + "gcc", MINGW + "windres", MINGW + "objdump"]
    if installer:
        tools.append("makensis")
    missing = [tool for tool in tools if shutil.which(tool) is None]
    if missing:
        sys.exit("Не хватает инструментов: " + ", ".join(missing) + "\n"
                 "Ubuntu/Debian: sudo apt install nsis gcc-mingw-w64-x86-64 "
                 "binutils-mingw-w64-x86-64; pip install uv")


def app_version() -> str:
    text = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__ = "([^"]+)"', text).group(1)


def version4(version: str) -> str:
    """«0.1.0» → «0.1.0.0» (Windows требует четыре числа)."""
    parts = [int(re.match(r"\d+", p).group()) for p in version.split(".")[:4]]
    return ".".join(str(p) for p in parts + [0] * (4 - len(parts)))


def tree_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def remove(path: Path) -> int:
    """Удаляет файл или папку внутри сборки; возвращает освобождённые байты."""
    if not path.exists():
        return 0
    size = tree_size(path)
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    return size


# ------------------------------------------------------------------ Python

def download(url: str, target: Path) -> Path:
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=300) as response, open(partial, "wb") as out:
        shutil.copyfileobj(response, out)
    partial.replace(target)
    return target


def fetch_python(version: str) -> Path:
    """Скачивает пакет python с nuget.org и сверяет SHA-512 с каталогом NuGet."""
    package = download(NUGET_PACKAGE.format(v=version), DOWNLOADS / f"python.{version}.nupkg")
    with urllib.request.urlopen(NUGET_REGISTRATION.format(v=version), timeout=60) as response:
        entry = json.load(response)["catalogEntry"]
    if isinstance(entry, str):
        with urllib.request.urlopen(entry, timeout=60) as response:
            entry = json.load(response)
    actual = base64.b64encode(hashlib.sha512(package.read_bytes()).digest()).decode()
    if entry.get("packageHashAlgorithm") != "SHA512" or actual != entry.get("packageHash"):
        package.unlink()
        sys.exit("Контрольная сумма пакета Python не совпала с nuget.org. "
                 "Файл удалён — запустите сборку снова.")
    log(f"  Python {version}: SHA-512 совпадает с nuget.org, автор: {entry.get('authors')}")
    return package


def make_runtime(package: Path, runtime: Path) -> None:
    """Распаковывает tools/ из пакета NuGet: это полный Python для Windows."""
    with zipfile.ZipFile(package) as archive:
        for member in archive.namelist():
            if not member.startswith("tools/") or member.endswith("/"):
                continue
            relative = Path(member[len("tools/"):])
            if ".." in relative.parts:
                sys.exit(f"Подозрительный путь в пакете Python: {member}")
            if relative.parts[0] in ("include", "libs"):   # нужны только для сборки расширений
                continue
            target = runtime / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def write_pth(runtime: Path, tag: str) -> None:
    """Файл ._pth включает изолированный режим: переменные окружения, реестр и
    пакеты пользователя не влияют на встроенный Python. «..» — папка программы."""
    lines = ["# CipherForge embedded Python: isolated mode, paths relative to this file.",
             "Lib", "DLLs", "Lib\\site-packages", "..", "import site", ""]
    (runtime / f"python{tag}._pth").write_text("\n".join(lines), encoding="ascii")


# ------------------------------------------------------------------ библиотеки

def install_libraries(site: Path, py_minor: str) -> None:
    run(["uv", "pip", "install", "--quiet", "--target", site,
         "--python-platform", "x86_64-pc-windows-msvc", "--python-version", py_minor,
         "--only-binary", ":all:", "-r", ROOT / "requirements.txt"])
    for name in ("bin", "Scripts"):   # консольные команды пакетов не нужны
        remove(site / name)


def pe_imports(path: Path) -> list[str]:
    """Имена DLL, которые импортирует файл PE (.exe, .dll, .pyd)."""
    out = subprocess.run([MINGW + "objdump", "-p", str(path)], capture_output=True,
                         text=True, errors="replace").stdout
    return re.findall(r"DLL Name: (\S+)", out)


def prune_qt(site: Path) -> int:
    """Оставляет из PyQt6 только нужные модули и все их зависимости."""
    pyqt = site / "PyQt6"
    qt = pyqt / "Qt6"
    freed = remove(qt / "qml") + remove(qt / "qsci")
    for item in (qt / "plugins").iterdir():
        if item.name not in QT_PLUGIN_DIRS:
            freed += remove(item)
    for name in QT_PLUGIN_SKIP:
        for item in (qt / "plugins").rglob(name):
            freed += remove(item)
    for item in (qt / "translations").iterdir():
        if item.name not in QT_TRANSLATIONS:
            freed += remove(item)
    keep = {f"{module}.pyd" for module in QT_MODULES}
    for item in pyqt.glob("*.pyd"):
        if not item.name.startswith("sip.") and item.name not in keep:
            freed += remove(item) + remove(pyqt / f"{item.stem}.pyi")

    # Какие DLL из Qt6/bin действительно нужны: замыкание по таблицам импорта.
    available = {p.name.lower(): p for p in (qt / "bin").glob("*.dll")}
    queue = list(pyqt.glob("*.pyd")) + list((qt / "plugins").rglob("*.dll"))
    needed: set[str] = set()
    while queue:
        for name in pe_imports(queue.pop()):
            key = name.lower()
            if key in available and key not in needed:
                needed.add(key)
                queue.append(available[key])
    for key, path in available.items():
        if key not in needed and not key.startswith(("msvcp", "vcruntime", "concrt")):
            freed += remove(path)
    return freed


def prune_tests(site: Path) -> int:
    """Папки tests внутри библиотек программе не нужны."""
    freed = 0
    for path in sorted(site.rglob("tests"), key=lambda p: -len(p.parts)):
        if path.is_dir() and path.parent != site:
            freed += remove(path)
    return freed


def unresolved_imports(stage: Path) -> list[str]:
    """Проверка сборки: каждая DLL/pyd должна находить свои зависимости."""
    binaries = [p for p in stage.rglob("*") if p.suffix.lower() in (".dll", ".pyd", ".exe")]
    local = {p.name.lower() for p in binaries}
    problems = []
    for path in binaries:
        for name in pe_imports(path):
            if name.lower() not in local and not SYSTEM_DLL.match(name) and name.lower() not in OPTIONAL_DLL:
                problems.append(f"{path.relative_to(stage)} → {name}")
    return problems


# ------------------------------------------------------------------ программа

APP_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "settings.json", "settings.broken-*.json",
                                    "custom", ".tmp-*")


def license_of(dist_info: Path) -> str:
    meta = Parser().parsestr((dist_info / "METADATA").read_text(encoding="utf-8", errors="replace"))
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or []
                   if c.startswith("License ::")]
    if classifiers:
        return ", ".join(classifiers)
    text = (meta.get("License") or "").strip().splitlines()
    return text[0][:80] if text else "см. файлы лицензии в dist-info"


def write_licenses(stage: Path, version: str, python_version: str) -> None:
    site = stage / "runtime" / "Lib" / "site-packages"
    rows = []
    for dist_info in sorted(site.glob("*.dist-info"), key=lambda p: p.name.lower()):
        name, _, ver = dist_info.name[:-len(".dist-info")].partition("-")
        rows.append(f"  {name} {ver} — {license_of(dist_info)}")
    text = "\n".join([
        f"ШифроКузня (CipherForge) {version}",
        "",
        "В программу входят открытые компоненты:",
        f"  Python {python_version} — лицензия PSF (runtime\\LICENSE.txt)",
        "  Qt 6 (внутри PyQt6) — LGPL v3",
        *rows,
        "",
        "PyQt6 распространяется по лицензии GPL v3, поэтому программа тоже открыта:",
        "её исходный код на Python лежит в папке app.",
        "Полные тексты лицензий библиотек — в папках runtime\\Lib\\site-packages\\*.dist-info.",
        "",
    ])
    (stage / "LICENSES.txt").write_text(text.replace("\n", "\r\n"), encoding="utf-8-sig")


def copy_program(stage: Path, version: str, python_version: str) -> None:
    shutil.copytree(ROOT / "app", stage / "app", ignore=APP_IGNORE)
    readme = (ROOT / "README_RU.md").read_text(encoding="utf-8")
    (stage / "README_RU.md").write_text(readme, encoding="utf-8")
    write_licenses(stage, version, python_version)


def compile_bytecode(stage: Path, py_minor: str) -> None:
    """Заранее компилирует .py в .pyc, чтобы первый запуск был быстрым."""
    if f"{sys.version_info[0]}.{sys.version_info[1]}" != py_minor:
        log(f"  пропускаю: сборка запущена не на Python {py_minor}")
        return
    result = run([sys.executable, "-m", "compileall", "-q", "-j", "0",
                  "--invalidation-mode", "unchecked-hash", stage / "runtime" / "Lib", stage / "app"],
                 check=False, capture_output=True, text=True)
    failed = [line for line in result.stdout.splitlines() if line.startswith("***")]
    if failed:
        log(f"  не скомпилировано файлов: {len(failed)} (не страшно, скомпилируются при запуске)")


# ------------------------------------------------------------------ запускатель и установщик

MANIFEST = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity type="win32" name="CipherForge.Launcher" version="{v4}" processorArchitecture="amd64"/>
  <description>ШифроКузня</description>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security><requestedPrivileges>
      <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
    </requestedPrivileges></security>
  </trustInfo>
  <dependency><dependentAssembly>
    <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0"
                      processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>
  </dependentAssembly></dependency>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
    <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
  </windowsSettings></application>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application>
    <supportedOS Id="{{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}}"/>
  </application></compatibility>
</assembly>
"""

RESOURCES = """#include <windows.h>
1 ICON "{icon}"
1 24 "{manifest}"
1 VERSIONINFO
FILEVERSION {vc}
PRODUCTVERSION {vc}
FILEOS VOS_NT_WINDOWS32
FILETYPE VFT_APP
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "041904B0"
    BEGIN
      VALUE "FileDescription", "ШифроКузня — поиск ручных шифров"
      VALUE "FileVersion", "{v}"
      VALUE "InternalName", "CipherForge"
      VALUE "OriginalFilename", "CipherForge.exe"
      VALUE "ProductName", "ШифроКузня (CipherForge)"
      VALUE "ProductVersion", "{v}"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x419, 1200
  END
END
"""


def make_icon(target: Path) -> None:
    from PIL import Image
    image = Image.open(ROOT / "app" / "gui" / "icon.png").convert("RGBA")
    image.save(target, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def build_launcher(work: Path, stage: Path, version: str, icon: Path) -> None:
    v4 = version4(version)
    manifest = work / "launcher.manifest"
    manifest.write_text(MANIFEST.format(v4=v4), encoding="utf-8")
    rc = work / "launcher.rc"
    rc.write_text(RESOURCES.format(icon=icon.as_posix(), manifest=manifest.as_posix(),
                                   vc=v4.replace(".", ","), v=version), encoding="utf-8")
    res = work / "launcher_res.o"
    run([MINGW + "windres", "--codepage=65001", "-O", "coff", "-i", rc, "-o", res])
    run([MINGW + "gcc", "-municode", "-mwindows", "-O2", "-s", "-static", "-Wall", "-Wextra",
         "-o", stage / "CipherForge.exe", HERE / "launcher.c", res])


def nsis_path(relative: Path) -> str:
    return "$INSTDIR\\" + "\\".join(relative.parts)


def write_uninstall_list(stage: Path, target: Path) -> None:
    """Макросы для установщика: что удалять при обновлении и при удалении программы.
    Удаляются только файлы, которые ставит установщик, — файлы пользователя остаются."""
    app = stage / "app"
    lines = ["!macro REMOVE_PROGRAM_CODE"]
    for folder in sorted(p for p in app.iterdir() if p.is_dir() and p.name != "config"):
        lines.append(f'  RMDir /r "{nsis_path(folder.relative_to(stage))}"')
    lines += ['  RMDir /r "$INSTDIR\\app\\__pycache__"',
              '  Delete "$INSTDIR\\app\\*.py"',
              '  RMDir /r "$INSTDIR\\app\\config\\__pycache__"']
    for path in sorted((app / "config").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            lines.append(f'  Delete "{nsis_path(path.relative_to(stage))}"')
    lines += ["!macroend", "", "!macro REMOVE_PROGRAM_FILES"]
    others = sorted(p for p in stage.rglob("*")
                    if p.is_file() and p.relative_to(stage).parts[0] not in ("runtime", "app"))
    lines += [f'  Delete "{nsis_path(p.relative_to(stage))}"' for p in others]
    folders = {p.parent.relative_to(stage) for p in others if p.parent != stage}
    folders |= {Path("app/config/profiles"), Path("app/config"), Path("app"), Path("docs")}
    for folder in sorted(folders, key=lambda p: -len(p.parts)):
        lines.append(f'  RMDir "{nsis_path(folder)}"')
    lines += ["!macroend", ""]
    target.write_text("\n".join(lines), encoding="utf-8")


def make_installer(work: Path, stage: Path, version: str, icon: Path) -> Path:
    uninstall_list = work / "uninstall_files.nsh"
    write_uninstall_list(stage, uninstall_list)
    DIST.mkdir(parents=True, exist_ok=True)
    out = DIST / f"CipherForge-Setup-{version}.exe"
    run(["makensis", "-V2", "-INPUTCHARSET", "UTF8",
         f"-DVERSION={version}", f"-DVERSION4={version4(version)}", f"-DPAYLOAD={stage}",
         f"-DOUTFILE={out}", f"-DICON={icon}", f"-DSIZE_KB={tree_size(stage) // 1024}",
         f"-DUNINSTALL_LIST={uninstall_list}", HERE / "installer.nsi"])
    return out


# ------------------------------------------------------------------ сборка целиком

def main() -> int:
    parser = argparse.ArgumentParser(description="Сборка установщика ШифроКузни для Windows")
    parser.add_argument("--python", default=PYTHON_VERSION, help="версия Python для Windows (NuGet)")
    parser.add_argument("--no-installer", action="store_true", help="собрать только папку программы")
    args = parser.parse_args()
    need_tools(installer=not args.no_installer)

    version = app_version()
    py_minor = ".".join(args.python.split(".")[:2])
    tag = py_minor.replace(".", "")
    stage = BUILD / "CipherForge"
    work = BUILD / "work"
    for folder in (stage, work):
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
    runtime = stage / "runtime"
    site = runtime / "Lib" / "site-packages"

    log(f"1/8 Python {args.python} для Windows")
    make_runtime(fetch_python(args.python), runtime)
    write_pth(runtime, tag)
    log("2/8 Библиотеки (готовые сборки win_amd64)")
    install_libraries(site, py_minor)
    log("3/8 Убираю лишнее")
    freed = prune_qt(site) + prune_tests(site)
    log(f"  освобождено {freed / 2**20:.0f} МБ")
    log("4/8 Программа")
    copy_program(stage, version, args.python)
    log("5/8 Байт-код")
    compile_bytecode(stage, py_minor)
    log("6/8 Запускатель CipherForge.exe")
    icon = work / "cipherforge.ico"
    make_icon(icon)
    build_launcher(work, stage, version, icon)
    log("7/8 Проверка зависимостей DLL")
    problems = unresolved_imports(stage)
    for problem in problems:
        log(f"  ? {problem}")
    log("  все зависимости на месте" if not problems else f"  неизвестных зависимостей: {len(problems)}")
    log(f"  размер программы: {tree_size(stage) / 2**20:.0f} МБ")
    if args.no_installer:
        log(f"Готово: {stage}")
        return 0
    log("8/8 Установщик")
    out = make_installer(work, stage, version, icon)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    log(f"Готово: {out} ({out.stat().st_size / 2**20:.0f} МБ)\n  SHA-256: {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
