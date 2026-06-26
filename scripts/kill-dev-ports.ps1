param(
    [int[]] $Ports = @(5187, 8000),
    [switch] $DryRun
)

$ErrorActionPreference = "Continue"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ProjectRootPattern = [regex]::Escape($ProjectRoot)

function Get-ProcessInfo {
    param([int] $ProcessId)

    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId" -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        return $null
    }

    [pscustomobject]@{
        ProcessId = [int] $process.ProcessId
        Name = [string] $process.Name
        ExecutablePath = [string] $process.ExecutablePath
        CommandLine = [string] $process.CommandLine
    }
}

function Test-IsProjectDevProcess {
    param(
        [string] $Name,
        [string] $CommandLine,
        [string] $ExecutablePath
    )

    $combined = "$Name $ExecutablePath $CommandLine"

    if ($Name -ieq "node.exe" -and $combined -match $ProjectRootPattern -and $combined -match "frontend|vite|@tauri-apps\\cli|tauri\.js") {
        return $true
    }

    if ($Name -ieq "python.exe" -and $combined -match "uvicorn app\.main:app") {
        return $true
    }

    if ($Name -ieq "mengwei-local-workbench.exe" -and $combined -match $ProjectRootPattern) {
        return $true
    }

    if ($Name -ieq "cargo.exe" -and $combined -match $ProjectRootPattern -and $combined -match "cargo.*run|src-tauri") {
        return $true
    }

    if ($Name -ieq "cmd.exe" -and $combined -match $ProjectRootPattern -and $combined -match "run-tauri-dev\.cmd|tauri dev|vite --configLoader") {
        return $true
    }

    return $false
}

Write-Host "Project root: $ProjectRoot"
Write-Host "Checking ports: $($Ports -join ', ')"
Write-Host ""

$seen = @{}

foreach ($port in $Ports) {
    Write-Host "=== Port $port ==="
    $connections = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if (-not $connections) {
        Write-Host "No listener."
        Write-Host ""
        continue
    }

    foreach ($connection in $connections) {
        $pidValue = [int] $connection.OwningProcess
        if ($seen.ContainsKey($pidValue)) {
            continue
        }
        $seen[$pidValue] = $true

        $info = Get-ProcessInfo -ProcessId $pidValue
        if ($null -eq $info) {
            Write-Host "PID $pidValue not found."
            continue
        }

        Write-Host "PID: $($info.ProcessId)"
        Write-Host "Name: $($info.Name)"
        Write-Host "Path: $($info.ExecutablePath)"
        Write-Host "CommandLine: $($info.CommandLine)"

        $isProjectProcess = Test-IsProjectDevProcess `
            -Name $info.Name `
            -ExecutablePath $info.ExecutablePath `
            -CommandLine $info.CommandLine

        if ($isProjectProcess) {
            if ($DryRun) {
                Write-Host "Action: would kill project dev process."
            } else {
                Write-Host "Action: killing project dev process."
                & taskkill.exe /F /T /PID $info.ProcessId | Write-Host
            }
        } else {
            Write-Host "Action: keep. This listener is not confidently identified as this project."
        }
        Write-Host ""
    }
}

Write-Host "Done. Re-run: .\run-tauri-dev.cmd"
