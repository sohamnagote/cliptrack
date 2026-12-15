$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$env:MYPYPATH = "backend"
Write-Host "Running mypy..."
& "$Root\.venv\Scripts\mypy.exe" --config-file pyproject.toml
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Running ruff..."
& "$Root\.venv\Scripts\ruff.exe" check backend tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Running pytest..."
& "$Root\.venv\Scripts\pytest.exe" -v --tb=short
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Running frontend typecheck & lint..."
Push-Location "$Root\frontend"
npm.cmd run build
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }
npm.cmd run lint
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }
Pop-Location

Write-Host "All tests and checks passed!"
