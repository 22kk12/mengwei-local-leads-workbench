param(
    [int]$Port = 8010,
    [switch]$OpenAdmin
)

$ErrorActionPreference = "Stop"

function Resolve-PortOwner {
    param([int]$LocalPort)

    $conn = Get-NetTCPConnection -LocalPort $LocalPort -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $conn) {
        return $null
    }

    $ownerProcessId = $conn.OwningProcess
    $proc = Get-Process -Id $ownerProcessId -ErrorAction SilentlyContinue
    return [pscustomobject]@{
        ProcessId = $ownerProcessId
        Name = if ($proc) { $proc.ProcessName } else { "" }
        Path = if ($proc) { [string]$proc.Path } else { "" }
    }
}

$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$backend = Join-Path $root "backend"
$python = Join-Path $backend ".venv\Scripts\python.exe"
$logDir = Join-Path $root ".logs\formal-auth-server"
$runtimeDir = Join-Path $root ".runtime\formal-auth-server"
$dataDir = Join-Path $backend "data"

if (-not (Test-Path $python)) {
    throw "Missing backend Python environment: $python"
}

$owner = Resolve-PortOwner -LocalPort $Port
if ($owner) {
    throw "Port $Port is already used. PID=$($owner.ProcessId) Name=$($owner.Name) Path=$($owner.Path)"
}

New-Item -ItemType Directory -Force -Path $logDir,$runtimeDir,$dataDir | Out-Null

$env:HOST = "127.0.0.1"
$env:PORT = [string]$Port
$env:LOGS_DIR = $logDir
$env:MATRIX_RUNTIME_DIR = $runtimeDir
$env:DATABASE_URL = "sqlite:///./data/formal_auth_server_local_test.db"
$env:MATRIX_BUILD_PROFILE = "prod"
$env:MATRIX_ENV_KEY = "local-formal-auth"
$env:MATRIX_ENV_LABEL = "Local Formal Auth Simulation"
$env:MATRIX_SERVER_ROLE = "auth_server"
$env:LICENSE_AUTH_MODE = "local"
$env:ADMIN_WEB_ENABLED = "true"
$env:ADMIN_WEB_USERNAME = "admin"
$env:ADMIN_WEB_PASSWORD_HASH = "CHANGE_ME_PASSWORD_HASH"
$env:ADMIN_WEB_PASSWORD_SALT = "CHANGE_ME_RANDOM_SALT"
$env:ADMIN_WEB_SESSION_SECRET = "CHANGE_ME_RANDOM_SESSION_SECRET"

$stdout = Join-Path $logDir "auth-server.out.log"
$stderr = Join-Path $logDir "auth-server.err.log"
$adminUrl = "http://127.0.0.1:$Port/admin"
$healthUrl = "http://127.0.0.1:$Port/api/v1/health"

Write-Host "Starting local formal auth simulation server..."
Write-Host "Auth server URL: http://127.0.0.1:$Port"
Write-Host "Admin URL: $adminUrl"
Write-Host "Local test admin: admin / admin123"
Write-Host "Local test database: backend\data\formal_auth_server_local_test.db"
Write-Host "Logs: $logDir"

$process = Start-Process `
    -FilePath $python `
    -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", [string]$Port) `
    -WorkingDirectory $backend `
    -RedirectStandardOutput $stdout `
    -RedirectStandardError $stderr `
    -WindowStyle Hidden `
    -PassThru

$deadline = (Get-Date).AddSeconds(40)
while ((Get-Date) -lt $deadline) {
    try {
        $response = Invoke-WebRequest $healthUrl -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            Write-Host "Local formal auth simulation server is ready. PID=$($process.Id)"
            Write-Host "Build formal client with: -LicenseServerBaseUrl http://127.0.0.1:$Port"
            if ($OpenAdmin) {
                Start-Process $adminUrl | Out-Null
            }
            exit 0
        }
    }
    catch {
        Start-Sleep -Milliseconds 800
    }
}

Write-Host "Local formal auth simulation server startup timed out. Check: $stderr"
exit 3
