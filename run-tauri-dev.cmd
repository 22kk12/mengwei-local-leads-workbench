@echo off
setlocal

set "ROOT=%~dp0"
set "FORMAL_APP_DIR=%ROOT%dist-private\mengwei-v1-current"
set "FORMAL_LAUNCHER=%FORMAL_APP_DIR%\Start-Mengwei.cmd"

if not exist "%FORMAL_LAUNCHER%" (
  echo [ERROR] Formal launcher not found:
  echo         %FORMAL_LAUNCHER%
  echo [ERROR] Tauri debug mode is intentionally disabled for daily use.
  pause
  exit /b 1
)

echo [INFO] Formal-only mode: Tauri debug shell is disabled for daily use.
echo [INFO] Launching the formal package instead.
call "%FORMAL_LAUNCHER%"

endlocal
