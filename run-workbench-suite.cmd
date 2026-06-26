@echo off
setlocal

set "ROOT=%~dp0"
set "FORMAL_APP_DIR=%ROOT%dist-private\mengwei-v1-current"
set "FORMAL_LAUNCHER=%FORMAL_APP_DIR%\Start-Mengwei.cmd"
set "HEALTH_URL=http://127.0.0.1:8020/api/v1/health"
set "LICENSE_URL=http://127.0.0.1:8020/api/v1/public/active-license"
set "POWERSHELL_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"

if not exist "%FORMAL_LAUNCHER%" (
  echo [ERROR] Formal launcher not found:
  echo         %FORMAL_LAUNCHER%
  pause
  exit /b 1
)

echo [INFO] Formal-only mode: cleaning old dev listeners on ports 5187, 8000, 8020...
"%POWERSHELL_EXE%" -NoProfile -ExecutionPolicy Bypass -Command ^
  "$project=(Resolve-Path '%ROOT%').Path;" ^
  "$ports = 5187,8000,8020;" ^
  "foreach ($port in $ports) { $connections = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; foreach ($pid in $connections) { $proc = Get-CimInstance Win32_Process -Filter \"ProcessId=$pid\" -ErrorAction SilentlyContinue; $line = [string]$proc.CommandLine; $path = [string]$proc.ExecutablePath; if ($line -like \"*$project*\" -or $path -like \"*$project*\") { Stop-Process -Id $pid -Force -ErrorAction SilentlyContinue } } }"

echo [INFO] Starting formal package...
start "Mengwei Formal" /D "%FORMAL_APP_DIR%" "%ComSpec%" /c "call Start-Mengwei.cmd"

echo [INFO] Waiting for formal backend health check...
"%POWERSHELL_EXE%" -NoProfile -ExecutionPolicy Bypass -Command ^
  "$deadline=(Get-Date).AddSeconds(60);" ^
  "while((Get-Date) -lt $deadline) { try { $response=Invoke-WebRequest -UseBasicParsing '%HEALTH_URL%' -TimeoutSec 3; if($response.StatusCode -eq 200) { exit 0 } } catch { } ; Start-Sleep -Milliseconds 1200 } ; exit 1"

if errorlevel 1 (
  echo [WARN] Formal backend health check timed out. Open logs from:
  echo        %FORMAL_APP_DIR%\Open-Logs.cmd
) else (
  echo [INFO] Formal backend is healthy.
  echo [INFO] Checking active license...
  "%POWERSHELL_EXE%" -NoProfile -ExecutionPolicy Bypass -Command ^
    "try { Invoke-RestMethod '%LICENSE_URL%' -TimeoutSec 5 | ConvertTo-Json -Compress } catch { Write-Output $_; exit 1 }"
)

endlocal
