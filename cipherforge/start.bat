@echo off
chcp 65001 >nul
setlocal
rem Запуск «ШифроКузни» в Windows двойным щелчком.
rem Ищем подходящий Python: сначала проверенные версии, потом py -3, потом python.
cd /d "%~dp0"
set "CIPHERFORGE_LAUNCHER=bat"
set "PY_CMD="
for %%V in (3.13 3.14 3.12 3.11 3.10 3.15) do (
    if not defined PY_CMD (
        py -%%V -c "import sys" >nul 2>&1 && set "PY_CMD=py -%%V"
    )
)
if not defined PY_CMD (
    py -3 --version >nul 2>&1 && set "PY_CMD=py -3"
)
if not defined PY_CMD (
    python --version >nul 2>&1 && set "PY_CMD=python"
)
if not defined PY_CMD (
    echo.
    echo Python не найден.
    echo Установите Python 3.13 с сайта https://www.python.org/downloads/
    echo При установке отметьте галочку "Add python.exe to PATH".
    echo.
    pause
    exit /b 1
)
%PY_CMD% start.py %*
if errorlevel 1 (
    echo.
    pause
)
endlocal
