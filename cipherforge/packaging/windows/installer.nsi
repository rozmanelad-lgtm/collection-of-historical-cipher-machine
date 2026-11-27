; Установщик «ШифроКузни» для Windows (NSIS 3, Unicode).
; Собирается скриптом build_windows.py, который передаёт:
;   VERSION, VERSION4, PAYLOAD (папка с программой), OUTFILE, ICON,
;   SIZE_KB, UNINSTALL_LIST (файл с командами удаления).
; Ставит программу для текущего пользователя, права администратора не нужны.

Unicode true
!include "MUI2.nsh"
; Макросы REMOVE_PROGRAM_CODE и REMOVE_PROGRAM_FILES — список файлов программы,
; build_windows.py составляет его по содержимому сборки.
!include "${UNINSTALL_LIST}"

!define APP_NAME "ШифроКузня"
!define APP_ID "CipherForge"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}"

Name "${APP_NAME} ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\${APP_ID}"
InstallDirRegKey HKCU "Software\${APP_ID}" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
ShowInstDetails nevershow
ShowUninstDetails nevershow
BrandingText "${APP_NAME} ${VERSION}"

VIProductVersion "${VERSION4}"
VIAddVersionKey /LANG=1049 "ProductName" "${APP_NAME} (CipherForge)"
VIAddVersionKey /LANG=1049 "FileDescription" "Установщик программы ${APP_NAME}"
VIAddVersionKey /LANG=1049 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1049 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1049 "LegalCopyright" "Открытые компоненты: см. LICENSES.txt"

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Программа ищет ручные шифры генетическим алгоритмом и проверяет их автоматическими атаками на английском, русском и иврите.$\r$\n$\r$\nВсё нужное уже внутри: Python и библиотеки ставить не надо, интернет не нужен. Права администратора не требуются.$\r$\n$\r$\nНажмите «Далее»."
!define MUI_FINISHPAGE_RUN "$INSTDIR\CipherForge.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Запустить ${APP_NAME}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"

Section "Программа" SecMain
  SectionIn RO
  ; Старые файлы программы убираем, файлы пользователя не трогаем:
  ; результаты, корпуса, settings.json и свои профили остаются.
  RMDir /r "$INSTDIR\runtime"
  !insertmacro REMOVE_PROGRAM_CODE
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD}/*"
  CreateDirectory "$INSTDIR\corpus\en"
  CreateDirectory "$INSTDIR\corpus\ru"
  CreateDirectory "$INSTDIR\corpus\he"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateShortcut "$SMPROGRAMS\${APP_NAME}.lnk" "$INSTDIR\CipherForge.exe" "" "$INSTDIR\CipherForge.exe" 0
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\CipherForge.exe" "" "$INSTDIR\CipherForge.exe" 0

  WriteRegStr HKCU "Software\${APP_ID}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\CipherForge.exe"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" ${SIZE_KB}
SectionEnd

Section "Uninstall"
  ; Удаляются только файлы программы и её кеши. Результаты, корпуса,
  ; settings.json и свои профили остаются в папке программы.
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\cache"
  RMDir /r "$INSTDIR\logs"
  !insertmacro REMOVE_PROGRAM_CODE
  !insertmacro REMOVE_PROGRAM_FILES
  Delete "$INSTDIR\Uninstall.exe"
  Delete "$SMPROGRAMS\${APP_NAME}.lnk"
  Delete "$DESKTOP\${APP_NAME}.lnk"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "Software\${APP_ID}"
  RMDir "$INSTDIR\corpus\en"
  RMDir "$INSTDIR\corpus\ru"
  RMDir "$INSTDIR\corpus\he"
  RMDir "$INSTDIR\corpus"
  RMDir "$INSTDIR"
SectionEnd
