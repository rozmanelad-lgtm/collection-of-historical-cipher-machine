/*
 * CipherForge.exe — запускатель «ШифроКузни» для Windows.
 *
 * Запускает встроенный Python (runtime\pythonw.exe) с программой (-m app.main)
 * из папки, где лежит этот файл, и ждёт, пока программа закроется. Если она
 * завершилась с ошибкой, показывает сообщение с путём к журналу.
 * Аргументы командной строки передаются программе как есть.
 *
 * Сборка (на Linux): x86_64-w64-mingw32-gcc -municode -mwindows ... (см. build_windows.py)
 */
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

#define APP_TITLE L"ШифроКузня"
#define PATH_SIZE 32768

static void error_box(const wchar_t *text)
{
    MessageBoxW(NULL, text, APP_TITLE, MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
}

/* Дописывает src в конец dst. Возвращает 0, если не хватает места. */
static int append(wchar_t *dst, size_t size, const wchar_t *src)
{
    size_t used = wcslen(dst), extra = wcslen(src);
    if (used + extra + 1 > size)
        return 0;
    wmemcpy(dst + used, src, extra + 1);
    return 1;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR args, int show)
{
    static wchar_t dir[PATH_SIZE], python[PATH_SIZE], command[2 * PATH_SIZE], message[2 * PATH_SIZE];
    STARTUPINFOW startup;
    PROCESS_INFORMATION process;
    DWORD length, code = 1;
    wchar_t *slash, number[32];
    (void)instance;
    (void)previous;
    (void)show;

    length = GetModuleFileNameW(NULL, dir, PATH_SIZE);
    if (length == 0 || length >= PATH_SIZE) {
        error_box(L"Не удалось определить папку программы.");
        return 1;
    }
    slash = wcsrchr(dir, L'\\');
    if (slash)
        *slash = L'\0';

    python[0] = L'\0';
    if (!append(python, PATH_SIZE, dir) || !append(python, PATH_SIZE, L"\\runtime\\pythonw.exe")) {
        error_box(L"Слишком длинный путь к папке программы.");
        return 1;
    }
    if (GetFileAttributesW(python) == INVALID_FILE_ATTRIBUTES) {
        error_box(L"Не найден встроенный Python (папка runtime).\n\nПереустановите программу.");
        return 1;
    }

    command[0] = L'\0';
    if (!append(command, 2 * PATH_SIZE, L"\"") || !append(command, 2 * PATH_SIZE, python)
        || !append(command, 2 * PATH_SIZE, L"\" -X utf8 -m app.main")
        || (args && *args && (!append(command, 2 * PATH_SIZE, L" ")
                              || !append(command, 2 * PATH_SIZE, args)))) {
        error_box(L"Слишком длинная командная строка.");
        return 1;
    }

    ZeroMemory(&startup, sizeof startup);
    startup.cb = sizeof startup;
    ZeroMemory(&process, sizeof process);
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, dir, &startup, &process)) {
        error_box(L"Не удалось запустить встроенный Python.\n\nПереустановите программу.");
        return 1;
    }
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess, INFINITE);
    GetExitCodeProcess(process.hProcess, &code);
    CloseHandle(process.hProcess);

    if (code != 0) {
        swprintf(number, 32, L"%lu", (unsigned long)code);
        message[0] = L'\0';
        append(message, 2 * PATH_SIZE, L"Программа завершилась с ошибкой (код ");
        append(message, 2 * PATH_SIZE, number);
        append(message, 2 * PATH_SIZE, L").\n\nПодробности в журнале:\n");
        append(message, 2 * PATH_SIZE, dir);
        append(message, 2 * PATH_SIZE, L"\\logs\\app.log");
        error_box(message);
    }
    return (int)code;
}
