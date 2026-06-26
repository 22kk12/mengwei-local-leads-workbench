@echo off
setlocal
chcp 65001 >nul
set "APP_DIR=%~dp0"
set "LOG_DIR=%APP_DIR%logs"
set "LOG_FILE=%LOG_DIR%\software-brain-launcher.log"
set "ENV_FILE=%APP_DIR%.env"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

echo [%date% %time%] Software brain launcher started>"%LOG_FILE%"

if not exist "%APP_DIR%matrix-backend.exe" (
  echo Missing matrix-backend.exe>>"%LOG_FILE%"
  echo Missing matrix-backend.exe
  pause
  exit /b 1
)

if not exist "%ENV_FILE%" (
  echo Missing .env. Copy .env.example to .env and edit secrets.>>"%LOG_FILE%"
  echo Missing .env. Copy .env.example to .env and edit secrets.
  pause
  exit /b 2
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "$envFile='%ENV_FILE%'; Get-Content -LiteralPath $envFile | ForEach-Object { $line=$_.Trim(); if(!$line -or $line.StartsWith('#') -or !$line.Contains('=')){ return }; $parts=$line.Split('=',2); [Environment]::SetEnvironmentVariable($parts[0].Trim(), $parts[1].Trim(), 'Process') }; $env:ADMIN_WEB_ENABLED='true'; $env:MATRIX_SERVER_ROLE='auth_server'; New-Item -ItemType Directory -Force -Path '%APP_DIR%data','%APP_DIR%logs','%APP_DIR%runtime' | Out-Null; Start-Process -FilePath '%APP_DIR%matrix-backend.exe' -WorkingDirectory '%APP_DIR%' -RedirectStandardOutput '%LOG_DIR%\software-brain.out.log' -RedirectStandardError '%LOG_DIR%\software-brain.err.log' -WindowStyle Hidden" >>"%LOG_FILE%" 2>&1

powershell -NoProfile -ExecutionPolicy Bypass -Command "$deadline=(Get-Date).AddSeconds(30); while((Get-Date) -lt $deadline){ try { $resp=Invoke-WebRequest 'http://127.0.0.1:8000/api/v1/health' -UseBasicParsing -TimeoutSec 2; if($resp.StatusCode -eq 200){ exit 0 } } catch { Start-Sleep -Milliseconds 800 } }; exit 3" >>"%LOG_FILE%" 2>&1
if "%ERRORLEVEL%"=="3" (
  echo Software brain failed to become ready within 30 seconds. Check logs\software-brain.err.log
  echo Software brain failed to become ready within 30 seconds.>>"%LOG_FILE%"
  pause
  exit /b 3
)

echo Software brain is running at http://127.0.0.1:8000
echo Admin console: http://127.0.0.1:8000/admin
echo [%date% %time%] Software brain ready>>"%LOG_FILE%"
pause
