@echo off
setlocal

set "ROOT=%~dp0"
set "FORMAL_APP_DIR=%ROOT%dist-private\mengwei-v1-current"
set "FORMAL_LAUNCHER=%FORMAL_APP_DIR%\Start-Mengwei.cmd"

if not exist "%FORMAL_LAUNCHER%" (
  echo [ERROR] Formal launcher not found:
  echo         %FORMAL_LAUNCHER%
  echo [ERROR] This workspace is now configured to keep only the formal development line.
  pause
  exit /b 1
)

echo [INFO] Formal-only mode: launching %FORMAL_LAUNCHER%
call "%FORMAL_LAUNCHER%"

endlocal
