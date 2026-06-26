param(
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

$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$backend = Join-Path $root "backend"
$outDir = Join-Path $root "dist-private"
if (-not $PackageName) {
    $PackageName = "mengwei-full-test-" + (Get-Date -Format "yyyyMMdd-HHmmss")
}
$packageDir = Join-Path $outDir $PackageName
$resourceDir = Join-Path $packageDir "resources"
$pyinstallerWorkDir = Join-Path $backend "build\pyinstaller-friend-test"
$pyinstallerDistDir = Join-Path $backend "dist-friend-test"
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
        npm --prefix frontend exec tauri build -- --no-bundle
        Assert-StepSucceeded "Build desktop shell"
    }
    finally {
        Pop-Location
    }
}

$releaseExe = Join-Path $root "src-tauri\target\release\mengwei-local-workbench.exe"
$backendExe = if ($SkipBuild) {
    Join-Path $backend "dist\matrix-backend.exe"
} else {
    Join-Path $pyinstallerDistDir "matrix-backend.exe"
}

if (-not (Test-Path $releaseExe)) {
    throw "Missing Tauri release exe: $releaseExe"
}
if (-not (Test-Path $backendExe)) {
    throw "Missing backend exe: $backendExe"
}

Copy-Item -LiteralPath $releaseExe -Destination (Join-Path $packageDir "MengweiLocalWorkbench.exe") -Force
Copy-Item -LiteralPath $backendExe -Destination (Join-Path $packageDir "matrix-backend.exe") -Force

Copy-Item -LiteralPath (Join-Path $root "scripts\package-assets\Start-Mengwei.cmd") -Destination (Join-Path $packageDir "Start-Mengwei.cmd") -Force
Copy-Item -LiteralPath (Join-Path $root "scripts\package-assets\Open-Logs.cmd") -Destination (Join-Path $packageDir "Open-Logs.cmd") -Force
Copy-Item -LiteralPath (Join-Path $root "scripts\package-assets\TESTER_START_HERE.txt") -Destination (Join-Path $packageDir "TESTER_START_HERE.txt") -Force
Copy-Item -LiteralPath (Join-Path $root "scripts\package-assets\FIRST_USE_GUIDE.txt") -Destination (Join-Path $packageDir "FIRST_USE_GUIDE.txt") -Force

$operatorReadme = @(
    "Mengwei operator temporary test package",
    "",
    "How to start:",
    "1. Extract the whole zip first. Do not run it inside the zip viewer.",
    "2. Double-click Start-Mengwei.cmd.",
    "3. On the activation page, use test license code: 2WRA-R23R-P8ES-JSFG",
    "4. If that code is already bound, use backup code: NAG3-TX2J-NB3U-NP88",
    "",
    "Purpose:",
    "1. Temporary operator demo for UI, account takeover, content generation, SEO/GEO materials, and task queue.",
    "2. This package uses local test authorization. It does not need the 8010 authorization server.",
    "3. Test data stays under the extracted data folder. Moving or deleting data resets the test state.",
    "",
    "Risk boundary:",
    "1. This is a temporary test package, not the formal installer.",
    "2. Douyin real publishing must be verified by operator QR login plus a real video task before external claims.",
    "3. GEO currently covers source materials, website/public-page drafts, map suggestions, and manual fill-back. It is not full-platform automatic publishing.",
    "4. Do not publicly share videos, source code, license codes, or the zip download URL.",
    "",
    "Troubleshooting:",
    "1. If startup fails, close the app and run Start-Mengwei.cmd again.",
    "2. If it still fails, run Open-Logs.cmd and send back the logs folder."
) -join [Environment]::NewLine
Set-Content -Path (Join-Path $packageDir "OPERATOR_TEST_README.txt") -Value $operatorReadme -Encoding UTF8

New-Item -ItemType Directory -Force -Path $resourceDir | Out-Null
$packageDataDir = Join-Path $packageDir "data"
New-Item -ItemType Directory -Force -Path $packageDataDir | Out-Null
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
    "Mengwei full test package",
    "",
    "1. Run Start-Mengwei.cmd first.",
    "2. If startup fails, run Open-Logs.cmd and send the logs folder to support.",
    "3. Read OPERATOR_TEST_README.txt before the first test.",
    "4. This package includes desktop exe, backend exe, Playwright browser runtime, FFmpeg, empty data/log folders.",
    "5. This package must not include source code, dev env, browser profiles, customer databases, or API keys.",
    "6. Use the packaged local test license code only for temporary operator testing.",
    "7. Do not upload this folder publicly.",
    "",
    "Risk boundary:",
    "PyInstaller/Tauri only avoid raw source leakage. They are not strong anti-reverse-engineering protection."
) -join [Environment]::NewLine
Set-Content -Path (Join-Path $packageDir "README.txt") -Value $readme -Encoding UTF8

Push-Location $backend
try {
    .\.venv\Scripts\python.exe .\scripts\seed_test_package_db.py (Join-Path $packageDataDir "matrix_local_workbench.db")
    Assert-StepSucceeded "Seed packaged test database"
}
finally {
    Pop-Location
}

Compress-Archive -Path (Join-Path $packageDir "*") -DestinationPath (Join-Path $outDir "$PackageName.zip") -Force
Write-Host "Friend test package generated: $(Join-Path $outDir "$PackageName.zip")"
