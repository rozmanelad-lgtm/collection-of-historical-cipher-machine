#!/bin/sh
# Запуск «ШифроКузни» в macOS и Linux:  ./start.sh
# Ищет подходящий Python (3.10–3.15) и передаёт работу start.py.
cd "$(dirname "$0")" || exit 1
for candidate in python3.13 python3.14 python3.12 python3.11 python3.10 python3.15 python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 &&
       "$candidate" -c 'import sys; sys.exit(not ((3, 10) <= sys.version_info[:2] <= (3, 15)))' >/dev/null 2>&1; then
        exec "$candidate" start.py "$@"
    fi
done
# Подходящей версии нет: пусть start.py сам объяснит, что не так с имеющимся Python.
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        exec "$candidate" start.py "$@"
    fi
done
echo "Python не найден. Установите Python 3.13 с сайта https://www.python.org/downloads/"
exit 1
