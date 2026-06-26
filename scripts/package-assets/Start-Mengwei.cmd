@echo off
setlocal
chcp 65001 >nul
set "APP_DIR=%~dp0"
set "LOG_DIR=%APP_DIR%logs"
set "LOG_FILE=%LOG_DIR%\launcher.log"
set "PORT=8020"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

echo [%date% %time%] Launcher started>"%LOG_FILE%"
echo Starting Mengwei local test package. Please wait...

if not exist "%APP_DIR%MengweiLocalWorkbench.exe" (
  echo [%date% %time%] Missing MengweiLocalWorkbench.exe>>"%LOG_FILE%"
  echo Package is incomplete: missing MengweiLocalWorkbench.exe
  echo Extract the complete zip again or ask support for a new package.
  pause
  exit /b 1
)

if not exist "%APP_DIR%matrix-backend.exe" (
  echo [%date% %time%] Missing matrix-backend.exe>>"%LOG_FILE%"
  echo Package is incomplete: missing matrix-backend.exe
  echo Extract the complete zip again or ask support for a new package.
  pause
  exit /b 1
)

if not exist "%APP_DIR%resources\ms-playwright" (
  echo [%date% %time%] Missing resources\ms-playwright>>"%LOG_FILE%"
  echo Package is incomplete: missing browser automation runtime.
  echo Account login and publishing flows may not work.
  pause
  exit /b 1
)

if not exist "%APP_DIR%resources\ffmpeg\bin\ffmpeg.exe" (
  echo [%date% %time%] Missing resources\ffmpeg\bin\ffmpeg.exe>>"%LOG_FILE%"
  echo Package is incomplete: missing FFmpeg runtime.
  echo Video processing will not work.
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $conn = Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if (-not $conn) { exit 0 }; $ownerProcessId = $conn.OwningProcess; $proc = Get-Process -Id $ownerProcessId -ErrorAction SilentlyContinue; $path = [string]$proc.Path; $name = [string]$proc.ProcessName; Write-Output ('Port %PORT% used by PID=' + $ownerProcessId + ' name=' + $name + ' path=' + $path); if ($path -like '*matrix-backend.exe') { Stop-Process -Id $ownerProcessId -Force; Start-Sleep -Seconds 1; exit 0 }; exit 2 } catch { Write-Output $_; exit 2 }" >>"%LOG_FILE%" 2>&1
if "%ERRORLEVEL%"=="2" (
  echo Port %PORT% is used by another app. Mengwei cannot start.
  echo Close the app using this port or restart Windows, then run Start-Mengwei.cmd again.
  echo [%date% %time%] Port %PORT% is used by another app.>>"%LOG_FILE%"
  pause
  exit /b 2
)

set "PLAYWRIGHT_BROWSERS_PATH=%APP_DIR%resources\ms-playwright"
set "FFMPEG_BINARY=%APP_DIR%resources\ffmpeg\bin\ffmpeg.exe"
set "MATRIX_BACKEND_EXE=%APP_DIR%matrix-backend.exe"
set "BACKEND_STDOUT=%APP_DIR%logs\backend.out.log"
set "BACKEND_STDERR=%APP_DIR%logs\backend.err.log"
set "BROWSER_PROFILES_DIR=%APP_DIR%data\browser_profiles"
set "VIDEO_OUTPUT_DIR=%APP_DIR%data\videos"
set "MATRIX_RUNTIME_DIR=%APP_DIR%runtime"
set "DATABASE_URL=sqlite:///./data/matrix_local_workbench.db"
set "MATRIX_BUILD_PROFILE=test"
set "MATRIX_ENV_KEY=test"
set "MATRIX_ENV_LABEL=Test Environment"
set "LICENSE_AUTH_MODE=local"
set "ADMIN_WEB_ENABLED=true"
set "ADMIN_WEB_USERNAME=admin"
set "ADMIN_WEB_PASSWORD_HASH=CHANGE_ME_PASSWORD_HASH"
set "ADMIN_WEB_PASSWORD_SALT=CHANGE_ME_RANDOM_SALT"
set "ADMIN_WEB_SESSION_SECRET=CHANGE_ME_RANDOM_SESSION_SECRET"

echo Starting local backend...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$env:PLAYWRIGHT_BROWSERS_PATH='%PLAYWRIGHT_BROWSERS_PATH%'; $env:FFMPEG_BINARY='%FFMPEG_BINARY%'; $env:MATRIX_BACKEND_EXE='%MATRIX_BACKEND_EXE%'; $env:HOST='127.0.0.1'; $env:PORT='%PORT%'; $env:LOGS_DIR='%LOG_DIR%'; $env:BROWSER_PROFILES_DIR='%BROWSER_PROFILES_DIR%'; $env:VIDEO_OUTPUT_DIR='%VIDEO_OUTPUT_DIR%'; $env:MATRIX_RUNTIME_DIR='%MATRIX_RUNTIME_DIR%'; $env:DATABASE_URL='%DATABASE_URL%'; $env:MATRIX_BUILD_PROFILE='%MATRIX_BUILD_PROFILE%'; $env:MATRIX_ENV_KEY='%MATRIX_ENV_KEY%'; $env:MATRIX_ENV_LABEL='%MATRIX_ENV_LABEL%'; $env:LICENSE_AUTH_MODE='%LICENSE_AUTH_MODE%'; $env:ADMIN_WEB_ENABLED='%ADMIN_WEB_ENABLED%'; $env:ADMIN_WEB_USERNAME='%ADMIN_WEB_USERNAME%'; $env:ADMIN_WEB_PASSWORD_HASH='%ADMIN_WEB_PASSWORD_HASH%'; $env:ADMIN_WEB_PASSWORD_SALT='%ADMIN_WEB_PASSWORD_SALT%'; $env:ADMIN_WEB_SESSION_SECRET='%ADMIN_WEB_SESSION_SECRET%'; New-Item -ItemType Directory -Force -Path $env:LOGS_DIR,$env:BROWSER_PROFILES_DIR,$env:VIDEO_OUTPUT_DIR,$env:MATRIX_RUNTIME_DIR | Out-Null; Start-Process -FilePath '%MATRIX_BACKEND_EXE%' -WorkingDirectory '%APP_DIR%' -RedirectStandardOutput '%BACKEND_STDOUT%' -RedirectStandardError '%BACKEND_STDERR%' -WindowStyle Hidden" >>"%LOG_FILE%" 2>&1
if not "%ERRORLEVEL%"=="0" (
  echo Local backend failed to start. Run Open-Logs.cmd and send logs to support.
  echo [%date% %time%] Failed to start backend process.>>"%LOG_FILE%"
  pause
  exit /b 3
)

echo Waiting for local backend health check...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$deadline = (Get-Date).AddSeconds(45); while((Get-Date) -lt $deadline) { try { $resp = Invoke-WebRequest 'http://127.0.0.1:%PORT%/api/v1/health' -UseBasicParsing -TimeoutSec 2; if ($resp.StatusCode -eq 200) { exit 0 } } catch { Start-Sleep -Milliseconds 800 } }; exit 3" >>"%LOG_FILE%" 2>&1
if "%ERRORLEVEL%"=="3" (
  echo Local backend startup timed out. Close the app and run Start-Mengwei.cmd again.
  echo If it still fails, run Open-Logs.cmd and send logs to support.
  echo [%date% %time%] Local backend failed to become ready within 45 seconds.>>"%LOG_FILE%"
  pause
  exit /b 3
)

echo Local backend is ready. Opening desktop app...
start "" "%APP_DIR%MengweiLocalWorkbench.exe"
echo [%date% %time%] Desktop app launched>>"%LOG_FILE%"
exit /b 0
