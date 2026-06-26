param(
    [switch]$Json,
    [switch]$Strict
)

$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$python = Join-Path $root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "Missing backend virtualenv python: $python"
}

$argsList = @((Join-Path $root "backend\scripts\commercial_preflight.py"))
if ($Json) {
    $argsList += "--json"
}
if ($Strict) {
    $argsList += "--strict"
}

& $python @argsList
exit $LASTEXITCODE
