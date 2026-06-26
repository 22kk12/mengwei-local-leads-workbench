param(
    [string]$ReleaseName = "",
    [switch]$SkipBackendBuild
)

$ErrorActionPreference = "Stop"

function Assert-StepSucceeded {
    param([string]$StepName)

    if ($LASTEXITCODE -ne 0) {
        throw "$StepName failed with exit code $LASTEXITCODE"
    }
}

function Copy-RequiredFile {
    param(
        [string]$Source,
        [string]$Destination
    )

    if (-not (Test-Path $Source)) {
        throw "Missing required file: $Source"
    }
    $parent = Split-Path $Destination -Parent
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
}

$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$backend = Join-Path $root "backend"
$outDir = Join-Path $root "dist-private"
if (-not $ReleaseName) {
    $ReleaseName = "formal-release-" + (Get-Date -Format "yyyyMMdd-HHmmss")
}

$releaseDir = Join-Path $outDir $ReleaseName
$softwareBrainDir = Join-Path $releaseDir "software-brain-server"
$adminConsoleDir = Join-Path $releaseDir "admin-console"
$desktopClientDir = Join-Path $releaseDir "desktop-client-builder"
$opsRunbookDir = Join-Path $releaseDir "ops-runbook"
$archivesDir = Join-Path $releaseDir "ops-archives"

New-Item -ItemType Directory -Force -Path $outDir | Out-Null
if (Test-Path $releaseDir) {
    Remove-Item -LiteralPath $releaseDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $softwareBrainDir,$adminConsoleDir,$desktopClientDir,$opsRunbookDir,$archivesDir | Out-Null

if (-not $SkipBackendBuild) {
    Push-Location $backend
    try {
        if (-not (Test-Path ".venv\Scripts\pyinstaller.exe")) {
            .\.venv\Scripts\python.exe -m pip install pyinstaller
            Assert-StepSucceeded "Install PyInstaller"
        }
        .\.venv\Scripts\python.exe -m PyInstaller --clean matrix-backend.spec
        Assert-StepSucceeded "Build backend executable"
    }
    finally {
        Pop-Location
    }
}

$backendExe = Join-Path $backend "dist\matrix-backend.exe"
Copy-RequiredFile -Source $backendExe -Destination (Join-Path $softwareBrainDir "matrix-backend.exe")
Copy-RequiredFile -Source (Join-Path $root "scripts\package-assets\Start-Software-Brain.cmd") -Destination (Join-Path $softwareBrainDir "Start-Software-Brain.cmd")
Copy-RequiredFile -Source (Join-Path $root "scripts\package-assets\auth-server.env.example") -Destination (Join-Path $softwareBrainDir ".env.example")
Copy-RequiredFile -Source (Join-Path $root "scripts\package-assets\README_FORMAL_RELEASE.txt") -Destination (Join-Path $releaseDir "README_FORMAL_RELEASE.txt")

New-Item -ItemType Directory -Force -Path (Join-Path $softwareBrainDir "data"),(Join-Path $softwareBrainDir "logs"),(Join-Path $softwareBrainDir "runtime"),(Join-Path $softwareBrainDir "backups") | Out-Null
Copy-RequiredFile -Source (Join-Path $root "docs\FORMAL_AUTH_SERVER_RUNBOOK.md") -Destination (Join-Path $softwareBrainDir "docs\FORMAL_AUTH_SERVER_RUNBOOK.md")
Copy-RequiredFile -Source (Join-Path $root "docs\COMMERCIAL_LAUNCH_CHECKLIST.md") -Destination (Join-Path $softwareBrainDir "docs\COMMERCIAL_LAUNCH_CHECKLIST.md")
$softwareBrainReadme = @(
    "Software Brain",
    "",
    "Purpose:",
    "  Upload this folder to the server. It runs license APIs, version policy, admin APIs, and remote client authorization.",
    "",
    "Start:",
    "  1. Copy .env.example to .env",
    "  2. Fill password hash, salt, session secret, and DATABASE_URL",
    "  3. Run Start-Software-Brain.cmd",
    "",
    "Boundary:",
    "  - This is not the customer desktop app.",
    "  - Do not expose it publicly without HTTPS, reverse proxy, strong secrets, and backups.",
    "  - This script prepares upload files only. It does not prove production readiness."
)
$softwareBrainReadme | Set-Content -Path (Join-Path $softwareBrainDir "README_SOFTWARE_BRAIN.txt") -Encoding UTF8

Copy-RequiredFile -Source (Join-Path $root "docs\FORMAL_AUTH_SERVER_RUNBOOK.md") -Destination (Join-Path $adminConsoleDir "FORMAL_ADMIN_CONSOLE.md")
Copy-RequiredFile -Source (Join-Path $root "docs\COMMERCIAL_LAUNCH_CHECKLIST.md") -Destination (Join-Path $adminConsoleDir "COMMERCIAL_LAUNCH_CHECKLIST.md")
$adminConsoleReadme = @(
    "Admin Console",
    "",
    "Purpose:",
    "  Admin management belongs to the software brain. It covers license codes, devices, version policy, freeze/unfreeze, revoke, replace code, and abnormal login review.",
    "",
    "Deployment:",
    "  - Runtime entry is software-brain-server.",
    "  - This folder only keeps admin docs separate from the customer desktop app."
)
$adminConsoleReadme | Set-Content -Path (Join-Path $adminConsoleDir "README_ADMIN_CONSOLE.txt") -Encoding UTF8

Copy-RequiredFile -Source (Join-Path $root "scripts\build-formal-client-package.ps1") -Destination (Join-Path $desktopClientDir "build-formal-client-package.ps1")
Copy-RequiredFile -Source (Join-Path $root "scripts\start-local-formal-auth-server.ps1") -Destination (Join-Path $desktopClientDir "start-local-formal-auth-server.ps1")
Copy-RequiredFile -Source (Join-Path $root "scripts\commercial-preflight.ps1") -Destination (Join-Path $desktopClientDir "commercial-preflight.ps1")
Copy-RequiredFile -Source (Join-Path $root "scripts\package-assets\Start-Mengwei-Formal.cmd") -Destination (Join-Path $desktopClientDir "package-assets\Start-Mengwei-Formal.cmd")
Copy-RequiredFile -Source (Join-Path $root "scripts\package-assets\Open-Logs.cmd") -Destination (Join-Path $desktopClientDir "package-assets\Open-Logs.cmd")
Copy-RequiredFile -Source (Join-Path $root "scripts\package-assets\FORMAL_CLIENT_START_HERE.txt") -Destination (Join-Path $desktopClientDir "package-assets\FORMAL_CLIENT_START_HERE.txt")
Copy-RequiredFile -Source (Join-Path $root "scripts\package-assets\FIRST_USE_GUIDE.txt") -Destination (Join-Path $desktopClientDir "package-assets\FIRST_USE_GUIDE.txt")
$desktopClientReadme = @(
    "Desktop Client Builder",
    "",
    "Purpose:",
    "  Keep this folder on the build machine. It builds the formal desktop client package for customer PCs.",
    "",
    "Key points:",
    "  - For local formal testing, start start-local-formal-auth-server.ps1 on port 8010 first.",
    "  - Customers receive the desktop client package, not software-brain-server.",
    "  - After the server domain is ready, run build-formal-client-package.ps1 with the software brain URL.",
    "  - Formal client packages must not include local customer data or test license codes."
)
$desktopClientReadme | Set-Content -Path (Join-Path $desktopClientDir "README_DESKTOP_CLIENT_BUILDER.txt") -Encoding UTF8

$docsToCopy = @(
    "FORMAL_RELEASE_LAYOUT.md",
    "FORMAL_AUTH_SERVER_RUNBOOK.md",
    "COMMERCIAL_LAUNCH_CHECKLIST.md",
    "FIRST_COMMERCIAL_TRIAL_RUNBOOK.md",
    "MATRIX_PUBLISH_SAFETY_PROTOCOL.md",
    "PROJECT_ARCHITECTURE_AND_OPERATIONS_REPORT.md"
)
foreach ($docName in $docsToCopy) {
    $source = Join-Path $root "docs\$docName"
    if (Test-Path $source) {
        Copy-Item -LiteralPath $source -Destination (Join-Path $opsRunbookDir $docName) -Force
    }
}

$manifest = [ordered]@{
    generated_at = (Get-Date).ToString("o")
    release_name = $ReleaseName
    folders = [ordered]@{
        software_brain_server = "Upload this folder to the server after editing .env"
        admin_console = "Admin management docs and server-side console boundary"
        desktop_client_builder = "Build formal desktop software package after brain server URL is ready"
        ops_runbook = "Operations and launch documents"
        ops_archives = "Generated client zips and server backups"
    }
    required_server_env = @(
        "ADMIN_WEB_PASSWORD_HASH",
        "ADMIN_WEB_PASSWORD_SALT",
        "ADMIN_WEB_SESSION_SECRET",
        "DATABASE_URL",
        "MATRIX_SERVER_ROLE=auth_server"
    )
    risk_boundary = @(
        "No server/domain/HTTPS verification is performed by this script.",
        "Do not expose admin web to the internet before reverse proxy, HTTPS, and strong secrets are configured."
    )
}
$manifest | ConvertTo-Json -Depth 6 | Set-Content -Path (Join-Path $releaseDir "manifest.json") -Encoding UTF8

Compress-Archive -Path (Join-Path $releaseDir "*") -DestinationPath (Join-Path $outDir "$ReleaseName.zip") -Force
Write-Host "Formal release layout generated: $releaseDir"
Write-Host "Formal release archive generated: $(Join-Path $outDir "$ReleaseName.zip")"
