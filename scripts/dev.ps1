$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "Starting Vite dev server in background for HMR..."
$ViteProc = Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173" -WorkingDirectory "$Root\frontend" -PassThru -WindowStyle Hidden

try {
    Start-Sleep -Seconds 2
    $env:CLIPTRACK_DEV = "1"
    $env:CLIPTRACK_VITE_URL = "http://127.0.0.1:5173"
    Write-Host "Launching ClipTrack desktop shell (Vite HMR + FastAPI)..."
    & "$Root\.venv\Scripts\python.exe" "$Root\backend\run_desktop.py"
} finally {
    if ($ViteProc -and !$ViteProc.HasExited) {
        Stop-Process -Id $ViteProc.Id -Force -ErrorAction SilentlyContinue
    }
}
