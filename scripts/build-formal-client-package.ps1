param(
    [Parameter(Mandatory = $true)]
    [string]$LicenseServerBaseUrl,
    [string]$PackageName = "",
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"

function Assert-StepSucceeded {
    param([string]$StepName)

    if ($LASTEXITCODE -ne 0) {
        throw "$StepName failed with exit code $LASTEXITCODE"
    }
}

function Stop-PackagedRuntimeProcesses {
    Get-Process -Name "matrix-backend", "MengweiLocalWorkbench", "mengwei-local-workbench" -ErrorAction SilentlyContinue |
        Stop-Process -Force -ErrorAction SilentlyContinue
}

function Acquire-BuildLock {
    param([string]$LockName)

    $mutex = New-Object System.Threading.Mutex($false, $LockName)
    if (-not $mutex.WaitOne(0)) {
        throw "Another packaging job is already running. Stop the other build first."
    }
    return $mutex
}

$normalizedLicenseServer = $LicenseServerBaseUrl.Trim().TrimEnd("/")
if (-not ($normalizedLicenseServer.StartsWith("https://") -or $normalizedLicenseServer.StartsWith("http://"))) {
    throw "LicenseServerBaseUrl must start with https:// or http://"
}

$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$backend = Join-Path $root "backend"
$outDir = Join-Path $root "dist-private"
if (-not $PackageName) {
    $PackageName = "mengwei-formal-client-" + (Get-Date -Format "yyyyMMdd-HHmmss")
}
$packageDir = Join-Path $outDir $PackageName
$resourceDir = Join-Path $packageDir "resources"
$pyinstallerWorkDir = Join-Path $backend "build\pyinstaller-formal-client"
$pyinstallerDistDir = Join-Path $backend "dist-formal-client"
$playwrightSource = if ($env:PLAYWRIGHT_BROWSERS_PATH -and (Test-Path $env:PLAYWRIGHT_BROWSERS_PATH)) {
    Resolve-Path $env:PLAYWRIGHT_BROWSERS_PATH
} else {
    Join-Path $env:LOCALAPPDATA "ms-playwright"
}
$systemFfmpeg = (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source)

New-Item -ItemType Directory -Force -Path $outDir | Out-Null
if (Test-Path $packageDir) {
    Remove-Item -LiteralPath $packageDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $packageDir | Out-Null
New-Item -ItemType Directory -Force -Path $pyinstallerWorkDir,$pyinstallerDistDir | Out-Null

Stop-PackagedRuntimeProcesses

if (-not $SkipBuild) {
    $buildLock = Acquire-BuildLock -LockName "Global\MengweiPyInstallerBuildLock"

    Push-Location $backend
    try {
        if (-not (Test-Path ".venv\Scripts\pyinstaller.exe")) {
            .\.venv\Scripts\python.exe -m pip install pyinstaller
            Assert-StepSucceeded "Install PyInstaller"
        }
        .\.venv\Scripts\python.exe -m PyInstaller --clean --distpath $pyinstallerDistDir --workpath $pyinstallerWorkDir matrix-backend.spec
        Assert-StepSucceeded "Build backend executable"
    }
    finally {
        Pop-Location
        $buildLock.ReleaseMutex() | Out-Null
        $buildLock.Dispose()
    }

    Push-Location $root
    try {
        $previousBackendOrigin = $env:VITE_BACKEND_ORIGIN
        $env:VITE_BACKEND_ORIGIN = "http://127.0.0.1:8020"
        npm --prefix frontend exec tauri build -- --no-bundle
        Assert-StepSucceeded "Build desktop shell"
    }
    finally {
        if ($null -eq $previousBackendOrigin) {
            Remove-Item Env:\VITE_BACKEND_ORIGIN -ErrorAction SilentlyContinue
        } else {
            $env:VITE_BACKEND_ORIGIN = $previousBackendOrigin
        }
        Pop-Location
    }
}

$releaseExe = Join-Path $root "src-tauri\target\release\mengwei-local-workbench.exe"
$formalBackendExe = Join-Path $pyinstallerDistDir "matrix-backend.exe"
$legacyBackendExe = Join-Path $backend "dist\matrix-backend.exe"
$backendExe = if ($SkipBuild -and (Test-Path $formalBackendExe)) {
    $formalBackendExe
} elseif ($SkipBuild) {
    $legacyBackendExe
} else {
    $formalBackendExe
}

if (-not (Test-Path $releaseExe)) {
    throw "Missing Tauri release exe: $releaseExe"
}
if (-not (Test-Path $backendExe)) {
    throw "Missing backend exe: $backendExe"
}

Copy-Item -LiteralPath $releaseExe -Destination (Join-Path $packageDir "MengweiLocalWorkbench.exe") -Force
Copy-Item -LiteralPath $backendExe -Destination (Join-Path $packageDir "matrix-backend.exe") -Force

$launcherTemplate = Get-Content -LiteralPath (Join-Path $root "scripts\package-assets\Start-Mengwei-Formal.cmd") -Encoding UTF8 -Raw
$launcher = $launcherTemplate.Replace("__LICENSE_SERVER_BASE_URL__", $normalizedLicenseServer)
$launcher = $launcher -replace "`r?`n", "`r`n"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $packageDir "Start-Mengwei.cmd"), $launcher, $utf8NoBom)
Copy-Item -LiteralPath (Join-Path $root "scripts\package-assets\Open-Logs.cmd") -Destination (Join-Path $packageDir "Open-Logs.cmd") -Force
Copy-Item -LiteralPath (Join-Path $root "scripts\package-assets\FORMAL_CLIENT_START_HERE.txt") -Destination (Join-Path $packageDir "FORMAL_CLIENT_START_HERE.txt") -Force
Copy-Item -LiteralPath (Join-Path $root "scripts\package-assets\FIRST_USE_GUIDE.txt") -Destination (Join-Path $packageDir "FIRST_USE_GUIDE.txt") -Force

New-Item -ItemType Directory -Force -Path $resourceDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $packageDir "data") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $packageDir "logs") | Out-Null

if (-not (Test-Path $playwrightSource)) {
    throw "Missing Playwright browser cache. Run: backend\.venv\Scripts\python.exe -m playwright install chromium"
}
$playwrightTarget = Join-Path $resourceDir "ms-playwright"
Copy-Item -LiteralPath $playwrightSource -Destination $playwrightTarget -Recurse -Force

if (-not $systemFfmpeg -or -not (Test-Path $systemFfmpeg)) {
    throw "Missing ffmpeg.exe. Install FFmpeg or add ffmpeg.exe to PATH."
}
$ffmpegTargetDir = Join-Path $resourceDir "ffmpeg\bin"
New-Item -ItemType Directory -Force -Path $ffmpegTargetDir | Out-Null
Copy-Item -LiteralPath $systemFfmpeg -Destination (Join-Path $ffmpegTargetDir "ffmpeg.exe") -Force
$ffprobeCandidate = Join-Path (Split-Path $systemFfmpeg) "ffprobe.exe"
if (Test-Path $ffprobeCandidate) {
    Copy-Item -LiteralPath $ffprobeCandidate -Destination (Join-Path $ffmpegTargetDir "ffprobe.exe") -Force
}

$readme = @(
    "Mengwei formal client package",
    "",
    "License server: $normalizedLicenseServer",
    "",
    "1. Run Start-Mengwei.cmd.",
    "2. If startup fails, run Open-Logs.cmd and send the logs folder to support.",
    "3. Read FIRST_USE_GUIDE.txt before the first use.",
    "4. This package disables local admin web UI.",
    "5. Activation is verified by the remote license server.",
    "6. This package intentionally does not include test licenses or customer data.",
    "",
    "Risk boundary:",
    "This is a formal client artifact for controlled beta. It does not prove publishing stability."
) -join [Environment]::NewLine
Set-Content -Path (Join-Path $packageDir "README.txt") -Value $readme -Encoding UTF8

Compress-Archive -Path (Join-Path $packageDir "*") -DestinationPath (Join-Path $outDir "$PackageName.zip") -Force
Write-Host "Formal client package generated: $(Join-Path $outDir "$PackageName.zip")"
