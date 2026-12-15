$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "Generating icon assets..."
& "$Root\.venv\Scripts\python.exe" "$Root\backend\cliptrack\desktop\icon_gen.py"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Building frontend static bundle..."
Push-Location "$Root\frontend"
npm.cmd run build
$ExitCode = $LASTEXITCODE
Pop-Location
if ($ExitCode -ne 0) { exit $ExitCode }

Write-Host "Build completed successfully."
