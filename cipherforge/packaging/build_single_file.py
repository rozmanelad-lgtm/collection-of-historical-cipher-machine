"""Склеивает программу в один файл dist/cipherforge.py.

В файл входят все модули пакета app и встроенные файлы программы (значения по
умолчанию, схема настроек, профили, строки интерфейса, значок), так что рядом
ничего класть не нужно. Файлы пользователя (config/settings.json, журналы,
результаты, корпуса) программа создаёт рядом с cipherforge.py, а если файл
превратить в .exe — рядом с .exe.

Запуск из папки программы:
    .venv/bin/python packaging/build_single_file.py
Рядом кладётся и значок cipherforge.ico (для PyInstaller --icon), если есть Pillow.

Как склеивается:
  * порядок модулей — по их импортам друг из друга;
  * импорты внутри пакета (from app... import ...) убираются: в одном файле все
    имена общие; обращения вида paths.ROOT превращаются в ROOT;
  * app/resources.py заменяется встроенными данными;
  * если два модуля определяют одно и то же имя, сборка останавливается:
    в одном файле одно молча затёрло бы другое.
"""

from __future__ import annotations

import ast
import base64
import io
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
DIST = ROOT / "dist"
RESOURCES_MODULE = "app.resources"
ALLOWED_DUPLICATES = {"log"}          # у каждого модуля свой журнал; в одном файле — общий
USER_FILE_PATTERNS = ("settings.json", "settings.broken-*.json", ".tmp-*")


class BuildError(Exception):
    pass


# ------------------------------------------------------------------ модули

class Module:
    def __init__(self, name: str, path: Path):
        self.name = name
        self.path = path
        self.source = path.read_text(encoding="utf-8")
        self.tree = ast.parse(self.source, filename=str(path))
        self.deps: set[str] = set()
        self.aliases: set[str] = set()        # имена, под которыми импортированы модули пакета
        self.drop: list[tuple[int, int, int]] = []   # (первая строка, последняя строка, отступ)
        self.hoisted: list[ast.stmt] = []            # внешние импорты верхнего уровня (уходят в шапку)


def module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def discover() -> dict[str, Module]:
    modules = {}
    for path in sorted(APP.rglob("*.py")):
        if "__pycache__" not in path.parts:
            modules[module_name(path)] = Module(module_name(path), path)
    return modules


def analyse(module: Module, known: set[str]) -> None:
    """Зависимости внутри пакета, строки импортов для удаления, псевдонимы модулей."""
    for node in ast.walk(module.tree):
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "app" for a in node.names):
            raise BuildError(f"{module.path}: используйте «from app... import ...», а не «import app...»")
        if not isinstance(node, ast.ImportFrom) or node.level or not node.module:
            continue
        if node.module.split(".")[0] != "app":
            continue
        for alias in node.names:
            submodule = f"{node.module}.{alias.name}"
            if submodule in known:                     # импортирован модуль: from app import paths
                module.deps.add(submodule)
                module.aliases.add(alias.asname or alias.name)
            else:                                      # импортировано имя из модуля
                if node.module not in known:
                    raise BuildError(f"{module.path}: неизвестный модуль {node.module}")
                module.deps.add(node.module)
                if alias.asname and alias.asname != alias.name:
                    raise BuildError(f"{module.path}: переименование «as» при склейке не поддерживается")
        module.drop.append((node.lineno, node.end_lineno, node.col_offset))
    for node in module.tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            module.drop.append((node.lineno, node.end_lineno, 0))
        elif isinstance(node, ast.Import) or (isinstance(node, ast.ImportFrom) and not node.level
                                               and (node.module or "").split(".")[0] != "app"):
            module.hoisted.append(node)                              # общий блок импортов в начале
            module.drop.append((node.lineno, node.end_lineno, 0))
        elif isinstance(node, ast.If) and "__package__" in ast.unparse(node.test):
            module.drop.append((node.lineno, node.end_lineno, 0))   # sys.path для запуска файлом
        elif (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
              and isinstance(node.value.value, str) and node is module.tree.body[0]):
            module.drop.append((node.lineno, node.end_lineno, 0))   # строка документации модуля
    module.deps.discard(module.name)


def top_level_names(module: Module) -> tuple[set[str], set[str]]:
    """Имена, которые модуль определяет, и имена, которые он импортирует извне."""
    defined, imported = set(), set()
    for node in module.tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        defined.add(sub.id)
        elif isinstance(node, ast.Import):
            imported |= {(a.asname or a.name).split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] not in ("app", "__future__"):
            imported |= {a.asname or a.name for a in node.names}
    return defined, imported


def check_collisions(modules: list[Module]) -> None:
    owner: dict[str, str] = {}
    problems = []
    for module in modules:
        defined, _ = top_level_names(module)
        for name in defined - ALLOWED_DUPLICATES:
            if name in owner:
                problems.append(f"«{name}» определено и в {owner[name]}, и в {module.name}")
            owner[name] = module.name
    for module in modules:
        _, imported = top_level_names(module)
        for name in imported:
            if name in owner and owner[name] != module.name:
                problems.append(f"«{name}» из {owner[name]} совпадает с импортом в {module.name}")
    if problems:
        raise BuildError("Совпадение имён между модулями:\n  " + "\n  ".join(problems))


def ordered(modules: dict[str, Module]) -> list[Module]:
    """Порядок, в котором каждый модуль идёт после тех, от кого зависит."""
    result, done, visiting = [], set(), set()

    def visit(name: str) -> None:
        if name in done:
            return
        if name in visiting:
            raise BuildError(f"Циклический импорт через {name}")
        visiting.add(name)
        for dep in sorted(modules[name].deps):
            visit(dep)
        visiting.discard(name)
        done.add(name)
        result.append(modules[name])

    for name in sorted(modules, key=lambda n: (n != "app", n)):
        visit(name)
    return result


def transform(module: Module) -> str:
    """Убирает импорты пакета и префиксы «paths.», «resources.» и т. п."""
    lines = module.source.splitlines(keepends=True)
    # 1) Префиксы псевдонимов модулей (по токенам — строки и комментарии не трогаются).
    cuts: list[tuple[int, int, int]] = []        # (строка, начало, конец) в исходных координатах
    tokens = list(tokenize.generate_tokens(io.StringIO(module.source).readline))
    for current, following in zip(tokens, tokens[1:]):
        if (current.type == tokenize.NAME and current.string in module.aliases
                and following.type == tokenize.OP and following.string == "."
                and current.end == following.start):
            cuts.append((current.start[0], current.start[1], following.end[1]))
    for row, start, end in sorted(cuts, reverse=True):
        line = lines[row - 1]
        lines[row - 1] = line[:start] + line[end:]
    # 2) Удаляемые строки (импорты пакета, __future__, строка документации).
    for first, last, indent in sorted(module.drop, reverse=True):
        replacement = [" " * indent + "pass  # импорт из пакета app не нужен в одном файле\n"] if indent else []
        lines[first - 1:last] = replacement
    text = "".join(lines).strip("\n") + "\n"
    if module.name == "app.paths":
        if text.count("SINGLE_FILE = False") != 1:
            raise BuildError("В app/paths.py не найдено «SINGLE_FILE = False»")
        text = text.replace("SINGLE_FILE = False", "SINGLE_FILE = True", 1)
    return text


def imports_block(modules: list[Module]) -> str:
    """Все внешние импорты верхнего уровня без повторов: сначала стандартная библиотека."""
    plain: set[str] = {"import base64", "import json"}   # нужны встроенным файлам программы
    from_names: dict[str, set[str]] = {}
    for module in modules:
        for node in module.hoisted:
            if isinstance(node, ast.Import):
                plain |= {ast.unparse(ast.Import(names=[a])) for a in node.names}
            else:
                from_names.setdefault(node.module, set()).update(
                    a.name if not a.asname else f"{a.name} as {a.asname}" for a in node.names)

    def is_stdlib(name: str) -> bool:
        return name.split(".")[0] in sys.stdlib_module_names

    def lines(stdlib: bool) -> list[str]:
        result = sorted(x for x in plain if is_stdlib(x.split()[1]) == stdlib)
        result += [f"from {mod} import {', '.join(sorted(names))}"
                   for mod, names in sorted(from_names.items()) if is_stdlib(mod) == stdlib]
        return result

    return "\n".join(lines(True) + [""] + lines(False)) + "\n"


PIP_NAMES = {"bidi": "python-bidi", "fontTools": "fonttools"}      # имя для pip, если отличается
CHECK_IMPORT = {"PyQt6": "PyQt6.QtWidgets"}                          # что импортировать для проверки


def third_party(modules: list[Module]) -> list[str]:
    """Сторонние библиотеки, которые импортирует программа (верхнего уровня)."""
    names = set()
    for module in modules:
        for node in module.hoisted:
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            else:
                names.add(node.module.split(".")[0])
    first = ["PyQt6"] if "PyQt6" in names else []
    return first + sorted(n for n in names if n not in sys.stdlib_module_names and n != "PyQt6")


def docstring_title(module: Module) -> str:
    doc = ast.get_docstring(module.tree) or ""
    return doc.strip().splitlines()[0] if doc.strip() else ""


# ------------------------------------------------------------------ встроенные файлы

def resource_files() -> list[Path]:
    files = []
    for path in sorted(APP.rglob("*")):
        relative = path.relative_to(APP)
        if (path.is_file() and path.suffix != ".py" and "__pycache__" not in relative.parts
                and "custom" not in relative.parts
                and not any(path.match(pattern) for pattern in USER_FILE_PATTERNS)):
            files.append(path)
    return files


def literal(text: str) -> str:
    """Строковый литерал Python: читаемый r\"\"\"...\"\"\", если можно, иначе repr()."""
    if '"""' not in text and not text.endswith("\\") and "\r" not in text:
        return 'r"""' + text + '"""'
    return repr(text)


def resources_block() -> str:
    text_items, binary_items = [], []
    for path in resource_files():
        key = path.relative_to(APP).as_posix()
        data = path.read_bytes()
        try:
            text_items.append(f"    {key!r}: {literal(data.decode('utf-8'))},")
        except UnicodeDecodeError:
            encoded = base64.b64encode(data).decode("ascii")
            chunks = "\n".join("        " + repr(encoded[i:i + 4000]) for i in range(0, len(encoded), 4000))
            binary_items.append(f"    {key!r}: (\n{chunks}\n    ),")
    return "\n".join([
        "_TEXT_RESOURCES = {",
        *text_items,
        "}",
        "",
        "_BINARY_RESOURCES = {",
        *binary_items,
        "}",
        "",
        "",
        "def resource_bytes(relative: str) -> bytes:",
        "    if relative in _TEXT_RESOURCES:",
        "        return _TEXT_RESOURCES[relative].encode(\"utf-8\")",
        "    if relative in _BINARY_RESOURCES:",
        "        return base64.b64decode(_BINARY_RESOURCES[relative])",
        "    raise FileNotFoundError(f\"Нет встроенного файла программы: {relative}\")",
        "",
        "",
        "def resource_text(relative: str) -> str:",
        "    return resource_bytes(relative).decode(\"utf-8\")",
        "",
        "",
        "def resource_json(relative: str):",
        "    return json.loads(resource_text(relative))",
        "",
        "",
        "def resource_exists(relative: str) -> bool:",
        "    return relative in _TEXT_RESOURCES or relative in _BINARY_RESOURCES",
        "",
    ])


# ------------------------------------------------------------------ сборка

HEADER = '''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""{name} (CipherForge) {version} — вся программа в одном файле.

Запуск:
    pip install {pip_names}
    python cipherforge.py

Превратить в .exe (Windows):
    pip install pyinstaller
    pyinstaller --onefile --windowed --name CipherForge --icon cipherforge.ico cipherforge.py

Файлы пользователя (config/settings.json, журналы, результаты, корпуса) программа
создаёт рядом с этим файлом, а у .exe — рядом с .exe. Если туда писать нельзя
(например, Program Files), — в папке CipherForge в домашней папке пользователя.

Файл собран из исходников (папка app) скриптом packaging/build_single_file.py:
правьте исходники и пересобирайте, а не этот файл.
"""

from __future__ import annotations

import sys

if sys.version_info < (3, 10):
    sys.exit("Нужен Python 3.10 или новее, а запущен %d.%d." % sys.version_info[:2])
_missing = []
for _module in {check_modules!r}:   # проверяем заранее, чтобы ошибка была понятной
    try:
        __import__(_module)
    except ImportError as _exc:
        _missing.append(f"{{_module}} ({{_exc}})")
if _missing:
    sys.exit("Не хватает библиотек: " + "; ".join(_missing)
             + "\\nУстановите их командой:  pip install {pip_names}")
'''


def section(title: str) -> str:
    bar = "# " + "=" * 76
    return f"\n\n{bar}\n# {title}\n{bar}\n\n"


def build(out: Path) -> Path:
    modules = discover()
    if RESOURCES_MODULE not in modules:
        raise BuildError("Нет app/resources.py")
    known = set(modules)
    for module in modules.values():
        analyse(module, known)
    order = ordered(modules)
    check_collisions(order)

    from app import APP_NAME, __version__   # имя и версия для шапки
    modules_needed = third_party(order)
    parts = [HEADER.format(name=APP_NAME, version=__version__,
                           pip_names=" ".join(PIP_NAMES.get(m, m) for m in modules_needed),
                           check_modules=tuple(CHECK_IMPORT.get(m, m) for m in modules_needed)),
             section("Импорты всех модулей") + imports_block(order)]
    for module in order:
        title = f"{module.path.relative_to(ROOT).as_posix()}"
        if module.name == RESOURCES_MODULE:
            parts.append(section(f"{title} — встроенные файлы программы") + resources_block())
            continue
        code = transform(module)
        if not code.strip():                 # пустые __init__.py (только описание) не нужны
            continue
        about = docstring_title(module)
        parts.append(section(f"{title}" + (f" — {about}" if about else "")) + code)
    text = "".join(parts).rstrip("\n") + "\n"
    compile(text, str(out), "exec")          # синтаксис должен быть в порядке
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out


def make_ico(target: Path) -> bool:
    try:
        from PIL import Image
    except ImportError:
        return False
    image = Image.open(APP / "gui" / "icon.png").convert("RGBA")
    image.save(target, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return True


def main() -> int:
    sys.path.insert(0, str(ROOT))
    try:
        out = build(DIST / "cipherforge.py")
    except BuildError as exc:
        print(f"Сборка не удалась: {exc}", file=sys.stderr)
        return 1
    size = out.stat().st_size / 1024
    print(f"Готово: {out} ({size:.0f} КБ, {sum(1 for _ in out.open(encoding='utf-8'))} строк)")
    if make_ico(DIST / "cipherforge.ico"):
        print(f"Значок для .exe: {DIST / 'cipherforge.ico'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
